"""The desk as messages: node order, bus numbers and wiring.

The expected streams are worked out by hand from the routing rules: groups
are created feeders first, main last; buses are pairs from 48; within a
channel the order is effects, sends before the fader, strip, sends after it.
Runs the real scheduler JavaScript, so it needs Node but no audio engine.
"""
import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    Parallel, Score, SynthDefFX as FX, dry, over, pre,
)
from tests.desk_render import HAS_NODE, stream

pytestmark = pytest.mark.skipif(not HAS_NODE, reason="needs node")


def played(score, **kw):
    score.new(0.0, 1.0, 'kl_tri', track='a')
    result, _ = stream(score, **kw)
    assert result['error'] is None, result['error']
    return result


class Tree:
    """The server's node tree and wiring after setup, rebuilt from the
    messages by scsynth's own rules (0 head, 1 tail, 3 after)."""

    def __init__(self, messages):
        self.kids = {0: []}
        self.parent = {}
        self.args = {}
        self.defs = {}
        for _, addr, *m in messages:
            if addr == '/g_new':
                node, action, target = m
                self.kids[node] = []
            elif addr == '/s_new' and _ < 0:
                name, node, action, target, *a = m
                self.defs[node] = name
                self.args[node] = dict(zip(a[::2], a[1::2]))
            else:
                continue
            if action in (0, 1):
                p, i = target, 0 if action == 0 else len(self.kids[target])
            else:
                p = self.parent[target]
                i = self.kids[p].index(target) + (action == 3)
            self.kids[p].insert(i, node)
            self.parent[node] = p

    def run_order(self, node=0):
        for k in self.kids[node]:
            if k in self.kids:
                yield from self.run_order(k)
            else:
                yield k

    def wiring(self):
        """``[(def, in bus, out bus, ...)]`` in the order scsynth runs them."""
        return [(self.defs[n], self.args[n]) for n in self.run_order()]


def brief(score, **kw):
    out = []
    for name, a in Tree(played(score, **kw)['messages']).wiring():
        ins = a.get('inBus', a.get('dryBus'))
        out.append((name, ins, a['outBus']))
    return out


def test_a_desk_without_mixer_settings_sends_what_it_always_did():
    """Written out from the routing of the release before the desk: groups in
    order of declaring, a bypass router, inserts in series, main last."""
    s = Score()
    s.track('a')
    s.track('b', inserts=[FX('kl_lpf', freq=500), FX('kl_reverb')])
    got = [m[1:] for m in played(s)['messages'] if m[0] < 0]
    assert got == [
        ['/g_new', 1000, 0, 0],
        ['/g_new', 1001, 1, 1000], ['/g_new', 1002, 0, 1001],
        ['/g_new', 1003, 3, 1002],
        ['/g_new', 1004, 1, 1000], ['/g_new', 1005, 0, 1004],
        ['/g_new', 1006, 3, 1005],
        ['/g_new', 1007, 1, 1000], ['/g_new', 1008, 0, 1007],
        ['/g_new', 1009, 3, 1008],
        ['/s_new', '__busRouter', 1010, 0, 1003,
         'inBus', 48, 'outBus', 50, 'gain', 1],
        ['/s_new', 'kl_lpf', 1011, 1, 1006,
         'inBus', 52, 'outBus', 60, 'freq', 500],
        ['/s_new', 'kl_reverb', 1012, 1, 1006, 'inBus', 60, 'outBus', 54],
        ['/s_new', '__busRouter', 1013, 0, 1009,
         'inBus', 56, 'outBus', 58, 'gain', 1],
        ['/s_new', '__busRouter', 1014, 1, 1001,
         'inBus', 50, 'outBus', 56, 'gain', 1],
        ['/s_new', '__busRouter', 1015, 1, 1004,
         'inBus', 54, 'outBus', 56, 'gain', 1],
        ['/s_new', '__busRouter', 1016, 1, 1007,
         'inBus', 58, 'outBus', 0, 'gain', 1]]


def test_send_before_and_after_the_fader():
    """The return is declared first and must still run last."""
    s = Score()
    s.track('hall', inserts=[FX('kl_reverb', mix=1)])
    s.track('a', gain=0.5, sends={'hall': 0.2, 'side': pre(0.3)})
    s.track('side')
    # Build order: a, hall, side. Buses: a 48/50, hall 52/54, side 56/58,
    # main 60/62, a's finished channel 64.
    assert brief(s) == [
        ('__busRouter', 48, 50),        # a: no effects
        ('__klSend', 50, 56),           # before the fader -> side
        ('__klStrip', 50, 60),          # fader -> main
        ('__klSend', 64, 52),           # after the fader -> hall
        ('kl_reverb', 52, 54),
        ('__busRouter', 54, 60),
        ('__busRouter', 56, 58),
        ('__busRouter', 58, 60),
        ('__busRouter', 60, 62),
        ('__busRouter', 62, 0)]


def test_parallel_and_side_input():
    s = Score()
    s.track('a', inserts=[
        FX('kl_duck', key='kick'),
        Parallel([dry, (0.4, [FX('kl_lpf'), FX('kl_hpf')])])])
    s.track('kick')
    # kick listens to nobody, a listens to kick: kick runs first.
    # Buses: side input 48; kick 50/52; a 54/56; main 58/60;
    # duck -> 62; lpf 64, hpf 66.
    assert brief(s) == [
        ('__busRouter', 50, 52),
        ('__klSend', 52, 48),           # what the ducker hears
        ('__busRouter', 52, 58),
        ('kl_duck', 54, 62),
        ('__klSend', 62, 56),           # the untouched branch
        ('kl_lpf', 62, 64),
        ('kl_hpf', 64, 66),
        ('__klSend', 66, 56),           # the crushed branch, same bus
        ('__busRouter', 56, 58),
        ('__busRouter', 58, 60),
        ('__busRouter', 60, 0)]
    duck = [a for d, a in Tree(played(s)['messages']).wiring()
            if d == 'kl_duck'][0]
    assert duck['keyBus'] == 48


def test_every_bus_is_written_before_it_is_read():
    """The one rule all routing rests on, on a desk that uses everything."""
    s = Score()
    s.track('room', inserts=[FX('kl_reverb', mix=1),
                             FX('kl_duck', key='kick')])
    s.track('echo', sends={'room': 0.5}, inserts=[FX('chip_echo', mix=1)])
    s.track('drums', sends={'room': 0.1}, inserts=[
        Parallel([dry, Parallel(FX('kl_comp'), mix=0.5)]), FX('kl_hpf')])
    s.track('a', sends={'echo': pre(1), 'room': 0.2}, gain=0.4)
    s.track('kick', out='drums')
    s.track('main', gain=0.9, inserts=[FX('kl_comp')])
    nodes = Tree(played(s)['messages']).wiring()
    # a 4, kick 3, echo 3, drums 7, room 3, main 2
    assert len(nodes) == 22
    reads = [(i, a[k]) for i, (_, a) in enumerate(nodes)
             for k in ('inBus', 'dryBus', 'wetBus', 'keyBus')
             if a.get(k, -1) >= 0]
    writes = [(i, a[k]) for i, (_, a) in enumerate(nodes)
              for k in ('outBus', 'postBus') if k in a]
    for i, bus in reads:
        assert all(w < i for w, b in writes if b == bus), (nodes[i], bus)


def test_curve_reaches_the_strip_by_map_at_the_start_of_the_item():
    s = Score()
    s.track('a', pan=over(Env([-1, 1]), 'two'))
    s.new(0, 1, 'kl_tri', name='one')
    s.new(1, 2, 'kl_tri', name='two')
    msgs = played(s)['messages']
    strip = next(m[3] for m in msgs if m[2] == '__klStrip')
    maps = [m for m in msgs if m[1] == '/n_map']
    assert maps == [[1, '/n_map', strip, 'pan', 0]]
    env = [m for m in msgs if m[1] == '/s_new' and m[2] == '__klEnvSmooth']
    assert len(env) == 1 and env[0][0] == 1
    a = dict(zip(env[0][6::2], env[0][7::2]))
    assert (a['dur'], a['startFrame'], a['numFrames']) == (2, 0, 512)


def test_a_curve_cuts_in_on_a_note_that_already_sounds():
    s = Score()
    s.new(0, 4, 'kl_tri', name='held', track=None)
    s.track('a', notes={'toneLPFRatio': over(Env([1, 9]), 2, 3)})
    s['held'].track = 'a'
    r, defs = stream(s)
    assert [m for m in r['messages'] if m[1] == '/n_map'][0][0] == 2
    assert '__klEnvCtrl' in defs        # notes glide through the stepped one


def test_long_curves_get_a_long_table():
    s = Score()
    s.track('a', gain=over(Env([0, 1]), 'long'))
    s.new(0, 300, 'kl_tri', name='long')
    msgs = played(s)['messages']
    env = next(m for m in msgs if m[1] == '/s_new' and m[2] == '__klEnvSmooth')
    a = dict(zip(env[6::2], env[7::2]))
    assert a['numFrames'] == 10001      # one point every 30 ms, both ends
    assert [m for m in msgs if m[1] == '/b_alloc'][0][3] == 10001


def test_solo_on_a_return_turns_the_senders_outputs_off():
    s = Score()
    s.track('a', sends={'hall': 0.5})
    s.track('b')
    s.track('hall')
    strips = {a['inBus']: a['direct']
              for d, a in Tree(played(s, solo='hall')['messages']).wiring()
              if d == '__klStrip'}
    assert strips == {50: 0, 54: 0}     # a and b; hall keeps its plain router


def test_main_alone_can_have_a_strip():
    s = Score()
    s.track('main', gain=0.5)
    s.new(0, 1, 'kl_tri')
    r, _ = stream(s)
    got = [(d, a['outBus']) for d, a in Tree(r['messages']).wiring()]
    assert got == [('__busRouter', 50), ('__klStrip', 0)]
