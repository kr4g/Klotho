"""Pitch equality/hash contract, transpose argument guards, cents in pitch strings.

Docket rows: AUD-62 (eq/hash contract), TONOS-18 (bare float read as a ratio),
TONOS-10 (transpose by zero or a negative ratio), TONOS-17 (``Pitch('E4-14c')``).

Expected values come from the rows and from hand formulas written here
(12-TET from A4 = 440 Hz, MIDI 69), never from the code under test.
"""
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest

from klotho.tonos import Pitch, Scale, Chord
from klotho.tonos.chords.chord import Voicing
from klotho.tonos.pitch.pitch_collections import AbsolutePitchCollection, RelativePitchCollection
from klotho.tonos.types import cent, ratio


def _et_freq(midi_note, cents=0.0):
    """Independent 12-TET formula: A4 (MIDI 69) = 440 Hz."""
    return 440.0 * 2.0 ** ((midi_note - 69) / 12.0 + cents / 1200.0)


C4_HZ = _et_freq(60)


# ---------------------------------------------------------------------------
# AUD-62: equal pitches must hash equal
# ---------------------------------------------------------------------------

def test_aud62_with_partial_twin_hashes_equal():
    p = Pitch('C4')
    q = p.with_partial(3)
    assert p == q  # precondition stated in the row
    assert hash(p) == hash(q)


def test_aud62_set_keeps_one_of_two_equal_pitches():
    p = Pitch('C4')
    assert len({p, p.with_partial(3)}) == 1


def test_aud62_dict_lookup_finds_equal_twin():
    p = Pitch('C4')
    d = {p: 'tonic'}
    assert d.get(p.with_partial(3)) == 'tonic'


def test_aud62_cents_rounding_boundary_does_not_split_equal_pitches():
    # 0.0499999 and 0.0500001 cents straddle the old hash's 0.1-cent rounding
    # boundary; 2e-7 cents at 440 Hz is ~5e-8 Hz, far inside equality.
    a = Pitch('A', 4, 0.0499999)
    b = Pitch('A', 4, 0.0500001)
    assert a == b  # precondition
    assert hash(a) == hash(b)


def test_aud62_equal_pitches_are_not_ordered():
    # Frequencies 1e-7 Hz apart: the row's own tolerance calls them equal, so
    # neither may be strictly below the other.
    a = Pitch._from_exact_freq(440.0)
    b = Pitch._from_exact_freq(440.0000001)
    assert a == b  # precondition
    assert not (a < b)


def test_aud62_equal_pitches_with_different_raw_frequencies_hash_equal():
    # 440.0 and 440.0000001 Hz are equal pitches and different floats, so a hash
    # of the raw frequency splits them; the pairs above share their float.
    a = Pitch._from_exact_freq(440.0)
    b = Pitch._from_exact_freq(440.0000001)
    assert a == b and a.freq != b.freq  # preconditions
    assert hash(a) == hash(b)
    assert len({a, b}) == 1


def test_aud62_equality_is_transitive_for_a_chain():
    # Tolerance equality is not transitive (0 ~ 0.6e-6 ~ 1.2e-6 but 0 !~ 1.2e-6),
    # and no hash can agree with a non-transitive ==. The fix must make == an
    # equivalence relation.
    a = Pitch._from_exact_freq(440.0000000)
    b = Pitch._from_exact_freq(440.0000006)
    c = Pitch._from_exact_freq(440.0000012)
    if a == b and b == c:
        assert a == c
    if a == c:
        assert hash(a) == hash(c)


def _above(reference, ratio):
    return RelativePitchCollection([str(ratio)], reference_pitch=reference)[0]


def test_aud62_the_same_just_note_by_two_routes_is_one_pitch():
    # 15/8 above C#3 directly, and as 9/8 then 5/3. The products differ in the
    # last bit, and the frequency sits on a seventh-decimal 5, so a key rounded
    # in hertz split them. Then every pair of common ratios over the octaves.
    a = _above(Pitch('C#3'), '15/8')
    b = _above(_above(Pitch('C#3'), '9/8'), '5/3')
    assert a == b and len({a, b}) == 1
    assert AbsolutePitchCollection([a]).index(b) == 0
    ratios = [Fraction(r) for r in ('9/8', '5/4', '45/32', '15/8', '75/64', '135/64')]
    split = [(name, octave, r, s)
             for octave in range(1, 7) for name in ('C', 'C#', 'D', 'E', 'F#', 'G', 'A#', 'B')
             for r in ratios for s in ratios
             if _above(Pitch(name, octave), r) != _above(_above(Pitch(name, octave), s), r / s)]
    assert split == []


def test_aud62_written_cents_above_a_note_are_one_pitch_by_two_routes():
    # Six written decimals ending in 5 sit on a boundary of a key counted
    # from the reference note itself.
    def above(reference, cents):
        return RelativePitchCollection([cents], interval_type='cents',
                                       reference_pitch=reference)[0]

    split = []
    for reference in (Pitch('A4'), Pitch('A3'), Pitch('C4'), Pitch('E5')):
        for k in range(1, 300):
            high = round(k * 2.0901 + 0.000005, 6)
            low = round(k * 0.7003, 6)
            if above(reference, high) != above(above(reference, low), round(high - low, 6)):
                split.append((str(reference), high))
    assert split == []


def test_aud62_a_pitch_too_low_to_have_a_frequency_still_compares():
    low = Pitch('C-20')
    assert low.freq == 0
    assert low == Pitch('C-20') and low < Pitch('C4') and len({low, Pitch('C-20')}) == 1


def test_aud62_a_note_equals_the_note_it_is_moved_to():
    # 128 named notes, moved by every tempered interval up to two octaves.
    names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    notes = [Pitch(name, octave) for octave in range(0, 9) for name in names]
    wrong = [(str(a), k) for i, a in enumerate(notes) for k in range(-24, 25)
             if 0 <= i + k < len(notes) and a.transpose(cent(100 * k)) != notes[i + k]]
    assert wrong == []
    assert all(Pitch.from_freq(p.freq) == p for p in notes)
    assert Pitch('C4').transpose(2) == Pitch('C5') == Pitch('C4').equave_shift(1)
    assert Pitch('Db4') == Pitch('C#4')


def test_aud62_moving_away_and_back_is_the_same_pitch():
    for start in ('C0', 'C4', 'E4-14c', 'F#7+33.3c'):
        p = Pitch(start)
        for step in ('3/2', '7/5', '81/80', cent(701.955), cent(-386.31)):
            q = p.transpose(step)
            back = cent(-step.magnitude.item()) if not isinstance(step, str) else 1 / Fraction(step)
            assert q.transpose(back) == p != q
            assert q.at_octave(q.octave) == q
            assert q.at_octave(q.octave + 2) == q.transpose(4)


def test_aud62_written_cents_and_common_commas_stay_apart():
    a = Pitch('A4')
    assert a.transpose(cent(701.955)) == a.transpose('3/2')
    assert a.transpose('32805/32768') != a                      # schisma, 1.95 cents
    assert a.transpose(cent(0.02)) != a


def test_aud62_equal_pitches_answer_every_comparison_as_equal():
    a = Pitch._from_exact_freq(440.0)
    b = Pitch._from_exact_freq(440.0000001)
    for x, y in ((a, b), (b, a)):
        assert x == y and x <= y and x >= y and not x < y and not x > y


def test_aud62_distinct_pitches_stay_distinct():
    assert Pitch('C4') != Pitch('C#4')
    assert len({Pitch('C4'), Pitch('C5'), Pitch('G4')}) == 3


# Two frequencies < 1e-6 Hz apart on either side of half a step of the key, which
# counts 1/64 cent from A4: distinct pitches under Pitch.__eq__, equal under
# the old tolerance.
_STRADDLE_P = 440.0 * 2 ** ((0.5 / 64 - 1e-7) / 1200)
_STRADDLE_Q = 440.0 * 2 ** ((0.5 / 64 + 1e-7) / 1200)


@pytest.mark.parametrize("kind", ["absolute", "relative"])
def test_aud62_collection_index_agrees_with_pitch_eq(kind):
    # One rule decides pitch identity: coll.index(x) finds a position exactly
    # when some member == x, and then the same position as list.index(x).
    p = Pitch._from_exact_freq(_STRADDLE_P)
    q = Pitch._from_exact_freq(_STRADDLE_Q)
    assert p != q
    if kind == "absolute":
        coll = AbsolutePitchCollection([Pitch('C4'), p])
    else:
        coll = RelativePitchCollection(['1/1', '5/4'], reference_pitch=p)
    members = list(coll.pitches)
    assert p in members and q not in members
    for probe in (p, q):
        if probe in members:
            assert coll.index(probe) == members.index(probe)
        else:
            with pytest.raises(ValueError):
                coll.index(probe)


# ---------------------------------------------------------------------------
# TONOS-18: a bare float is ambiguous (cents or ratio) and must be refused
# ---------------------------------------------------------------------------

def test_tonos18_bare_float_refused():
    with pytest.raises(TypeError):
        Pitch('C4').transpose(386.31)


def test_tonos18_refusal_names_both_spellings():
    with pytest.raises(TypeError) as info:
        Pitch('C4').transpose(386.31)
    msg = str(info.value)
    assert 'cent(386.31)' in msg
    assert 'ratio(386.31)' in msg


def test_tonos18_numpy_float_refused():
    with pytest.raises(TypeError):
        Pitch('C4').transpose(np.float64(1.5))


@pytest.mark.parametrize('make', [
    lambda: AbsolutePitchCollection(['C4', 'E4']),
    lambda: Scale(['1/1', '9/8', '5/4']),
    lambda: Chord(['1/1', '5/4', '3/2']),
    lambda: Voicing(['1/1', '5/4', '3/2']),
    lambda: RelativePitchCollection(['1/1', '5/4']),
], ids=['Absolute', 'Scale', 'Chord', 'Voicing', 'Relative'])
def test_tonos18_collections_refuse_bare_float(make):
    with pytest.raises(TypeError):
        make().transpose(386.31)


def test_tonos18_typed_cents_still_work():
    out = Pitch('C4').transpose(cent(386.31))
    assert out.freq == pytest.approx(C4_HZ * 2 ** (386.31 / 1200), rel=1e-6)


def test_tonos18_typed_ratio_of_a_float_still_works():
    out = Pitch('C4').transpose(ratio(1.5))
    assert out.freq == pytest.approx(C4_HZ * 1.5, rel=1e-6)


def test_tonos18_int_and_string_ratios_still_work():
    assert Pitch('C4').transpose(2).freq == pytest.approx(C4_HZ * 2, rel=1e-6)
    assert Pitch('C4').transpose('3/2').freq == pytest.approx(C4_HZ * 1.5, rel=1e-6)


# ---------------------------------------------------------------------------
# TONOS-10: zero or negative ratios refused with the remedy
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('bad', [0, '-3/2', Fraction(-1, 2), ratio('-3/2')],
                         ids=['zero', 'neg-str', 'neg-fraction', 'neg-Ratio'])
def test_tonos10_pitch_refuses_nonpositive_ratio_with_remedy(bad):
    with pytest.raises(ValueError) as info:
        Pitch('C4').transpose(bad)
    msg = str(info.value)
    assert 'must be positive' in msg
    assert '1/n' in msg


@pytest.mark.parametrize('make', [
    lambda: Scale(['1/1', '9/8', '5/4']),
    lambda: Chord(['1/1', '5/4', '3/2']),
    lambda: AbsolutePitchCollection(['C4', 'E4']),
], ids=['Scale', 'Chord', 'Absolute'])
def test_tonos10_collections_refuse_zero_with_remedy(make):
    with pytest.raises(ValueError, match='must be positive'):
        make().transpose(0)


def test_tonos10_voicing_zero_ratio_does_not_collapse_silently():
    with pytest.raises(ValueError, match='must be positive'):
        Voicing(['1/1', '5/4']).transpose(0)


def test_tonos10_undertone_remedy_works():
    assert Pitch('C4').transpose('1/3').freq == pytest.approx(C4_HZ / 3, rel=1e-6)


# ---------------------------------------------------------------------------
# TONOS-17: a cents deviation in a pitch string
# ---------------------------------------------------------------------------

def test_tonos17_negative_cents_suffix_parses():
    p = Pitch('E4-14c')
    assert (p.pitchclass, p.octave, p.cents_offset) == ('E', 4, -14.0)
    assert p.freq == pytest.approx(_et_freq(64, -14.0), abs=1e-4)


def test_tonos17_positive_fractional_cents_parse():
    p = Pitch('F#3+25.5c')
    assert (p.pitchclass, p.octave, p.cents_offset) == ('F#', 3, 25.5)
    assert p.freq == pytest.approx(_et_freq(54, 25.5), abs=1e-4)


def test_tonos17_printed_deviation_reads_back():
    # str() prints "Pitch(E4 (-13.69¢), ...)"; the inner spelling must read back.
    p = Pitch('E4 (-13.69¢)')
    assert (p.pitchclass, p.octave, p.cents_offset) == ('E', 4, -13.69)


def test_tonos17_negative_octave_with_cents():
    p = Pitch('Bb-1+10c')
    assert (p.pitchclass, p.octave, p.cents_offset) == ('Bb', -1, 10.0)


def test_tonos17_plain_spellings_unchanged():
    assert (Pitch('Bb-1').pitchclass, Pitch('Bb-1').octave) == ('Bb', -1)
    assert (Pitch('C#4').pitchclass, Pitch('C#4').octave) == ('C#', 4)
    assert (Pitch('G').pitchclass, Pitch('G').octave) == ('G', 4)


def test_tonos17_unreadable_string_names_the_accepted_form():
    with pytest.raises(ValueError, match='E4-14c'):
        Pitch('E4x')


# --- review round 2: equave_shift computes its own ratio, so the TONOS-18 float
# refusal must not fire on a float n. Expected values from the spec: one octave
# up from C4 doubles the frequency; half an equave multiplies it by sqrt(2).

def test_tonos18_pitch_equave_shift_float_n_is_a_ratio():
    c4 = Pitch('C4')
    assert Pitch('C4').equave_shift(1.0).freq == pytest.approx(2 * c4.freq)
    assert Pitch('C4').equave_shift(-1.0).freq == pytest.approx(c4.freq / 2)
    assert Pitch('C4').equave_shift(0.5).freq == pytest.approx(c4.freq * 2 ** 0.5)


def test_tonos18_chord_equave_shift_float_n_moves_the_root():
    shifted = Chord(['1/1', '5/4', '3/2']).equave_shift(1.0)
    assert shifted.reference_pitch.freq == pytest.approx(2 * Pitch('C4').freq)


def test_tonos18_voicing_equave_shift_float_n_scales_degrees():
    down = Voicing(['1/1', '5/4']).equave_shift(-1.0)
    assert [Fraction(d) for d in down.degrees] == [Fraction(1, 2), Fraction(5, 8)]
    half = Voicing(['1/1', '5/4']).equave_shift(0.5)
    assert [float(d) for d in half.degrees] == pytest.approx([2 ** 0.5, 1.25 * 2 ** 0.5])


@pytest.mark.parametrize('unitless', [386.31, np.float32(1.5), np.float64(1.5), Decimal('1.5')])
def test_tonos18_every_kind_of_bare_decimal_is_refused(unitless):
    with pytest.raises(TypeError, match='cent'):
        Pitch('C4').transpose(unitless)


def test_tonos17_a_deviation_given_twice_is_refused():
    with pytest.raises(ValueError, match='twice'):
        Pitch('E4-14c', cents_offset=5)


@pytest.mark.parametrize('text', ['C+4', 'C+', 'E+14', 'C4+4'])
def test_tonos17_a_plus_that_is_not_cents_is_refused(text):
    # 'C+' is a common spelling of a quarter-tone sharp. Reading 'C+4' as C4
    # would drop fifty cents without a word.
    with pytest.raises(ValueError):
        Pitch(text)


def test_aud62_every_way_to_a_note_gives_the_same_note():
    """Each route has its own arithmetic; all must compare by the exact pitch."""
    from klotho.tonos import AbsolutePitchCollection, RelativePitchCollection, Tonality
    from klotho.tonos.systems.harmonic_trees import Spectrum
    names = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
    roots = [Pitch(n, o) for o in range(0, 7) for n in names]
    ratios = [Fraction(5, 4), Fraction(3, 2), Fraction(7, 4), Fraction(11, 8), Fraction(81, 64)]
    wrong = []
    for root in roots:
        want = [root.transpose(r) for r in ratios]
        rooted = RelativePitchCollection(ratios).root(root)
        if [rooted[i] for i in range(len(ratios))] != want:
            wrong.append(('relative', str(root)))
        moved = AbsolutePitchCollection([root]).transpose(Fraction(7, 4))
        if moved[0] != root.transpose(Fraction(7, 4)):
            wrong.append(('absolute', str(root)))
        s = Spectrum(root, list(range(1, 33)))
        wrong += [('partial', str(root), k) for k in range(1, 33) if s[k] != root.transpose(k)]
        for q in want:
            if q.with_partial(3) != q or q.at_octave(q.octave) != q:
                wrong.append(('same', str(q)))
            if q.with_partial(3).virtual_fundamental.transpose(3) != q:
                wrong.append(('fundamental', str(q)))
    assert wrong == []


def test_aud62_not_a_number_compares_without_an_error():
    nan = Pitch('C', 4, float('nan'))
    assert nan != Pitch('C4') and hash(nan) is not None
