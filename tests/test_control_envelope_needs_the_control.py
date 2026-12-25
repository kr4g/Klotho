"""A control envelope needs its control on every instrument under it (R87).

What each SynthDef declares is read off the shipped manifest once, here:
``width`` is a control of kl_sqr only; ``softDrive`` of kl_tri, kl_saw and
kl_sqr but not of kl_sine; ``amp`` of all four.
"""
import random
import warnings

import pytest

from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.instruments import SynthDefInstrument, SynthDefKit
from klotho.thetos.instruments._shared import load_ss_manifest
from klotho.thetos.parameters.bind import Bind

LINE = Envelope([0, 1], times=[1])


def _uc(prolatio=(1, 1, 1, 1), inst=None):
    return UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60, inst=inst)


def _leaves(uc):
    return list(uc._rt.leaf_nodes)


def _amps(uc, key='amp'):
    return [uc.get_pfield(n, key) for n in _leaves(uc)]


def _said(caught):
    return [str(w.message) for w in caught if 'no control' in str(w.message)]


@pytest.fixture
def quiet():
    """Any warning is an error."""
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        yield


def test_the_controls_this_file_counts_on():
    manifest = load_ss_manifest()
    has = lambda key: {d for d in ('kl_tri', 'kl_saw', 'kl_sqr', 'kl_sine')
                       if key in manifest[d]}
    assert has('width') == {'kl_sqr'}
    assert has('softDrive') == {'kl_tri', 'kl_saw', 'kl_sqr'}
    assert len(has('amp')) == 4


# --- while it is drawn ---------------------------------------------------

def test_across_instruments_that_all_have_it_it_is_drawn(quiet):
    uc = _uc(inst='kl_saw')
    uc.set_instrument(_leaves(uc)[2:], 'kl_sqr')
    uc.apply_envelope(LINE, 'softDrive', node=uc._rt.root, control=True)
    assert _amps(uc, 'softDrive') == [0, .25, .5, .75]


@pytest.mark.parametrize('scope', ['span', 'per_node'])
def test_across_instruments_of_which_one_lacks_it_it_is_refused(scope):
    uc = _uc(((2, (1, 1)), (2, (1, 1))), inst='kl_sqr')
    first, second = uc._rt.successors(uc._rt.root)
    lacking = _leaves(uc)[3]
    uc.set_instrument(lacking, 'kl_saw')
    with pytest.raises(ValueError, match=rf"'kl_saw' has no control 'width' \(note {lacking}\)"):
        uc.apply_envelope(LINE, 'width', node=[first, second], control=True, scope=scope)
    assert _amps(uc, 'width') == [None] * 4
    assert uc.resolved_control_envelopes() == []


def test_only_the_missing_name_of_several_is_named():
    uc = _uc(inst='kl_sqr')
    uc.set_instrument(_leaves(uc)[0], 'kl_sine')
    with pytest.raises(ValueError) as refusal:
        uc.apply_envelope(LINE, ['amp', 'width'], node=uc._rt.root, control=True)
    assert "'width'" in str(refusal.value) and "'amp'" not in str(refusal.value)
    assert _amps(uc) == [None] * 4


def test_on_a_single_instrument_that_lacks_it_it_is_kept_with_one_warning():
    uc = _uc(inst='kl_sine')
    with pytest.warns(RuntimeWarning) as caught:
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    assert len(_said(caught)) == 1 and "'kl_sine' has no control 'width'" in _said(caught)[0]
    assert _amps(uc, 'width') == [0, .25, .5, .75]
    # Said once: an edit that changes nothing about it does not repeat it.
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        uc.subdivide(_leaves(uc)[0], (1, 1))


def test_a_note_without_an_instrument_counts_as_the_default_synth():
    uc = _uc()
    uc.set_instrument(_leaves(uc)[0], 'kl_sqr')
    with pytest.raises(ValueError, match="'kl_tri' has no control 'width'"):
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)


def test_rests_and_the_default_mode_are_not_asked(quiet):
    uc = _uc((1, -1, 1, 1), inst='kl_sqr')
    uc.set_instrument(_leaves(uc)[1], 'kl_sine')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    baked = _uc(inst='kl_sqr')
    baked.set_instrument(_leaves(baked)[1], 'kl_sine')
    baked.apply_envelope(LINE, 'width', node=baked._rt.root)


def test_a_synthdef_nobody_knows_passes(quiet):
    uc = _uc(inst='kl_sqr')
    uc.set_instrument(_leaves(uc)[0], 'my_own_def')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)


# --- when a later edit breaks it -----------------------------------------

def _drawn():
    uc = _uc(((2, (1, 1)), 1, 1), inst='kl_sqr')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    return uc


def _donor():
    return _uc((1, 1), inst='kl_saw')._rt


@pytest.mark.parametrize('edit', [
    lambda uc: uc.set_instrument(_leaves(uc)[1], 'kl_saw'),
    lambda uc: uc._rt.set_instrument(_leaves(uc)[1], 'kl_saw'),
    lambda uc: uc.set(_leaves(uc)[1], inst='kl_saw', amp=.3),
    lambda uc: uc.graft_subtree(_leaves(uc)[1], _donor()),
    lambda uc: uc._rt.graft_subtree(_leaves(uc)[1], _donor()),
], ids=['unit', 'tree', 'set', 'graft', 'tree-graft'])
def test_the_edit_stands_and_the_composer_is_told_once(edit):
    uc = _drawn()
    with pytest.warns(RuntimeWarning) as caught:
        edit(uc)
    assert len(_said(caught)) == 1 and "'kl_saw' has no control 'width'" in _said(caught)[0]
    assert uc.get_instrument(_leaves(uc)[1]) in ('kl_saw',)
    covered = [n for e in uc.resolved_control_envelopes() for n in e['target_nodes']]
    assert sorted(covered) == sorted(_leaves(uc))


def test_a_rest_on_such_an_instrument_is_reported_when_it_sounds():
    uc = _uc((1, -1, 1, 1), inst='kl_sqr')
    uc.set_instrument(_leaves(uc)[1], 'kl_saw')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    with pytest.warns(RuntimeWarning) as caught:
        uc.make_sounding(_leaves(uc)[1])
    assert len(_said(caught)) == 1


def test_put_right_and_broken_again_it_is_said_again():
    uc = _drawn()
    note = _leaves(uc)[1]
    for _ in range(2):
        with pytest.warns(RuntimeWarning, match="no control 'width'"):
            uc.set_instrument(note, 'kl_saw')
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            uc.set_instrument(note, 'kl_sqr')
    assert _amps(uc, 'width') == [0, .25, .5, .75]


def test_a_note_written_by_hand_since_is_not_the_envelopes_concern(quiet):
    uc = _drawn()
    note = _leaves(uc)[1]
    uc.set_pfields(note, width=.9)
    uc.set_instrument(note, 'kl_saw')


# --- Kits ----------------------------------------------------------------

def _kit():
    return SynthDefKit({'sqr': SynthDefInstrument.from_manifest('kl_sqr'),
                        'saw': SynthDefInstrument.from_manifest('kl_saw')},
                       selector='voice')


def test_a_kit_note_counts_as_the_member_it_selects():
    uc = _uc(inst=_kit())
    uc.set_pfields(uc._rt.root, voice='sqr')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    with pytest.warns(RuntimeWarning, match="'kl_saw' has no control 'width'"):
        uc.set_pfields(_leaves(uc)[2], voice='saw')
    uc = _uc(inst=_kit())
    uc.set_pfields(uc._rt.root, voice=('sqr', 'saw'))
    with pytest.raises(ValueError, match="'kl_saw' has no control 'width'"):
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)


@pytest.mark.parametrize('selector', [
    lambda rng: Bind(lambda: rng.choice(['sqr', 'saw'])),
    lambda rng: Bind.index(lambda i, n: ('sqr', 'saw')[i % 2]),
], ids=['random', 'index'])
@pytest.mark.parametrize('later', [False, True], ids=['at-once', 'after-an-edit'])
def test_looking_draws_no_random_value(selector, later):
    """The same seed gives the same music with the envelope and without."""
    def heard(envelope):
        rng = random.Random(7)
        uc = _uc((1,) * 8, inst=_kit())
        uc.set_pfields(uc._rt.root, voice=selector(rng), pan=Bind(rng.random))
        if envelope:
            uc.apply_envelope(LINE, 'width', node=_leaves(uc)[4:], control=True)
        if later:
            uc.set_instrument(_leaves(uc)[7], _kit())
        return [(uc.get_pfield(n, 'voice'), uc.get_pfield(n, 'pan')) for n in _leaves(uc)]
    assert heard(True) == heard(False)


def test_a_random_member_is_judged_once_it_is_drawn():
    uc = _uc(inst=_kit())
    uc.set_pfields(uc._rt.root, voice=Bind(lambda: 'saw'))
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    [uc.get_pfield(n, 'voice') for n in _leaves(uc)]
    with pytest.warns(RuntimeWarning, match="'kl_saw' has no control 'width'"):
        uc.subdivide(_leaves(uc)[0], (1, 1))


# --- clearing ------------------------------------------------------------

def _state(uc):
    return (_amps(uc), [(e['target_nodes'], e['time_span'], e['curve_window'])
                        for e in uc.resolved_control_envelopes()],
            [d['leaf_subset'] for d in uc._control_envelopes.values()])


@pytest.mark.parametrize('whole', [True, False], ids=['whole-unit', 'part'])
@pytest.mark.parametrize('bound', [True, False], ids=['own-instrument', 'one-instrument'])
@pytest.mark.parametrize('which', [(1, 2), (0, 1), (3, 4), (1, 3), (0, 4)])
def test_cleared_one_by_one_or_together_it_is_the_same_envelope(which, bound, whole):
    def cleared(how):
        uc = _uc((1,) * 6, inst='kl_sine')
        notes = [_leaves(uc)[i] for i in which]
        if bound:
            uc.set_instrument(notes, 'kl_saw')
        uc.apply_envelope(LINE, 'amp', control=True,
                          node=uc._rt.root if whole else _leaves(uc)[:5])
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            how(uc, notes)
        return _state(uc)

    together = cleared(lambda uc, notes: uc.select(*notes).clear_parameters())
    assert together == cleared(lambda uc, notes: [uc.clear_parameters(n) for n in notes])
    assert together == cleared(
        lambda uc, notes: [uc.clear_parameters(n) for n in reversed(notes)])
    # and under the notes left alone the line stands where it was drawn
    line = [i / (6 if whole else 5) for i in range(6 if whole else 5)] + [None] * (not whole)
    want = [None if i in which else v for i, v in enumerate(line)]
    assert together[0] == pytest.approx(want, abs=1e-6)


@pytest.mark.parametrize('how', [
    lambda uc, group: uc.clear_parameters(group),
    lambda uc, group: [uc.clear_parameters(n) for n in list(uc._rt.successors(group))],
], ids=['the-group', 'its-notes'])
def test_an_envelope_with_no_note_left_is_gone(how):
    uc = _uc(((2, (1, 1)), 1, 1), inst='kl_sqr')
    group = uc._rt.successors(uc._rt.root)[0]
    uc.apply_envelope(LINE, 'amp', node=group, control=True)
    with pytest.warns(RuntimeWarning, match='none of its notes'):
        how(uc, group)
    assert uc._control_envelopes == {}


# --- what a first review found -------------------------------------------

def _kits_by_note(uc, *members):
    for n, member in zip(_leaves(uc), members):
        uc.set_pfields(n, voice=member)


def test_a_slur_over_kit_members_sounds_on_its_first(quiet):
    """One synth is held from the first note, so only that member counts."""
    uc = _uc(inst=_kit())
    _kits_by_note(uc, 'sqr', 'saw', 'saw', 'saw')
    uc.apply_slur(node=uc._rt.root)
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    assert _amps(uc, 'width') == [0, .25, .5, .75]


def test_a_slur_that_begins_on_the_member_without_it_is_reported():
    uc = _uc(inst=_kit())
    _kits_by_note(uc, 'sqr', 'sqr', 'sqr', 'sqr')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    uc.apply_slur(node=uc._rt.root)
    with pytest.warns(RuntimeWarning) as caught:
        uc.set_pfields(_leaves(uc)[0], voice='saw')
    one, two, three, four = _leaves(uc)
    assert [m.split('(')[1].split(')')[0] for m in _said(caught)] == [
        f'notes {one}, {two}, {three}, {four}']


@pytest.mark.parametrize('fields', [dict(inst=_kit(), voice='sqr'),
                                    dict(inst='kl_saw', width=.3)])
def test_set_is_judged_when_it_is_finished(fields, quiet):
    kit = fields['inst']
    if not isinstance(kit, str):                     # a Kit that plays saw unless told
        saw, sqr = (SynthDefInstrument.from_manifest(d) for d in ('kl_saw', 'kl_sqr'))
        fields = {**fields, 'inst': SynthDefKit({'saw': saw, 'sqr': sqr}, selector='voice')}
    uc = _drawn()
    uc.set(_leaves(uc)[1], **fields)


def test_a_member_chosen_above_the_notes_that_hold_the_kit():
    uc = _uc()
    for n in _leaves(uc):
        uc.set_instrument(n, _kit())
    uc.set_pfields(uc._rt.root, voice='sqr')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    with pytest.warns(RuntimeWarning, match="'kl_saw' has no control 'width'"):
        uc.set_pfields(uc._rt.root, voice='saw')


@pytest.mark.parametrize('edit', [
    lambda uc: uc.set_instrument(_leaves(uc)[1], 'kl_saw'),
    lambda uc: uc.graft_subtree(_leaves(uc)[1], _donor()),
    lambda uc: uc.set(_leaves(uc)[1], inst='kl_saw'),
], ids=['set_instrument', 'graft', 'set'])
def test_the_warning_points_at_the_composers_line(edit):
    uc = _drawn()
    with pytest.warns(RuntimeWarning) as caught:
        edit(uc)
    assert {w.filename for w in caught} == {__file__}


def test_drawing_warns_at_the_composers_line():
    with pytest.warns(RuntimeWarning) as caught:
        _uc(inst='kl_sine').leaves.apply_envelope(LINE, 'width', control=True)
    assert {w.filename for w in caught} == {__file__}


@pytest.mark.parametrize('whole', [True, False])
def test_cleared_notes_can_be_drawn_on_again(whole, quiet):
    uc = _uc((1,) * 5, inst='kl_sine')
    notes = _leaves(uc)
    uc.apply_envelope(LINE, 'amp', control=True,
                      node=uc._rt.root if whole else notes[:4])
    for n in notes[2:4]:
        uc.clear_parameters(n)
    uc.apply_envelope(Envelope([1, 0], times=[1]), 'amp', node=notes[2:4], control=True)
    step = 5 if whole else 4
    assert _amps(uc)[:4] == pytest.approx([0, 1 / step, 1, .5], abs=1e-6)
    with pytest.raises(ValueError, match='Overlapping'):
        uc.apply_envelope(LINE, 'amp', node=notes[1:3], control=True)


def test_one_call_gives_one_warning_and_a_loop_does_not_repeat_it():
    uc = _uc((1,) * 8, inst='kl_sqr')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    with pytest.warns(RuntimeWarning) as caught:
        uc.set_instrument(_leaves(uc)[::2], 'kl_saw')
        for n in _leaves(uc):
            uc.set_instrument(n, 'kl_saw')
    assert len(_said(caught)) == 1


def test_a_long_passage_is_not_listed_note_by_note():
    uc = _uc((1,) * 60, inst='kl_sqr')
    with pytest.warns(RuntimeWarning, match=r'and 54 more\)'):
        uc.apply_envelope(LINE, 'widht', node=uc._rt.root, control=True)


def test_two_bindings_of_one_synthdef_are_one_instrument():
    uc = _uc()                                       # unbound: the default, kl_tri
    uc.set_instrument(_leaves(uc)[0], 'kl_tri')
    with pytest.warns(RuntimeWarning, match="'kl_tri' has no control 'width'"):
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)


def test_an_overlap_is_refused_before_anything_is_said(quiet):
    uc = _uc(inst='kl_sqr')
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    uc._rt._param_layer._node_instruments[uc._rt.root] = 'kl_saw'
    with pytest.raises(ValueError, match='Overlapping'):
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)


def test_a_copy_does_not_say_it_again():
    uc = _uc(((2, (1, 1)), 1, 1), inst='kl_sine')
    with pytest.warns(RuntimeWarning):
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    twin = uc.copy()
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        twin.subdivide(_leaves(twin)[0], (1, 1))


def test_a_family_name_is_followed_to_the_members_it_rotates_through():
    saw, sqr = (SynthDefInstrument.from_manifest(d) for d in ('kl_saw', 'kl_sqr'))
    kit = SynthDefKit({'sqr': sqr, 'saw': saw}, selector='voice',
                      families={'mixed': ['sqr', 'saw']})
    uc = _uc(inst=kit)
    uc.set_pfields(uc._rt.root, voice='mixed')
    second, fourth = _leaves(uc)[1], _leaves(uc)[3]
    with pytest.raises(ValueError, match=rf"\(notes {second}, {fourth}\)"):
        uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)


def test_a_member_drawn_for_a_selector_since_replaced_is_not_used(quiet):
    uc = _uc(inst=_kit())
    uc.set_pfields(uc._rt.root, voice=Bind(lambda: 'saw'))
    [uc.get_pfield(n, 'voice') for n in _leaves(uc)]
    uc._rt.set_pfields(uc._rt.root, voice=Bind(lambda: 'sqr'))
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)


def test_the_length_of_a_note_is_the_engines_own_field(quiet):
    uc = _uc(inst='kl_sqr')
    uc.apply_envelope(LINE, 'duration', node=uc._rt.root, control=True)


def test_a_silent_note_is_not_reported(quiet):
    uc = _drawn()
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        uc.make_rest(_leaves(uc)[1])
    uc.set_instrument(_leaves(uc)[1], 'kl_sine')


@pytest.mark.parametrize('cut', [
    lambda uc: uc.set_instrument(_leaves(uc)[1], 'kl_sqr'),
    lambda uc: uc.clear_parameters(_leaves(uc)[0]),
    lambda uc: uc.set_mfields(_leaves(uc)[0], group='elsewhere')],
    ids=['instrument', 'clearing', 'track'])
def test_notes_cut_out_of_a_slur_are_judged_by_their_own_member(cut):
    uc = _uc(inst=_kit())
    _kits_by_note(uc, 'sqr', 'saw', 'saw', 'saw')
    uc.apply_slur(node=uc._rt.root)
    uc.apply_envelope(LINE, 'width', node=uc._rt.root, control=True)
    with pytest.warns(RuntimeWarning) as caught:
        cut(uc)
    assert len(_said(caught)) == 1 and str(_leaves(uc)[3]) in _said(caught)[0]


def test_a_gap_put_right_by_hand_is_told_of_afresh():
    uc = _drawn()
    with pytest.warns(RuntimeWarning):
        uc.set_instrument(_leaves(uc)[0], 'kl_sine')
    uc.set_pfields(_leaves(uc)[0], width=.3)
    with pytest.warns(RuntimeWarning, match="'kl_sine' has no control 'width'"):
        uc.set_instrument(_leaves(uc)[2], 'kl_sine')


def test_set_that_fails_half_way_still_reports_what_it_did():
    uc = _drawn()
    with pytest.warns(RuntimeWarning, match="'kl_sine' has no control 'width'"):
        with pytest.raises(ZeroDivisionError):
            uc.set(_leaves(uc)[0], inst='kl_sine', amp=lambda: 1 / 0)
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        with pytest.raises(ZeroDivisionError):
            uc.set(_leaves(uc)[1], inst='kl_saw', amp=lambda: 1 / 0)
