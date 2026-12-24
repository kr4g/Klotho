"""What Score.track accepts, refuses and says about the desk."""
import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Ensemble, Parallel, Score, SynthDefFX as FX, dry,
    over, pre,
)
from klotho.thetos.composition.mixer import Desk
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_animation_events, convert_score_to_sc_events,
)


def lower(s, **kw):
    return convert_score_to_sc_events(s, **kw)


def lead(**kw):
    s = Score()
    for n in ('verse', 'bridge', 'chorus'):
        s.append(UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
                    inst='kl_tri'), name=n)
        s[n].track = 'lead'
    s.track('lead', **kw)
    return s


def test_an_unused_desk_leaves_no_trace_in_the_payload():
    s = Score()
    s.track('a', inserts=[FX('kl_reverb')])
    s.track('b')
    meta = lower(s)['meta']
    assert set(meta) == {'groups', 'inserts'}
    assert set(meta['inserts']['a'][0]) == {'uid', 'defName', 'args'}


def test_neutral_settings_leave_none_either():
    s = Score()
    s.track('a', gain=1, pan=0, width=1, mute=False, sends={}, out='main')
    assert set(lower(s)['meta']) == {'groups'}


def test_declaring_again_changes_only_what_is_named():
    s = Score()
    s.track('hall')
    s.track('a', gain=0.7, pan=-0.2, sends={'hall': 0.3})
    s.track('a', gain=0.6)
    strip = lower(s)['meta']['mixer']['strips']['a']
    assert (strip['gain'], strip['pan']) == (0.6, -0.2)
    s.track('a', sends={})
    assert lower(s)['meta']['mixer']['sends'] == {}


def test_running_a_cell_twice_changes_nothing():
    s = lead()
    def cell():
        s.track('hall', inserts=[FX('kl_reverb', mix=1)])
        s.track('lead', gain=over(Env([0, 1]), 'verse'), sends={'hall': 0.2},
                inserts=[Parallel([dry, (0.3, FX('kl_bitcrush'))])])
    cell()
    once = lower(s)
    cell()
    twice = lower(s)
    assert once['meta']['mixer'] == twice['meta']['mixer']
    assert len(once['events']) == len(twice['events'])
    assert len(twice['control_data']['descriptors']) == 1


@pytest.mark.parametrize('kw,says', [
    (dict(gain=-1), 'at least 0'),
    (dict(pan=2), 'between -1 and 1'),
    (dict(width=3), 'between 0 and 2'),
    (dict(gain='loud'), 'must be a number'),
    (dict(gain=[]), 'empty'),
    (dict(pan_law='equal'), "'balance' or 'power'"),
    (dict(sends=['hall']), 'must be a dict'),
    (dict(sends={'hall': -0.1}), 'at least 0'),
    (dict(notes={'amp': 0.5}), 'belongs on the notes'),
    (dict(gain=float('nan')), 'must be a number'),
])
def test_values_are_checked_where_they_are_written(kw, says):
    with pytest.raises((ValueError, TypeError), match=says):
        Score().track('a', **kw)


def test_a_refused_call_changes_nothing():
    s = Score().track('a', gain=0.5)
    with pytest.raises(ValueError):
        s.track('a', gain=0.7, pan=9)
    assert s.tracks['a']['mixer']['gain'].rest == 0.5


def test_missing_name_offers_the_closest_one():
    s = Score()
    s.track('reverb')
    s.track('a', sends={'revreb': 0.3})
    with pytest.raises(ValueError, match="no such track. Did you mean 'reverb'"):
        lower(s)


@pytest.mark.parametrize('desk,loop', [
    ({'a': dict(sends={'b': 1}), 'b': dict(sends={'a': 1})}, 'a -> b -> a'),
    ({'a': dict(out='a')}, 'a -> a'),
    ({'a': dict(out='g'), 'g': dict(sends={'r': 1}), 'r': dict(out='a')},
     'a -> g -> r -> a'),
    ({'a': dict(inserts=[FX('kl_duck', key='b')]), 'b': dict(
        inserts=[FX('kl_duck', key='a')])}, 'a -> b -> a'),
])
def test_loops_are_refused_and_written_out(desk, loop):
    s = Score()
    for n, kw in desk.items():
        s.track(n, **kw)
    with pytest.raises(ValueError, match=loop):
        lower(s)


def test_main_is_the_end():
    with pytest.raises(ValueError, match='end of the desk'):
        Score().track('main', out='a')
    with pytest.raises(ValueError, match='end of the desk'):
        Score().track('main', sends={'a': 1})
    s = Score()
    s.track('a', inserts=[FX('kl_duck', key='main')])
    with pytest.raises(ValueError, match='main -> a -> main|a -> main -> a'):
        lower(s)


def test_order_without_routing_is_the_order_of_declaring():
    s = Score()
    for n in 'cab':
        s.track(n)
    assert Desk(s.tracks).order == ['c', 'a', 'b']


def test_key_goes_only_to_effects_that_listen():
    s = Score()
    s.track('kick')
    s.track('a', inserts=[FX('kl_reverb', key='kick')])
    with pytest.raises(ValueError, match='does not listen.*kl_comp, kl_duck'):
        lower(s)
    s.track('a', inserts=[FX('kl_duck')])
    with pytest.raises(ValueError, match="needs a track to listen to"):
        lower(s)
    s.track('a', inserts=[FX('kl_comp')])       # listens to itself
    lower(s)


def test_shared_effect_is_pointed_to_a_return():
    fx = FX('kl_reverb')
    s = Score().track('a', inserts=[Parallel([dry, fx])])
    with pytest.raises(ValueError, match='track of its own and send'):
        s.track('b', inserts=[fx])


@pytest.mark.parametrize('make,says', [
    (lambda: Parallel(FX('kl_reverb')), 'list of branches'),
    (lambda: Parallel([]), 'list of branches'),
    (lambda: Parallel([dry, 0.4]), 'expected an effect'),
    (lambda: Parallel([(0.4, FX('kl_lpf'))], mix=0.5), 'twice'),
    (lambda: Parallel([dry], mix=0.5), 'at least one effect'),
    (lambda: over(Env([0, 1]), 3), 'needs an end'),
    (lambda: over('verse', Env([0, 1])), 'needs an Envelope'),
])
def test_vocabulary_says_what_is_wrong(make, says):
    with pytest.raises((ValueError, TypeError), match=says):
        make()


def test_mix_accepts_the_chain_with_or_without_dry():
    a, b = FX('kl_lpf'), FX('kl_lpf')
    assert Parallel([dry, a], mix=0.4).branches[1][1] == [a]
    assert Parallel(b, mix=0.4).branches[1][1] == [b]


def test_unknown_item_and_overlap_are_named():
    with pytest.raises(ValueError, match="no item named 'coda'"):
        lower(lead(pan=over(Env([0, 1]), 'coda')))
    with pytest.raises(ValueError, match="'verse' to 'bridge'.*'bridge'|"
                                         "'bridge'.*'verse' to 'bridge'"):
        lower(lead(pan=[over(Env([0, 1]), 'verse', 'bridge'),
                        over(Env([0, 1]), 'bridge')]))
    lower(lead(pan=[over(Env([0, 1]), 'verse'), over(Env([1, 0]), 'bridge')]))


def test_curve_follows_an_item_that_moves():
    s = lead(gain=over(Env([0, 1]), 'bridge'))
    assert lower(s)['control_data']['descriptors'][0]['start'] == 2.0
    s['verse'].set_duration(3.0, ripple=True)
    assert lower(s)['control_data']['descriptors'][0]['start'] == 3.0


def test_curve_on_notes_needs_the_setting_everywhere():
    """Ruled: a curve may span instruments when each has the parameter."""
    s = lead(notes={'toneLPFRatio': Env([1, 4])})
    lower(s)
    s.new(1, 1, 'kl_kicktone', track='lead')
    with pytest.raises(ValueError, match="'kl_kicktone' has no 'toneLPFRatio'"):
        lower(s)


def test_curve_on_an_effect_setting_that_is_not_there():
    s = lead(inserts=[FX('kl_reverb', size=Env([0, 1]))])
    with pytest.raises(ValueError, match='no such setting. It has: mix, room'):
        lower(s)


def test_a_curve_inside_a_unit_and_one_on_the_desk_do_not_fight():
    s = Score()
    u = UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120, inst='kl_tri')
    u.apply_envelope(Env([0, 1]), 'amp', node=0, control=True)
    s.add(u, track=None, name='u')
    s.track('lead', notes={'amp': Env([1, 0])})
    s['u'].track = 'lead'
    with pytest.raises(ValueError, match='an envelope applied inside a unit'):
        lower(s)


def test_curve_overrides_the_steps_of_a_slur():
    """A slur is one synth moved by `set`; a set value would unhook it."""
    s = Score()
    u = UC(tempus='4/4', prolatio=(1, 1, 1), beat='1/4', bpm=120, inst='kl_tri')
    u.leaves.set(toneLPFRatio=3, freq=lambda c: 200 + c.index)
    u.apply_slur(0)
    s.add(u, name='u')
    s.track('lead', notes={'toneLPFRatio': Env([1, 4])})
    s['u'].track = 'lead'
    sets = [e for e in lower(s)['events'] if e['type'] == 'set']
    assert sets and all('toneLPFRatio' not in e['pfields']
                        and 'freq' in e['pfields'] for e in sets)


def test_speaker_tracks_refuse_what_is_not_built():
    with pytest.raises(ValueError, match='stereo tracks only'):
        Score().track('a', speakers=range(1, 5), gain=0.5)
    s = Score().track('a', speakers=range(1, 5))
    s.track('b', sends={'a': 0.5})
    with pytest.raises(ValueError, match='which speakers'):
        lower(s)


def test_partial_mix_on_a_return_is_pointed_out_once(capsys):
    s = Score()
    s.track('hall_x', inserts=[FX('kl_reverb')])
    s.track('b', sends={'hall_x': 0.5})
    lower(s)
    lower(s)
    assert capsys.readouterr().out.count('mix=1 is usual') == 1


def test_play_and_plot_play_get_the_same_desk():
    s = lead(pan=Env([-1, 1]), sends={'hall': 0.2})
    s.track('hall')
    a, b = lower(s), convert_score_to_sc_animation_events(s)
    assert a['meta'] == b['meta']
    assert [{k: v for k, v in d.items() if k != 'targets'}
            for d in a['control_data']['descriptors']] == [
           {k: v for k, v in d.items() if k != 'targets'}
            for d in b['controlData']['descriptors']]


def test_ensemble_chain_may_hold_a_parallel():
    from klotho.thetos import SynthDefInstrument
    ens = Ensemble()
    ens.add('v', SynthDefInstrument.from_manifest('kl_tri'), family='strings')
    p = Parallel([dry, FX('kl_reverb')])
    ens.set_inserts('strings', [p])
    ens._repr_html_()
    s = Score().from_ensemble(ens)
    got = s.tracks['strings']['inserts'][0]
    assert got.uid != p.uid
    assert next(got.effects()).uid != next(p.effects()).uid
    lower(s)


def test_clear_keeps_the_desk_only_when_asked():
    s = lead(gain=0.5)
    s.clear(keep_tracks=True)
    assert lower(s)['meta']['mixer']['strips']['lead']['gain'] == 0.5
    s.clear()
    assert lower(s)['meta'] == {}
