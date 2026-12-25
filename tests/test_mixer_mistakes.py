"""Units on the desk, and the mistakes nothing used to say a word about."""
import math
import warnings
from pathlib import Path

import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Parallel, Score, SynthDefFX as FX,
    SynthDefInstrument, dry, over, pre,
)
from klotho.types import amplitude, cent, decibel, frequency, midi, midicent
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_animation_events, convert_score_to_sc_events,
)
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, render

# 10 ** (dB / 20)
MINUS_6, PLUS_6 = 0.5011872336272722, 1.9952623149688795


def unit():
    return UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
              inst='kl_tri')


def lead(**kw):
    s = Score()
    s.track('lead')
    s.add(unit(), name='verse', track='lead')
    s.append(unit(), name='chorus', track='lead')
    return s.track('lead', **kw)


def desk(s):
    return convert_score_to_sc_events(s)['meta']['mixer']


def table(s):
    """The first and last value of the only curve."""
    p = convert_score_to_sc_events(s)['control_data']
    assert len(p['descriptors']) == 1
    return p['buffer'][0], p['buffer'][p['descriptors'][0]['numFrames'] - 1]


@pytest.fixture
def silent():
    """Fail on any warning."""
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        yield


def notices(call):
    with warnings.catch_warnings(record=True) as got:
        warnings.simplefilter('always')
        call()
    return got


# --- units ------------------------------------------------------------------

@pytest.mark.parametrize('given_,factor', [
    (decibel(6), PLUS_6), (decibel(-6), MINUS_6), (decibel(0), 1),
    (amplitude(0.5), 0.5)])
def test_a_level_may_be_given_in_decibels(given_, factor):
    s = lead(gain=given_, sends={'r': given_, 'p': pre(given_)}, inserts=[
        Parallel([dry, (given_, FX('kl_comp'))])])
    s.track('r')
    s.track('p')
    d = desk(s)
    assert d['strips']['lead']['gain'] == pytest.approx(factor, rel=1e-6)
    assert [x['gain'] for x in d['sends']['lead']] == pytest.approx(
        [factor, factor], rel=1e-6)
    chain = convert_score_to_sc_events(s)['meta']['inserts']['lead']
    assert chain[0]['branches'][1]['gain'] == pytest.approx(factor, rel=1e-6)


def test_a_curve_may_be_given_in_decibels():
    assert table(lead(gain=Env([decibel(-6), decibel(6)]))) == pytest.approx(
        (MINUS_6, PLUS_6), rel=1e-6)
    assert table(lead(gain=[decibel(0), over(
        Env([0, decibel(-6)]), 'chorus')])) == pytest.approx(
        (0, MINUS_6), rel=1e-6)
    assert table(lead(gain=lambda t: decibel(6))) == pytest.approx(
        (PLUS_6, PLUS_6), rel=1e-6)
    assert table(lead(gain=over(decibel(-6), 'verse'))) == pytest.approx(
        (MINUS_6, MINUS_6), rel=1e-6)
    assert desk(lead(gain=lambda t: decibel(6)))['strips']['lead'][
        'gain'] == pytest.approx(PLUS_6, rel=1e-6)


def test_the_envelope_that_was_given_is_left_alone():
    e = Env([decibel(-6), decibel(0)])
    lead(gain=e)
    assert [v.unit_type for v in e.values] == ['decibel', 'decibel']


def test_an_effect_setting_takes_the_unit_it_is_measured_in():
    assert FX('kl_reverb', gain=decibel(-6)).args['gain'] == pytest.approx(
        MINUS_6, rel=1e-6)
    assert FX('kl_comp', thresh=decibel(-20)).args['thresh'] == pytest.approx(
        0.1, rel=1e-6)
    assert FX('lofi_tape', bumpDb=decibel(3)).args['bumpDb'] == 3
    # A4 is MIDI 69 and 6900 midicents.
    for a4 in (frequency(440), midi(69), midicent(6900)):
        got = FX('kl_lpf', freq=a4).args['freq']
        assert got == pytest.approx(440) and type(got) is float
    assert table(lead(inserts=[FX('kl_lpf', freq=Env(
        [midi(69), midi(81)]))])) == pytest.approx((440, 880))


def test_a_curve_over_the_notes_takes_units_too():
    assert table(lead(notes={'amp': Env([decibel(-6), decibel(0)])})
                 ) == pytest.approx((MINUS_6, 1), rel=1e-6)
    assert table(lead(notes={'freq': Env([midi(69), midi(81)])})
                 ) == pytest.approx((440, 880))


@pytest.mark.parametrize('call,says', [
    (lambda: lead(gain=midi(60)), r"gain of track 'lead'.* in midi: 60 MIDI"),
    (lambda: lead(pan=decibel(0)), r"pan of track 'lead'.* in decibel: 0 dB"),
    (lambda: lead(gain=Env([0, cent(3)])), r"gain of track 'lead'.* in cent"),
    (lambda: lead(sends={'r': over(midi(1), 'verse')}),
     r"the send from 'lead' to 'r'.* in midi"),
    (lambda: FX('kl_reverb', room=decibel(-6)),
     r"'room' of effect 'kl_reverb'.* in decibel"),
    (lambda: FX('kl_lpf', freq=decibel(-6)),
     r"'freq' of effect 'kl_lpf'.* in decibel.*frequency, midi, midicent"),
    (lambda: lead(gain=decibel([-6, -3])), "one number"),
])
def test_any_other_unit_is_refused_by_name(call, says):
    with pytest.raises(TypeError, match=says):
        call()


def test_a_function_that_answers_in_the_wrong_unit():
    with pytest.raises(TypeError, match="pan of track 'lead'.* in decibel"):
        desk(lead(pan=lambda t: decibel(0)))


@pytest.mark.skipif(not (HAS_NODE and HAS_SCSYNTH), reason="needs scsynth")
def test_a_note_and_a_fader_six_decibels_up_sound_alike():
    """decibel(6) on the fader is a factor of 1.995, not of 6."""
    a, b = render(lead()), render(lead(gain=decibel(6)))
    assert abs(b).max() / abs(a).max() == pytest.approx(PLUS_6, rel=1e-3)


# --- a track nothing goes into ---------------------------------------------

def test_a_misspelt_track_is_pointed_out_when_played():
    s = lead()
    s.track('leed', gain=0.5, sends={'lead': 0.1})
    for lower in (convert_score_to_sc_events,
                  convert_score_to_sc_animation_events):
        got = notices(lambda: lower(s))
        assert [w.filename for w in got] == [__file__]
        assert "'leed' has no notes and nothing goes into it" in str(
            got[0].message)
        assert "Did you mean 'lead'?" in str(got[0].message)


def test_several_are_told_in_one_notice_and_only_likely_names_offered():
    s = lead()
    s.track('leed')
    s.track('tuba')
    got = notices(lambda: convert_score_to_sc_events(s))
    assert len(got) == 1
    text = str(got[0].message)
    assert "'leed'" in text and "'tuba'" in text
    assert text.count('Did you mean') == 1


def test_a_track_called_by_a_number_does_not_stop_the_music():
    s = lead()
    s.track(3)
    s.track('leed')
    got = notices(lambda: convert_score_to_sc_events(s))
    assert "track 3 has no notes" in str(got[0].message)


def test_tracks_in_use_are_not_mentioned(silent):
    """A return, a group, a key, a track reached by a note's own group, and
    one that only plays rests."""
    s = lead(sends={'hall': 0.2}, out='band', inserts=[
        FX('kl_duck', key='trigger')])
    for n in ('hall', 'band', 'trigger', 'other', 'rests'):
        s.track(n)
    u = unit()
    u.set_mfields(u._rt.root, group='other')
    s.add(u)
    s.add(UC(tempus='4/4', prolatio=(-1, -1), beat='1/4', bpm=120,
             inst='kl_tri'), track='rests')
    convert_score_to_sc_events(s)
    convert_score_to_sc_events(s, solo='hall')


def test_a_score_without_music_says_nothing(silent):
    s = Score()
    s.track('lead')
    convert_score_to_sc_events(s)


# --- misspelt effects -------------------------------------------------------

def test_a_misspelt_effect_is_pointed_out_where_it_is_placed():
    got = notices(lambda: lead(inserts=[FX('kl_reverbb', mix=1)]))
    assert [w.filename for w in got] == [__file__]
    text = str(got[0].message)
    assert "no effect named 'kl_reverbb'" in text and "'lead'" in text
    assert "Did you mean 'kl_reverb'?" in text


@pytest.mark.parametrize('name,kw,wrong,right', [
    ('kl_duck', dict(key='kick', dept=1), 'dept', 'depth'),
    ('kl_lpf', dict(frequency=300), 'frequency', 'freq')])
def test_a_misspelt_setting_is_pointed_out_where_it_is_placed(
        name, kw, wrong, right):
    got = notices(lambda: lead(inserts=[Parallel([dry, FX(name, **kw)])]))
    assert [w.filename for w in got] == [__file__]
    text = str(got[0].message)
    assert f"{name!r} on track 'lead' has no setting {wrong!r}" in text
    assert f"Did you mean {right!r}?" in text


def test_a_setting_like_nothing_there_gets_the_list():
    got = notices(lambda: lead(inserts=[FX('kl_reverb', zzz=1)]))
    assert 'It has: mix, room, damp, gain.' in str(got[0].message)


def test_the_effect_is_mentioned_once_and_still_placed():
    s = lead()
    notices(lambda: s.track('lead', inserts=[FX('kl_reverb', zzz=1)]))
    assert not notices(lambda: s.track('lead', gain=0.5))
    assert s.tracks['lead']['inserts'][0].args == {'zzz': 1}


def test_effects_from_elsewhere_are_not_mentioned(silent):
    """SuperSonic brings effects of its own, a registered def is known, and
    a plain Effect belongs to no engine."""
    from klotho.thetos import Effect
    from klotho.utils.playback.supersonic.registry import (
        clear_runtime, register_compiled_file,
    )
    register_compiled_file(Path(__file__).parent / 'fixtures' / 'synthdefs'
                           / 'desk_scale.scsyndef', kind='fx')
    try:
        lead(inserts=[FX('sonic-pi-fx_reverb', room=1), FX('desk_scale', by=1),
                      FX('kl_duck', key='kick'), Effect('mine')])
    finally:
        clear_runtime()


# --- Parallel without its brackets ------------------------------------------

@pytest.mark.parametrize('make', [
    lambda f, g: Parallel(dry, f),
    lambda f, g: Parallel(dry, (0.4, f)),
    lambda f, g: Parallel(dry, (0.4, [f, g])),
    lambda f, g: Parallel(dry, f, g),
    lambda f, g: Parallel(f, g, mix=0.3),
    lambda f, g: Parallel(f, dry),
])
def test_parallel_without_brackets(make):
    with pytest.raises(TypeError, match=r"square brackets: "
                                        r"Parallel\(\[dry, \(0.4, effect\)\]\)"):
        make(FX('kl_comp'), FX('kl_lpf'))


def test_parallel_takes_the_mix_in_second_place():
    for mix in (0.3, Env([0, 1]), [0.2, over(Env([0, 1]), 'verse')],
                lambda t: math.sin(t) ** 2):
        assert Parallel(FX('kl_comp'), mix).mix is not None


# --- an instrument's own settings ----------------------------------------------

@pytest.mark.parametrize('build', [
    lambda **kw: SynthDefInstrument('x', 'kl_tri', kw),
    lambda **kw: SynthDefInstrument.from_manifest('kl_tri', **kw),
], ids=['by hand', 'from the manifest'])
def test_an_instruments_own_level_in_decibels(build):
    inst = build(amp=decibel(-6), freq=midi(69), pan=0.3)
    u = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=120, inst=inst)
    s = Score()
    s.track('t')
    s.add(u, track='t')
    s.new(2, 1, inst, track='t')
    for e in convert_score_to_sc_events(s)['events']:
        assert e['pfields']['amp'] == pytest.approx(MINUS_6)
        assert e['pfields']['pan'] == 0.3
    assert inst['freq'] == pytest.approx(440.0)


def test_an_instruments_chord_of_levels_and_a_unit_that_does_not_fit():
    inst = SynthDefInstrument('x', 'kl_tri', {'amp': (decibel(-6), 0.1)})
    assert inst['amp'] == pytest.approx((MINUS_6, 0.1))
    with pytest.raises(TypeError, match="'amp' of instrument 'kl_tri'"):
        SynthDefInstrument('x', 'kl_tri', {'amp': midi(60)})
