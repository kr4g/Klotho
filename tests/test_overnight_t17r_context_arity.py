"""T17 / AF3-7 (contract F27): which distributed callables receive the DistributionContext.

Provisional ruling ON-3 (projects/overnight-2026-12-03/RULINGS.md), awaiting Ryan:

- A callable receives the context if and only if it has at least one positional
  parameter WITHOUT a default, or a ``*args`` parameter and no defaulted
  positional. Keyword-only parameters and ``**kwargs`` never count.
- ``lambda ch=ch, *a:`` is refused as ambiguous.
- Diagnostics: (a) an up-front teaching TypeError when the chosen call cannot
  bind; (b) an ``add_note`` on a TypeError/AttributeError the callable raises;
  (c) one UserWarning per callable when a ``None``-defaulted positional is
  left unfilled by a zero-argument call.

Every expected value below comes from Python's own parameter semantics (a
defaulted parameter is filled only when the caller has something for it), from
a hand calculation, or from an independently seeded twin generator -- never
from running the code under test.
"""

import dataclasses
import functools
import random
import types
import warnings

import numpy as np
import pytest

from klotho.thetos.composition.compositional import CompositionalUnit
from klotho.thetos.instruments.ensemble import Ensemble
from klotho.thetos.instruments.synthdef import SynthDefInstrument
from klotho.thetos.parameters.bind import Bind


def _uc(pfields=('amp', 'freq')):
    return CompositionalUnit(tempus='4/4', prolatio=(1, 1, 1, 1), pfields=list(pfields))


def _values(uc, key):
    return [uc.get_pfield(n, key) for n in uc.leaves.ids]


def _inst(name):
    return SynthDefInstrument(name=name, defName='kl_tri',
                              pfields={'amp': 0.1, 'freq': 440.0, 'pan': 0.0, 'gate': 1, 'out': 0})


def _klotho_warnings(record):
    return [w for w in record
            if issubclass(w.category, UserWarning) and 'DistributionContext' in str(w.message)]


# ---------------------------------------------------------------------------
# 1. The rule: a defaulted positional is never filled with the context
# ---------------------------------------------------------------------------

class TestCaptureIdiom:
    """AF3-7: `lambda ch=ch, d=dpat: ch[next(d)]` died with
    "'DistributionContext' object is not subscriptable"."""

    def test_af3_7_shape_reads_its_captured_defaults(self):
        uc = _uc()
        ch = [110.0, 220.0, 330.0]
        dpat = iter([2, 0, 1, 2])
        uc.leaves.set_pfields(freq=lambda ch=ch, d=dpat: ch[next(d)])
        # hand-derived: leaf k gets ch[[2, 0, 1, 2][k]]
        assert _values(uc, 'freq') == [330.0, 110.0, 220.0, 330.0]

    def test_loop_capture_freezes_each_value(self):
        uc = _uc()
        leaves = list(uc.leaves.ids)
        for n, a in zip(leaves, [0.1, 0.2, 0.3, 0.4]):
            uc.set_pfields(n, amp=lambda a=a: a)
        assert _values(uc, 'amp') == [0.1, 0.2, 0.3, 0.4]

    def test_set_mfields_capture(self):
        uc = _uc()
        uc.leaves.set_mfields(strum=lambda s=0.05: s)
        assert [uc.get_mfield(n, 'strum') for n in uc.leaves.ids] == [0.05] * 4

    def test_bind_capture(self):
        uc = _uc()
        uc.root.set_pfields(amp=Bind(lambda a=0.25: a))
        assert _values(uc, 'amp') == [0.25] * 4

    def test_set_instrument_capture(self):
        uc = _uc()
        uc.set_instrument(uc.leaves, lambda name='kl_saw': name)
        assert [uc.get_instrument(n) for n in uc.leaves.ids] == ['kl_saw'] * 4


class TestUncalledLibraryCallables:
    """ON-3 item 3: uncalled `rng.random` / `random.gauss` are zero-arg draws."""

    def test_numpy_generator_random(self):
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=np.random.default_rng(7).random)
        twin = np.random.default_rng(7)
        assert _values(uc, 'amp') == [float(twin.random()) for _ in range(4)]
        assert _klotho_warnings(record) == [], "a library None default is not the context idiom"

    def test_stdlib_gauss(self):
        uc = _uc()
        uc.leaves.set_pfields(amp=random.Random(3).gauss)
        twin = random.Random(3)
        assert _values(uc, 'amp') == [twin.gauss() for _ in range(4)]


class TestEnsemblePickBoundMethod:
    """RULINGS ON-3 new finding: bare `ens.pick` died with "unhashable type: 'dict'"."""

    def _ens(self):
        ens = Ensemble('band')
        ens.add('kick', _inst('kick'), family='drums')
        ens.add('snare', _inst('snare'), family='drums')
        ens.add('pad', _inst('pad'), family='pads')
        return ens

    def test_set_instrument_with_bare_ensemble_pick(self):
        uc = _uc()
        ens = self._ens()
        family_of = {'kick': 'drums', 'snare': 'drums', 'pad': 'pads'}
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.set_instrument(uc.leaves, ens.pick)
        for n in uc.leaves.ids:
            inst = uc.get_instrument(n)
            assert inst.name in family_of
            # the pick is tagged, so the leaf routes to the member's family
            assert uc.get_mfield(n, 'group') == family_of[inst.name]
        assert _klotho_warnings(record) == [], "Klotho's own documented zero-arg method must not warn"


# ---------------------------------------------------------------------------
# 2. Diagnostic (c): one warning for the old `lambda c=None:` spelling
# ---------------------------------------------------------------------------

class TestNoneDefaultWarning:

    def test_warns_once_per_callable(self):
        uc = _uc()
        fn = lambda c=None: 0.5 if c is None else 0.9  # noqa: E731
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=fn)
            uc.leaves.set_pfields(amp=fn)
        hits = _klotho_warnings(record)
        assert len(hits) == 1, [str(w.message) for w in record]
        assert "'c'" in str(hits[0].message)

    def test_value_follows_python_semantics(self):
        uc = _uc()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            uc.leaves.set_pfields(amp=lambda c=None: 0.5 if c is None else 0.9)
        # zero-argument call -> c is None -> 0.5
        assert _values(uc, 'amp') == [0.5] * 4

    def test_no_warning_when_context_is_passed(self):
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=lambda c, x=None: 0.5)
        assert _klotho_warnings(record) == []

    def test_warning_raised_as_error_is_raised_again(self):
        """Review round 2: the callable was marked "warned" before the warning
        was issued, so under a warnings-as-errors filter the first call raised
        and a second call with the SAME callable wrote the None branch with no
        signal. A warning an 'error' filter turned into an exception was never
        delivered: every call raises it (as Python's own registry behaves), and
        it is still shown once when the filter is lifted."""
        fn = lambda c=None: 0.5 if c is None else 0.9  # noqa: E731
        for attempt in (1, 2):
            uc = _uc()
            before = _values(uc, 'amp')
            with warnings.catch_warnings():
                warnings.simplefilter('error')
                with pytest.raises(UserWarning, match='DistributionContext'):
                    uc.leaves.set_pfields(amp=fn)
            assert _values(uc, 'amp') == before, f"attempt {attempt} wrote amp"
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc = _uc()
            uc.leaves.set_pfields(amp=fn)
            uc.leaves.set_pfields(amp=fn)
        assert len(_klotho_warnings(record)) == 1, [str(w.message) for w in record]

    def test_bind_warning_raised_as_error_is_raised_again(self):
        """Same as above at the Bind site, where the warning fires on read."""
        fn = lambda c=None: 0.5 if c is None else 0.9  # noqa: E731
        uc = _uc()
        uc.root.set_pfields(amp=Bind(fn))
        for attempt in (1, 2):
            with warnings.catch_warnings():
                warnings.simplefilter('error')
                with pytest.raises(UserWarning, match='DistributionContext'):
                    _values(uc, 'amp')


class TestNoneDefaultWarningBehindWrappers:
    """Review round 1, defect 1: diagnostic (c) looked only at plain functions,
    so a callable object, a functools.partial or a class that leaves `c=None`
    unfilled switched from receiving the context to its None branch silently.
    Expected values: a zero-argument call leaves c at None (Python semantics)."""

    def test_callable_object_warns(self):
        class Swell:
            def __call__(self, c=None):
                return 0.5 if c is None else 0.9
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=Swell())
        hits = _klotho_warnings(record)
        assert len(hits) == 1, [str(w.message) for w in record]
        assert "'c'" in str(hits[0].message)
        assert _values(uc, 'amp') == [0.5] * 4

    def test_partial_warns(self):
        def scaled(scale, c=None):
            return scale if c is None else 0.9
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=functools.partial(scaled, 0.25))
        hits = _klotho_warnings(record)
        assert len(hits) == 1, [str(w.message) for w in record]
        assert "'c'" in str(hits[0].message)
        assert _values(uc, 'amp') == [0.25] * 4

    def test_class_warns(self):
        class Tag:
            def __init__(self, c=None):
                self.c = c
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_mfields(tag=Tag)
        hits = _klotho_warnings(record)
        assert len(hits) == 1, [str(w.message) for w in record]
        assert "'c'" in str(hits[0].message)
        tags = [uc.get_mfield(n, 'tag') for n in uc.leaves.ids]
        assert all(isinstance(t, Tag) and t.c is None for t in tags)

    def test_class_with_metaclass_call_warns(self):
        # Calling the class runs the metaclass's __call__, whose c=None is
        # the parameter the zero-argument call leaves unfilled.
        class Meta(type):
            def __call__(cls, c=None):
                return 0.5 if c is None else 0.9

        class Factory(metaclass=Meta):
            pass
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=Factory)
        hits = _klotho_warnings(record)
        assert len(hits) == 1, [str(w.message) for w in record]
        assert _values(uc, 'amp') == [0.5] * 4

    def test_bind_over_callable_object_warns_once(self):
        class Swell:
            def __call__(self, c=None):
                return 0.5 if c is None else 0.9
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.root.set_pfields(amp=Bind(Swell()))
            values = _values(uc, 'amp')
        assert len(_klotho_warnings(record)) == 1, [str(w.message) for w in record]
        assert values == [0.5] * 4

    def test_unhashable_callable_object_warns_once(self):
        # A dataclass with eq=True has __hash__ = None, so it cannot key a
        # dict; "one UserWarning per callable" must still hold.
        @dataclasses.dataclass
        class Level:
            v: float

            def __call__(self, c=None):
                return self.v if c is None else 0.9
        fn = Level(0.5)
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=fn)
            uc.leaves.set_pfields(amp=fn)
        assert len(_klotho_warnings(record)) == 1, [str(w.message) for w in record]
        assert _values(uc, 'amp') == [0.5] * 4

    def test_slotted_callable_object_warns_once(self):
        """T17r review round 1: an object of a class with __slots__ and no
        __weakref__ cannot be weakly referenced, so its plan is not kept, and
        the warning repeated on every setter call and every Bind read (6 for
        2 set_pfields calls + 4 Bind reads; the same class without __slots__
        gave 1). ON-3 2(c): one UserWarning per callable."""
        class Swell:
            __slots__ = ()

            def __call__(self, c=None):
                return 0.5 if c is None else 0.9
        fn = Swell()
        uc, bound = _uc(), _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=fn)
            uc.leaves.set_pfields(amp=fn)
            bound.root.set_pfields(freq=Bind(fn))
            bound_values = _values(bound, 'freq')
        assert len(_klotho_warnings(record)) == 1, [str(w.message) for w in record]
        # zero-argument call -> c is None -> 0.5 (Python semantics)
        assert _values(uc, 'amp') == [0.5] * 4
        assert bound_values == [0.5] * 4

    def test_method_over_slotted_callable_warns_once(self):
        # A bound method is memoized on its __func__; here __func__ is a
        # slotted callable object, which cannot be weakly referenced either.
        # Bound signature: (owner, c=None) minus the bound owner -> (c=None).
        class Swell:
            __slots__ = ()

            def __call__(self, owner, c=None):
                return 0.5 if c is None else 0.9
        fn = types.MethodType(Swell(), object())
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(amp=fn)
            uc.leaves.set_pfields(amp=fn)
        assert len(_klotho_warnings(record)) == 1, [str(w.message) for w in record]
        assert _values(uc, 'amp') == [0.5] * 4

    def test_slotted_callable_warning_raised_as_error_is_raised_again(self):
        # Remembering the warning for an unkept plan must keep the round-2
        # property: a warning an 'error' filter raised was never delivered.
        class Swell:
            __slots__ = ()

            def __call__(self, c=None):
                return 0.5 if c is None else 0.9
        fn = Swell()
        for attempt in (1, 2):
            uc = _uc()
            before = _values(uc, 'amp')
            with warnings.catch_warnings():
                warnings.simplefilter('error')
                with pytest.raises(UserWarning, match='DistributionContext'):
                    uc.leaves.set_pfields(amp=fn)
            assert _values(uc, 'amp') == before, f"attempt {attempt} wrote amp"
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc = _uc()
            uc.leaves.set_pfields(amp=fn)
            uc.leaves.set_pfields(amp=fn)
        assert len(_klotho_warnings(record)) == 1, [str(w.message) for w in record]

    def test_partial_over_compiled_library_method_does_not_warn(self):
        # numpy's normal(loc, scale, size=None): the partial leaves `size`, a
        # compiled method's own None default, not a request for the context.
        uc = _uc()
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            uc.leaves.set_pfields(
                amp=functools.partial(np.random.default_rng(5).normal, 0.0, 1.0))
        twin = np.random.default_rng(5)
        assert _values(uc, 'amp') == [float(twin.normal(0.0, 1.0)) for _ in range(4)]
        assert _klotho_warnings(record) == []


# ---------------------------------------------------------------------------
# 3. Diagnostic (a): refusals before any call
# ---------------------------------------------------------------------------

class TestUpFrontRefusals:

    def test_ambiguous_shape_refused(self):
        uc = _uc()
        calls = []
        with pytest.raises(TypeError, match='ambiguous'):
            uc.leaves.set_pfields(amp=lambda a=0.5, *rest: (calls.append(rest), a)[1])

    def test_ambiguous_shape_never_called(self):
        uc = _uc()
        calls = []
        with pytest.raises(TypeError):
            uc.leaves.set_pfields(amp=lambda a=0.5, *rest: (calls.append(rest), a)[1])
        assert calls == []

    # Review round 3, defect 2: pytest's match= also searches __notes__, and
    # diagnostic (b)'s note names the DistributionContext too, so a match on
    # that word stayed green with the up-front refusal removed. These assert
    # on the refusal's own message and require that no note was added (the
    # callable was never called, so nothing inside it raised).

    def test_two_required_positionals_refused_with_teaching_message(self):
        uc = _uc()
        with pytest.raises(TypeError) as exc_info:
            uc.leaves.set_pfields(amp=lambda i, n: i / n)
        message = str(exc_info.value)
        assert 'cannot be used as a distributed value' in message
        assert 'fn(ctx)' in message
        assert not getattr(exc_info.value, '__notes__', None)

    def test_required_keyword_only_refused_with_teaching_message(self):
        uc = _uc()
        with pytest.raises(TypeError) as exc_info:
            uc.leaves.set_pfields(amp=lambda *, k: k)
        message = str(exc_info.value)
        assert 'cannot be used as a distributed value' in message
        assert 'fn()' in message
        assert not getattr(exc_info.value, '__notes__', None)

    def test_refused_field_is_written_on_no_node(self):
        # Review round 1, defect 2 (docs/architecture/05_THETOS.md): the
        # refusal comes before the callable is called on any node, so its
        # field keeps, on every node, the value captured before the call.
        uc = _uc()
        before = _values(uc, 'freq')
        with pytest.raises(TypeError, match='ambiguous'):
            uc.leaves.set_pfields(amp=0.3, freq=lambda f=440.0, *rest: f)
        assert _values(uc, 'freq') == before

    def test_set_instrument_ambiguous_refused(self):
        uc = _uc()
        with pytest.raises(TypeError, match='ambiguous'):
            uc.set_instrument(uc.leaves, lambda name='kl_tri', *rest: name)

    def test_bind_ambiguous_refused(self):
        uc = _uc()
        uc.root.set_pfields(amp=Bind(lambda a=0.5, *rest: a))
        with pytest.raises(TypeError, match='ambiguous'):
            uc.get_pfield(uc.leaves.ids[0], 'amp')


# ---------------------------------------------------------------------------
# 4. Diagnostic (b): a note on the exception raised inside the callable
# ---------------------------------------------------------------------------

def _notes(exc_info):
    return '\n'.join(getattr(exc_info.value, '__notes__', []))


class TestNoteOnInnerError:

    def test_type_error_inside_context_call_gets_note(self):
        uc = _uc()
        with pytest.raises(TypeError) as exc_info:
            uc.leaves.set_pfields(amp=lambda i: i * 0.1)
        note = _notes(exc_info)
        assert 'DistributionContext' in note
        assert "'i'" in note

    def test_note_names_the_two_spellings(self):
        uc = _uc()
        with pytest.raises(TypeError) as exc_info:
            uc.leaves.set_pfields(amp=lambda i: i * 0.1)
        note = _notes(exc_info)
        assert 'lambda c, ch=ch:' in note
        assert 'lambda ch=ch:' in note

    def test_attribute_error_inside_zero_arg_call_gets_note(self):
        uc = _uc()

        def fn(x=None):
            return x.index

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with pytest.raises(AttributeError) as exc_info:
                uc.leaves.set_pfields(amp=fn)
        note = _notes(exc_info)
        assert 'no arguments' in note
        assert "'x'" in note

    def test_set_instrument_inner_error_gets_note(self):
        uc = _uc()
        with pytest.raises(TypeError) as exc_info:
            uc.set_instrument(uc.leaves, lambda c: c['kl_tri'])
        assert 'DistributionContext' in _notes(exc_info)

    def test_bind_inner_error_gets_note(self):
        uc = _uc()
        uc.root.set_pfields(amp=Bind(lambda i: i + 1))
        with pytest.raises(TypeError) as exc_info:
            uc.get_pfield(uc.leaves.ids[0], 'amp')
        assert 'DistributionContext' in _notes(exc_info)


class TestNoNoteInsideKlothoWrappers:
    """Review round 3, defect 1: Bind.index / Bind.mfield wrap the user's
    ``map`` in a Klotho lambda that takes the context correctly. An error
    from ``map`` is not about which call Klotho made to a distributed
    callable, so it gets no ON-3 note (whose advice -- one parameter without
    a default -- is the opposite of Bind.index's documented ``map(i, n)``)."""

    def test_bind_index_map_error_has_no_context_note(self):
        uc = _uc()
        uc.root.set_pfields(amp=Bind.index(map=lambda i: i * 0.1))
        with pytest.raises(TypeError) as exc_info:
            uc.get_pfield(uc.leaves.ids[0], 'amp')
        # Python's own message for map(index, total) into a 1-parameter lambda
        assert 'takes 1 positional argument but 2 were given' in str(exc_info.value)
        assert _notes(exc_info) == ''

    def test_bind_mfield_map_error_has_no_context_note(self):
        uc = _uc()
        uc.root.set_pfields(amp=Bind.mfield('chord', map=lambda v: v.freq))
        with pytest.raises(AttributeError) as exc_info:
            uc.get_pfield(uc.leaves.ids[0], 'amp')
        # the unset mfield reads its default None, and None has no .freq
        assert "'NoneType' object has no attribute 'freq'" in str(exc_info.value)
        assert _notes(exc_info) == ''

    def test_outer_callable_does_not_annotate_a_wrapper_error(self):
        # The user's outer lambda is called correctly (one undefaulted 'c');
        # the TypeError comes from Bind.index's map two levels in, so no
        # layer may add the "Klotho called <lambda> with the context" note.
        # (The Bind lives on a second unit: one on this unit would already
        # fail while the outer call's context is built, before the call.)
        other = _uc()
        other.root.set_pfields(freq=Bind.index(map=lambda i: i * 0.1))
        uc = _uc()
        reached = []

        def outer(c):
            reached.append(c.index)
            return other.get_pfield(other.leaves.ids[c.index], 'freq')

        with pytest.raises(TypeError) as exc_info:
            uc.leaves.set_pfields(amp=outer)
        assert reached == [0]  # the outer callable itself was called
        assert 'takes 1 positional argument but 2 were given' in str(exc_info.value)
        assert _notes(exc_info) == ''

    def test_bind_index_correct_map_still_works(self):
        uc = _uc()
        uc.root.set_pfields(amp=Bind.index(map=lambda i, n: i / (n - 1)))
        # hand calculation: four leaves, i / 3 for i = 0..3
        assert _values(uc, 'amp') == [0.0, 1 / 3, 2 / 3, 1.0]


# ---------------------------------------------------------------------------
# 5. Preservation (green before and after): the forms that already worked
# ---------------------------------------------------------------------------

class TestPreservedForms:

    def test_corpus_shape_still_receives_context(self):
        uc = _uc()
        offsets = [0.1, 0.2, 0.3, 0.4]
        uc.leaves.set_pfields(amp=lambda c, off=offsets: off[c.index])
        assert _values(uc, 'amp') == offsets

    def test_var_positional_receives_context(self):
        uc = _uc()
        uc.leaves.set_pfields(amp=lambda *a: a[0].index / 10)
        assert _values(uc, 'amp') == [0.0, 0.1, 0.2, 0.3]

    def test_keyword_only_pick_idiom_stays_zero_arg(self):
        uc = _uc()
        ens = Ensemble('band')
        ens.add('kick', _inst('kick'), family='drums')
        uc.set_instrument(uc.leaves, ens.drums.pick)
        assert [uc.get_instrument(n).name for n in uc.leaves.ids] == ['kick'] * 4
