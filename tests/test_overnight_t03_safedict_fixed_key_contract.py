"""SafeDict's fixed-key contract through every door, and pickling.

Docket rows AUD-21 (five holes in the fixed-key contract) and LAYER-24 (a
SafeDict, and so every Instrument, pickles but cannot be unpickled). The
write half follows the PROVISIONAL overnight ruling ON-1 (2026-12-03):
every mutating verb that names a key outside the fixed set, after alias
resolution, raises ``KeyError`` and changes nothing; ``update`` and ``|=``
check every key before they write any; the message is one line and names
the key as written, the allowed keys, and the closest allowed key.

Every expected value below comes from those rows, that ruling, or the
plain-``dict`` contract a ``dict`` subclass promises -- never from running
the code under test. One claim per test, so a partial fix stays red.
"""
import copy
import pickle

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import SynthDefInstrument
from klotho.thetos.instruments.base import Effect, Instrument
from klotho.utils.data_structures.dictionaries import SafeDict


def _sd():
    """``{'a': 1, 'b': 2}`` with the alias ``x -> a`` (the row's example)."""
    return SafeDict({'a': 1, 'b': 2}, aliases={'x': 'a'})


class _TaggedSafeDict(SafeDict):
    """A user subclass with its own instance attribute (module level, so it pickles)."""

    def __init__(self, *args, tag=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tag = tag


# --------------------------------------------------------------------------
# AUD-21 (a): `|=` must not insert a forbidden key
# --------------------------------------------------------------------------

def test_ior_refuses_an_unknown_key():
    d = _sd()
    with pytest.raises(KeyError):
        d |= {'zz': 9}
    assert dict(d) == {'a': 1, 'b': 2}


def test_ior_checks_every_key_before_writing_any():
    d = _sd()
    with pytest.raises(KeyError):
        d |= {'a': 5, 'zz': 9}
    assert dict(d) == {'a': 1, 'b': 2}


def test_ior_with_known_keys_updates_in_place_and_resolves_aliases():
    d = _sd()
    before = d
    d |= {'x': 7, 'b': 8}
    assert d is before
    assert type(d) is SafeDict
    assert dict(d) == {'a': 7, 'b': 8}


# --------------------------------------------------------------------------
# AUD-21 (b) + ON-1: an unknown-key write raises KeyError and changes nothing
# --------------------------------------------------------------------------

def test_setitem_unknown_key_raises():
    d = _sd()
    with pytest.raises(KeyError):
        d['nosuch'] = 3
    assert dict(d) == {'a': 1, 'b': 2}


def test_update_unknown_key_raises_and_writes_nothing():
    d = _sd()
    with pytest.raises(KeyError):
        d.update({'a': 5, 'nosuch': 3})
    assert dict(d) == {'a': 1, 'b': 2}


def test_update_unknown_keyword_raises_and_writes_nothing():
    d = _sd()
    with pytest.raises(KeyError):
        d.update(a=5, nosuch=3)
    assert dict(d) == {'a': 1, 'b': 2}


def test_setdefault_unknown_key_raises():
    d = _sd()
    with pytest.raises(KeyError):
        d.setdefault('nosuch', 5)
    assert dict(d) == {'a': 1, 'b': 2}


def test_del_unknown_key_raises():
    d = _sd()
    with pytest.raises(KeyError):
        del d['nosuch']
    assert dict(d) == {'a': 1, 'b': 2}


def test_known_and_alias_writes_still_land():
    d = _sd()
    d['b'] = 20
    d['x'] = 10
    d.update({'x': 11}, b=21)
    assert dict(d) == {'a': 11, 'b': 21}


def test_unknown_write_message_names_key_allowed_keys_and_closest():
    d = SafeDict({'amp': 0.1, 'freq': 440.0, 'pan': 0.0})
    with pytest.raises(KeyError) as info:
        d['frq'] = 220.0
    msg = info.value.args[0]
    assert '\n' not in msg
    assert "'frq'" in msg
    for allowed in ('amp', 'freq', 'pan'):
        assert allowed in msg
    assert "did you mean 'freq'" in msg


def test_unknown_write_message_has_no_suggestion_when_nothing_is_close():
    d = SafeDict({'amp': 0.1, 'freq': 440.0})
    with pytest.raises(KeyError) as info:
        d['zzzzzzzz'] = 1
    assert 'did you mean' not in info.value.args[0]


def test_fromkeys_builds_the_key_set_instead_of_dropping_it():
    d = SafeDict.fromkeys(['a', 'b'], 0)
    assert type(d) is SafeDict
    assert dict(d) == {'a': 0, 'b': 0}
    with pytest.raises(KeyError):
        d['c'] = 1


# --------------------------------------------------------------------------
# AUD-21 (c): a read of a missing key raises KeyError, like a dict
# --------------------------------------------------------------------------

def test_getitem_missing_key_raises_keyerror():
    d = _sd()
    with pytest.raises(KeyError):
        d['missing']


def test_instrument_getitem_missing_pfield_raises_keyerror():
    inst = SynthDefInstrument(name='lead', defName='kl_tri',
                              pfields={'amp': 0.1, 'freq': 440.0})
    with pytest.raises(KeyError):
        inst['ampp']


# --------------------------------------------------------------------------
# AUD-21 (d): `get` and `in` honour the aliases `[]` honours
# --------------------------------------------------------------------------

def test_get_resolves_alias():
    d = _sd()
    assert d.get('x') == 1


def test_get_missing_key_returns_default():
    d = _sd()
    assert d.get('missing') is None
    assert d.get('missing', 'dflt') == 'dflt'


def test_contains_resolves_alias():
    d = _sd()
    assert 'x' in d


def test_contains_missing_key_is_false():
    d = _sd()
    assert 'missing' not in d


# --------------------------------------------------------------------------
# AUD-21 (e): .copy() returns a SafeDict that keeps the guarantee
# --------------------------------------------------------------------------

def test_copy_is_a_safedict():
    assert type(_sd().copy()) is SafeDict


def test_copy_keeps_fixed_keys():
    c = _sd().copy()
    with pytest.raises(KeyError):
        c['nosuch'] = 3


def test_copy_keeps_aliases():
    c = _sd().copy()
    assert c['x'] == 1


def test_copy_is_independent_of_the_original():
    d = _sd()
    c = d.copy()
    c['a'] = 99
    assert d['a'] == 1


def test_instrument_pfields_is_a_safedict_copy():
    inst = SynthDefInstrument(name='lead', defName='kl_tri',
                              pfields={'amp': 0.1, 'freq': 440.0})
    pf = inst.pfields
    assert type(pf) is SafeDict
    assert dict(pf) == {'amp': 0.1, 'freq': 440.0}
    pf['amp'] = 0.5
    assert inst['amp'] == 0.1


# --------------------------------------------------------------------------
# LAYER-24: SafeDict, an Instrument and an instrumented unit pickle and unpickle
# --------------------------------------------------------------------------

@pytest.mark.parametrize('protocol', range(pickle.HIGHEST_PROTOCOL + 1))
def test_safedict_pickle_round_trip(protocol):
    d2 = pickle.loads(pickle.dumps(_sd(), protocol=protocol))
    assert type(d2) is SafeDict
    assert dict(d2) == {'a': 1, 'b': 2}
    assert d2['x'] == 1


def test_unpickled_safedict_keeps_fixed_keys():
    d2 = pickle.loads(pickle.dumps(_sd()))
    with pytest.raises(KeyError):
        d2['nosuch'] = 3


def test_pickle_and_deepcopy_keep_a_self_reference():
    d = SafeDict({'a': None})
    d['a'] = [d]
    d2 = pickle.loads(pickle.dumps(d))
    assert d2['a'][0] is d2
    d3 = copy.deepcopy(d)
    assert d3['a'][0] is d3


def test_deepcopy_keeps_type_aliases_keys_and_copies_values():
    d = SafeDict({'a': [1], 'b': 2}, aliases={'x': 'a'})
    d2 = copy.deepcopy(d)
    assert type(d2) is SafeDict
    assert d2['x'] == [1]
    d2['a'].append(2)
    assert d['a'] == [1]
    with pytest.raises(KeyError):
        d2['nosuch'] = 3


def test_shallow_copy_module_keeps_type_and_aliases():
    d2 = copy.copy(_sd())
    assert type(d2) is SafeDict
    assert d2['x'] == 1


def test_instrument_pickle_round_trip():
    inst = SynthDefInstrument.from_manifest('kl_saw')
    inst2 = pickle.loads(pickle.dumps(inst))
    assert type(inst2) is SynthDefInstrument
    assert inst2 == inst
    assert type(inst2._pfields) is SafeDict


def test_instrumented_unit_pickle_round_trip():
    inst = SynthDefInstrument(name='lead', defName='kl_tri',
                              pfields={'amp': 0.25, 'freq': 440.0})
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
    uc.set_instrument(uc._rt.root, inst)
    uc2 = pickle.loads(pickle.dumps(uc))
    leaves = list(uc2._rt.leaf_nodes)
    assert uc2.get_instrument(leaves[0]) == inst
    # The instrument's defaults reach every event it plays (Instrument docstring).
    assert list(uc2.events['amp']) == [0.25, 0.25, 0.25, 0.25]
    # The unpickled instrument still guards its key set.
    with pytest.raises(KeyError):
        uc2.get_instrument(leaves[0])._pfields['ampp'] = 0.5


# --------------------------------------------------------------------------
# Review round 1, defect 1: a SafeDict handed to a constructor is copied.
# ``inst.pfields`` now returns a SafeDict, so ``Instrument(pfields=other.pfields)``
# must not keep the caller's dict as its own store: the defaults are the values
# given at construction.
# --------------------------------------------------------------------------

def test_instrument_constructor_copies_a_safedict_argument():
    pf = SafeDict({'amp': 0.3, 'freq': 440.0})
    inst = Instrument(name='loud', pfields=pf)
    pf['amp'] = 0.05
    assert inst['amp'] == 0.3


def test_instrument_constructor_keeps_a_safedict_argument_aliases():
    # Guard (passes before and after): the copy must not drop the aliases.
    inst = Instrument(name='v', pfields=SafeDict({'amp': 0.3}, aliases={'volume': 'amp'}))
    assert inst['volume'] == 0.3


def test_instrument_hash_does_not_drift_when_the_caller_edits_its_dict():
    pf = SafeDict({'amp': 0.3, 'freq': 440.0})
    inst = Instrument(name='loud', pfields=pf)
    h = hash(inst)
    pf['amp'] = 0.05
    assert hash(inst) == h


def test_effect_constructor_copies_a_safedict_argument():
    pf = SafeDict({'mix': 0.3})
    fx = Effect(name='verb', pfields=pf)
    pf['mix'] = 0.9
    assert fx['mix'] == 0.3


def test_unit_bound_to_an_instrument_built_from_pfields_keeps_its_amp():
    # kl_tri's manifest amp is 0.5; 'loud' is authored at 0.3.
    base = SynthDefInstrument.from_manifest('kl_tri')
    pf = base.pfields
    pf['amp'] = 0.3
    loud = SynthDefInstrument(name='loud', defName='kl_tri', pfields=pf)
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
    uc.set_instrument(uc._rt.root, loud)
    pf['amp'] = 0.05  # the caller reuses its dict to build a second variant
    SynthDefInstrument(name='soft', defName='kl_tri', pfields=pf)
    assert list(uc.events['amp']) == [0.3, 0.3, 0.3, 0.3]


# --------------------------------------------------------------------------
# Review round 1, defect 2: ``d | other`` keeps the contract that
# ``c = d.copy(); c |= other`` keeps. Python's own dict subclasses
# (OrderedDict, defaultdict) return their own type from ``|``.
# --------------------------------------------------------------------------

def test_or_refuses_an_unknown_key_and_leaves_d_unchanged():
    d = _sd()
    with pytest.raises(KeyError):
        d | {'zz': 9}
    assert dict(d) == {'a': 1, 'b': 2}


def test_or_returns_a_safedict():
    assert type(_sd() | {'b': 7}) is SafeDict


def test_or_resolves_aliases():
    assert dict(_sd() | {'x': 5}) == {'a': 5, 'b': 2}


def test_or_result_keeps_fixed_keys_and_aliases():
    r = _sd() | {'b': 7}
    assert r['x'] == 1
    with pytest.raises(KeyError):
        r['nosuch'] = 3


def test_or_does_not_change_d():
    d = _sd()
    d | {'x': 5}
    assert dict(d) == {'a': 1, 'b': 2}


def test_or_agrees_with_copy_then_ior():
    c = _sd().copy()
    c |= {'x': 5, 'b': 7}
    r = _sd() | {'x': 5, 'b': 7}
    assert dict(c) == {'a': 5, 'b': 7}
    assert dict(r) == {'a': 5, 'b': 7}


def test_or_with_a_non_dict_raises_typeerror_like_dict():
    # Guard (passes before and after): ``{} | [('a', 5)]`` raises TypeError.
    with pytest.raises(TypeError):
        _sd() | [('a', 5)]


def test_plain_dict_on_the_left_returns_a_plain_union():
    # Guard (passes before and after): a plain dict on the left holds no fixed
    # key set, so ``plain | d`` stays dict's union, and d is unchanged.
    d = _sd()
    r = {'zz': 9} | d
    assert type(r) is dict
    assert r == {'zz': 9, 'a': 1, 'b': 2}
    assert dict(d) == {'a': 1, 'b': 2}


# --------------------------------------------------------------------------
# Review round 1, defect 3: pickles written at protocol 0 or 1 by the code
# before this fix still load. Under that code protocols 0 and 1 round-tripped
# (only 2-5 failed, LAYER-24). The bytes below were captured 2026-12-04 from an
# unfixed tree (dictionaries.py, base.py and synthdef.py byte-identical to
# commit 903237f), which loaded each of them back itself:
#   pickle.dumps(SafeDict({'a': 1, 'b': 2}, aliases={'x': 'a'}), 0)  and  (..., 1)
#   pickle.dumps(SynthDefInstrument(name='v', defName='kl_saw',
#                                   pfields={'amp': 0.35, 'freq': 440.0}), 0)
# --------------------------------------------------------------------------

_LEGACY_SAFEDICT_P0 = (
    b'ccopy_reg\n_reconstructor\np0\n(cklotho.utils.data_structures.dictionaries\nSafeDict\n'
    b'p1\nc__builtin__\ndict\np2\n(dp3\nVa\np4\nI1\nsVb\np5\nI2\nstp6\nRp7\n(dp8\n'
    b'V_allowed_keys\np9\nc__builtin__\nset\np10\n((lp11\ng5\nag4\natp12\nRp13\n'
    b'sV_aliases\np14\n(dp15\nVx\np16\ng4\nssb.'
)
_LEGACY_SAFEDICT_P1 = (
    b'ccopy_reg\n_reconstructor\nq\x00(cklotho.utils.data_structures.dictionaries\nSafeDict\n'
    b'q\x01c__builtin__\ndict\nq\x02}q\x03(X\x01\x00\x00\x00aq\x04K\x01X\x01\x00\x00\x00bq\x05'
    b'K\x02utq\x06Rq\x07}q\x08(X\r\x00\x00\x00_allowed_keysq\tc__builtin__\nset\nq\n(]q\x0b'
    b'(h\x05h\x04etq\x0cRq\rX\x08\x00\x00\x00_aliasesq\x0e}q\x0fX\x01\x00\x00\x00xq\x10h\x04sub.'
)
_LEGACY_INSTRUMENT_P0 = (
    b'ccopy_reg\n_reconstructor\np0\n(cklotho.thetos.instruments.synthdef\nSynthDefInstrument\n'
    b'p1\nc__builtin__\nobject\np2\nNtp3\nRp4\n(dp5\nV_name\np6\nVv\np7\nsV_pfields\np8\ng0\n'
    b'(cklotho.utils.data_structures.dictionaries\nSafeDict\np9\nc__builtin__\ndict\np10\n'
    b'(dp11\nVamp\np12\nF0.35\nsVfreq\np13\nF440.0\nstp14\nRp15\n(dp16\nV_allowed_keys\np17\n'
    b'c__builtin__\nset\np18\n((lp19\ng12\nag13\natp20\nRp21\nsV_aliases\np22\n(dp23\nsbs'
    b'V_defName\np24\nVkl_saw\np25\nsb.'
)


@pytest.mark.parametrize('blob', [_LEGACY_SAFEDICT_P0, _LEGACY_SAFEDICT_P1],
                         ids=['protocol0', 'protocol1'])
def test_legacy_safedict_pickle_loads(blob):
    d = pickle.loads(blob)
    assert type(d) is SafeDict
    assert dict(d) == {'a': 1, 'b': 2}
    assert d['x'] == 1


@pytest.mark.parametrize('blob', [_LEGACY_SAFEDICT_P0, _LEGACY_SAFEDICT_P1],
                         ids=['protocol0', 'protocol1'])
def test_legacy_safedict_pickle_keeps_fixed_keys(blob):
    d = pickle.loads(blob)
    with pytest.raises(KeyError):
        d['nosuch'] = 3


def test_legacy_instrument_pickle_loads():
    inst = pickle.loads(_LEGACY_INSTRUMENT_P0)
    assert type(inst) is SynthDefInstrument
    assert inst.defName == 'kl_saw'
    assert inst == SynthDefInstrument(name='v', defName='kl_saw',
                                      pfields={'amp': 0.35, 'freq': 440.0})


# --------------------------------------------------------------------------
# A subclass's own instance attributes survive copy(), deepcopy and pickle.
# copy.deepcopy kept them before this fix (its state was the instance
# __dict__); a copy that drops them leaves an object the subclass's own
# methods cannot use.
# --------------------------------------------------------------------------

def test_subclass_attributes_survive_deepcopy():
    d2 = copy.deepcopy(_TaggedSafeDict({'a': 1}, tag='T'))
    assert type(d2) is _TaggedSafeDict
    assert d2.tag == 'T'


def test_subclass_attributes_survive_pickle():
    d2 = pickle.loads(pickle.dumps(_TaggedSafeDict({'a': 1}, tag='T')))
    assert type(d2) is _TaggedSafeDict
    assert d2.tag == 'T'


def test_subclass_attributes_survive_copy_method():
    d2 = _TaggedSafeDict({'a': 1}, tag='T').copy()
    assert type(d2) is _TaggedSafeDict
    assert d2.tag == 'T'
