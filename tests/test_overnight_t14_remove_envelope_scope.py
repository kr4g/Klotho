"""``remove_envelope`` removes only its own pfields (docket AUD-140, contract F23).

A control envelope bakes its values as PFIELD overrides on the leaves it
spans. Removing it has to unset exactly those overrides. It called the
namespace-blind ``remove_fields`` instead, which pops a name from BOTH
namespaces, so any MFIELD of the same name on those leaves went with it and
the leaf fell back to the inherited value.

The measured case from the docket (charter ``SP_WEEK_FINDINGS.md`` section
N2): loudspeakers ``[12, 17, 12, 12]`` before ``remove_envelope``,
``[12, 12, 12, 12]`` after. A note composed for loudspeaker 17 plays from
loudspeaker 12 and nothing says so. ``group`` is registered on every unit,
so an envelope on a synth control named ``group`` resets track routing the
same way.

Every expected value below is the one the composer wrote before the
envelope existed: an envelope that is applied and then removed leaves the
routing as it was.

The fix gives the parameter layer namespace-aware deleters,
``remove_pfields`` and ``remove_mfields``, beside the blind
``remove_fields``, and ``remove_envelope`` uses the pfield one. The new
doors refuse what every other field door refuses (ruling R39): a name
another layer owns, and the ``'@mf:'`` storage prefix.
"""

import warnings

import pytest

from klotho.dynatos.envelopes import Envelope
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.parameters.parameter_tree import ParameterTree
from klotho.utils.playback.supersonic.converters import convert_to_sc_events


def _unit():
    """Four quarter notes on a real SynthDef."""
    uc = UC(span=1, tempus='4/4', prolatio=(1, 1, 1, 1), inst='kl_saw')
    return uc, list(uc._rt.leaf_nodes)


def _ramp():
    return Envelope([0.0, 1.0], times=[1.0])


def _remove(uc, handle):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        uc.remove_envelope(handle)


# ---------------------------------------------------------------------------
# 1. The composer's symptom: routing written on the leaves survives.
# ---------------------------------------------------------------------------

class TestRemovingAnEnvelopeKeepsTheRouting:

    def test_the_docket_repro_loudspeaker_17_stays_on_17(self):
        """The N2 measurement, verbatim: [12, 17, 12, 12] before and after."""
        uc, leaves = _unit()
        uc.set_mfields(uc._rt.root, speaker=12)
        uc.set_mfields(leaves[1], speaker=17)
        assert [uc.get_mfield(n, 'speaker') for n in leaves] == [12, 17, 12, 12]

        handle = uc.apply_envelope(_ramp(), 'speaker', node=leaves, control=True)
        _remove(uc, handle)

        assert [uc.get_mfield(n, 'speaker') for n in leaves] == [12, 17, 12, 12]

    def test_an_unsplit_envelope_keeps_leaf_level_speakers(self):
        """The same defect without the split: every leaf on 17, the root on
        12, so the envelope stays one descriptor and ``remove_envelope``
        takes a single id rather than a list."""
        uc, leaves = _unit()
        uc.set_mfields(uc._rt.root, speaker=12)
        for n in leaves:
            uc.set_mfields(n, speaker=17)

        handle = uc.apply_envelope(_ramp(), 'speaker', node=leaves, control=True)
        assert isinstance(handle, int), (
            f'fixture expected one descriptor, got {handle!r}'
        )
        _remove(uc, handle)

        assert [uc.get_mfield(n, 'speaker') for n in leaves] == [17, 17, 17, 17]

    def test_an_envelope_on_a_control_named_group_keeps_track_routing(self):
        uc, leaves = _unit()
        uc.set_mfields(leaves[2], group='lead')

        handle = uc.apply_envelope(_ramp(), 'group', node=leaves, control=True)
        _remove(uc, handle)

        assert [uc.get_mfield(n, 'group') for n in leaves] == [
            'default', 'default', 'lead', 'default']

    def test_the_lowered_voice_still_plays_on_its_own_track(self):
        """End to end: what the engine receives, not only what the tree says."""
        uc, leaves = _unit()
        uc.set_mfields(leaves[2], group='lead')
        uc.events                                   # prime the memos

        handle = uc.apply_envelope(_ramp(), 'group', node=leaves, control=True)
        _remove(uc, handle)

        news = [e for e in convert_to_sc_events(uc) if e['type'] == 'new']
        assert [e['group'] for e in news] == ['default', 'default', 'lead', 'default']

    def test_the_lowering_snapshot_keeps_the_speaker(self):
        """The effective-parameter-tree snapshot is what feeds lowering."""
        uc, leaves = _unit()
        uc.set_mfields(uc._rt.root, speaker=12)
        uc.set_mfields(leaves[1], speaker=17)
        uc.events                                   # prime the memos

        handle = uc.apply_envelope(_ramp(), 'speaker', node=leaves, control=True)
        _remove(uc, handle)

        snapshot = uc._build_effective_parameter_tree()
        assert [snapshot.get_mfield(n, 'speaker') for n in snapshot.leaf_nodes] == [
            12, 17, 12, 12]

    def test_the_envelope_itself_is_still_removed(self):
        """The other half of the contract: a fix that kept the mfield by
        removing nothing would pass every test above."""
        uc, leaves = _unit()
        uc.set_mfields(leaves[1], speaker=17)

        handle = uc.apply_envelope(_ramp(), 'speaker', node=leaves, control=True)
        _remove(uc, handle)

        assert [uc.get_pfield(n, 'speaker') for n in leaves] == [None] * 4
        assert uc._control_envelopes == {}


# ---------------------------------------------------------------------------
# 2. The mechanism: a delete that can be told which namespace it means.
# ---------------------------------------------------------------------------

class TestNamespaceAwareDeleters:

    def test_remove_pfields_leaves_the_same_named_mfield(self):
        uc, leaves = _unit()
        uc.set_pfields(leaves[0], group=9.0)
        uc.set_mfields(leaves[0], group='solo')

        uc._rt.remove_pfields(leaves[0], ['group'])

        assert uc.get_pfield(leaves[0], 'group') is None
        assert uc.get_mfield(leaves[0], 'group') == 'solo'

    def test_remove_mfields_leaves_the_same_named_pfield(self):
        uc, leaves = _unit()
        uc.set_pfields(leaves[0], group=9.0)
        uc.set_mfields(leaves[0], group='solo')

        uc._rt.remove_mfields(leaves[0], ['group'])

        assert uc.get_pfield(leaves[0], 'group') == 9.0
        assert uc.get_mfield(leaves[0], 'group') == 'default'

    def test_on_a_bare_parameter_tree_too(self):
        pt = ParameterTree(1, (1, 1))
        pt.set_pfields(pt.root, x=1.0)
        pt.set_mfields(pt.root, x='m')

        pt.remove_pfields(pt.root, ['x'])

        assert pt.get_pfield(pt.root, 'x') is None
        assert pt.get_mfield(pt.root, 'x') == 'm'

    def test_remove_pfields_moves_the_structure_version(self):
        """A delete must invalidate what a write invalidates, or a primed
        read keeps serving the deleted value (EVENTS-1's second half)."""
        uc, leaves = _unit()
        uc.set_pfields(leaves[1], amp=0.7)
        version = uc._rt._structure_version

        uc._rt.remove_pfields(leaves[1], ['amp'])

        assert uc._rt._structure_version != version

    def test_remove_mfields_moves_the_structure_version(self):
        uc, leaves = _unit()
        uc.set_mfields(leaves[1], group='lead')
        version = uc._rt._structure_version

        uc._rt.remove_mfields(leaves[1], ['group'])

        assert uc._rt._structure_version != version

    def test_remove_pfields_refuses_a_rhythm_layer_key(self):
        """R39: a key another layer owns is refused, and nothing is deleted."""
        uc, leaves = _unit()
        with pytest.raises(ValueError):
            uc._rt.remove_pfields(leaves[0], ['proportion'])
        assert uc._rt[leaves[0]]['proportion'] == 1

    def test_remove_mfields_refuses_a_rhythm_layer_key(self):
        uc, leaves = _unit()
        with pytest.raises(ValueError):
            uc._rt.remove_mfields(leaves[0], ['proportion'])

    def test_remove_pfields_refuses_the_mfield_storage_prefix(self):
        """``'@mf:group'`` is the storage slot of the mfield ``group``; a
        pfield deleter that accepted it would delete the mfield, which is
        the very defect this row closes."""
        uc, leaves = _unit()
        uc.set_mfields(leaves[0], group='solo')
        with pytest.raises(ValueError):
            uc._rt.remove_pfields(leaves[0], ['@mf:group'])
        assert uc.get_mfield(leaves[0], 'group') == 'solo'
