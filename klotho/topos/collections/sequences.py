from itertools import cycle, combinations
from typing import List, Optional, Union, Any, TypeVar

import numpy as np

from klotho.topos.collections._pattern import (
    Cyclic,
    NodeSpec,
    _advance_runtime,
    _build_runtime,
    _compile_item,
    _reset_runtime,
    child_restore,
    child_snapshot,
)

T = TypeVar('T')

__all__ = [
    'Norg',
    'Pattern',
    'Cyclic',
]

class Norg:
    """Per Nørgård's "infinity" sequences.

    Provides static methods for generating various integer sequences devised
    by the Danish composer Per Nørgård, most notably the *infinity series*
    used extensively in his compositional practice.

    References
    ----------
    https://web.archive.org/web/20071010091253/http://www.pernoergaard.dk/eng/strukturer/uendelig/uindhold.html

    Examples
    --------
    >>> Norg.inf(size=8)
    array([ 0,  1, -1,  2,  1,  0, -2,  3])
    """

    @staticmethod
    def inf(start: int = 0, size: int = 128, step: int = 1):
        """Generate the infinity series.

        When *start* is 0 and *step* is 1 an optimised pair-wise recurrence is
        used.  For arbitrary start/step combinations the series is computed
        element-wise via `inf_num`.

        Parameters
        ----------
        start : int, optional
            Index at which to begin the series (default is 0).
        size : int, optional
            Number of elements to generate (default is 128).
        step : int, optional
            Index step between successive elements (default is 1).

        Returns
        -------
        numpy.ndarray
            One-dimensional integer array of length *size*.

        References
        ----------
        https://web.archive.org/web/20071010092334/http://www.pernoergaard.dk/eng/strukturer/uendelig/ukonstruktion05.html

        Examples
        --------
        >>> Norg.inf(size=8)
        array([ 0,  1, -1,  2,  1,  0, -2,  3])

        >>> Norg.inf(start=4, size=4)
        array([ 1,  0, -2,  3])
        """
        if start == 0 and step == 1:
            p = np.empty(size, dtype=int)
            p[:2] = [0, 1][:size]
            for i in range(1, (size - 1) // 2 + 1):
                delta = p[i] - p[i - 1]
                if 2 * i < size:
                    p[2 * i] = p[2 * i - 2] - delta
                if 2 * i + 1 < size:
                    p[2 * i + 1] = p[2 * i - 1] + delta
            return p
        return np.array([Norg.inf_num(start + step * i) for i in range(size)], dtype=int)

    @staticmethod
    def inf_num(n):
        """Compute the *n*-th value of the infinity series.

        Uses the recursive definition: ``f(0) = 0``, ``f(2n) = -f(n)``,
        ``f(2n+1) = f(n) + 1``.

        Parameters
        ----------
        n : int
            Non-negative index into the infinity series.

        Returns
        -------
        int
            The value of the infinity series at position *n*.

        References
        ----------
        https://arxiv.org/pdf/1402.3091.pdf

        Examples
        --------
        >>> Norg.inf_num(0)
        0
        >>> Norg.inf_num(7)
        3
        """
        if n == 0: return 0
        if n % 2 == 0:
            return -Norg.inf_num(n // 2)
        return Norg.inf_num((n - 1) // 2) + 1

    @staticmethod
    def n_partite(seed: list = [0,-2,-1], inv_pat: list = [-1,1,1], size: int = 128):
        """Generate a generalised *n*-partite infinity series.

        Extends the tripartite construction to an arbitrary seed length and
        inversion pattern, producing self-similar integer sequences by
        recursively applying delta-inversion rules.

        Parameters
        ----------
        seed : list of int, optional
            Initial values of the series (default is ``[0, -2, -1]``).
        inv_pat : list of int, optional
            Cyclic pattern of inversion multipliers applied to successive
            deltas (default is ``[-1, 1, 1]``).
        size : int, optional
            Number of elements to generate (default is 128).

        Returns
        -------
        numpy.ndarray
            One-dimensional integer array of length *size*.

        References
        ----------
        https://web.archive.org/web/20071010091606/http://www.pernoergaard.dk/eng/strukturer/uendelig/u3.html

        Examples
        --------
        >>> Norg.n_partite(size=9)
        array([ 0, -2, -1,  2, -4, -3,  1, -3, -2])
        """
        seed_len = len(seed)
        p = np.empty(size, dtype=int)
        p[:seed_len] = seed
        inv_pat_cycle = cycle(inv_pat)
        for i in range(1, (size - 1) // seed_len + 1):
            delta = p[i] - p[i - 1]
            for j in range(seed_len):
                if seed_len * i + j < size:
                    p[seed_len * i + j] = p[seed_len * i + j - seed_len] + next(inv_pat_cycle) * delta
        return p

    @staticmethod
    def lake():
        """Generate Nørgård's *tone lake* sequence.

        .. note:: Not yet implemented.

        Returns
        -------
        None

        References
        ----------
        https://web.archive.org/web/20071010093955/http://www.pernoergaard.dk/eng/strukturer/toneso/tkonstruktion.html
        """
        pass


class Pattern:
    """Cyclical pattern iterator built from nested structure and delegates.

    A **list** is structure: its elements are cycled through one per step, and
    a nested list is a sub-pattern that advances by one element each time the
    enclosing pattern reaches it. A **tuple** is a single value: the whole
    tuple is emitted on every step it occupies. That follows the convention
    used throughout Klotho, where a tuple parameter value means a simultaneity
    -- see :meth:`CompositionalUnit.set_pfields`. So ``Pattern([60, 64, 67])``
    cycles three notes while ``Pattern((60, 64, 67))`` repeats one three-note
    chord.

    With ``end`` given, the pattern plays through once and then emits ``end``
    on every later step (or steps through ``end`` if it is a Pattern). Any
    value but ``False`` and ``None`` counts, ``0`` included.
    """

    def __init__(self, iterable, end=False):
        self._iterable = iterable
        self._end = end
        self._spec = _compile_item(iterable)
        self._pattern_length = self._spec.period
        self._root = _build_runtime(self._spec, iterable)
        self._current = 0
        self._period_cache: Optional[tuple[Any, ...]] = None

    @property
    def length(self) -> int:
        """int : The number of steps in one full cycle of the pattern."""
        return self._pattern_length

    @property
    def spec(self) -> NodeSpec:
        """NodeSpec : The compiled structure of the nested pattern."""
        return self._spec

    @property
    def pattern(self):
        """The original iterable this pattern was built from."""
        return self._iterable

    @property
    def end(self):
        """The terminal value (or Pattern) emitted after one full cycle, or ``False``/``None`` to cycle forever."""
        return self._end

    @property
    def position(self) -> int:
        """int : The current step index within the cycle."""
        return self._current

    def reset(self):
        """Rewind the pattern to its initial state (cursor and all sub-patterns)."""
        self._current = 0
        _reset_runtime(self._root)
        self._period_cache = None

    def materialize_period(self) -> tuple[Any, ...]:
        """
        Return one full cycle of values, always the cycle that starts at step 0.

        Returns
        -------
        tuple
            The ``length`` values of one complete period, computed from a
            snapshot so the live cursor and sub-pattern positions are
            unaffected.

        Notes
        -----
        The period is taken from the start of the cycle regardless of where
        the cursor currently sits, so the answer does not depend on when you
        ask. It used to be computed from wherever the cursor happened to be
        and then cached forever, which froze a rotated period; and no
        cursor-keyed cache could have fixed that, because advancing a
        *shared sub-pattern* changes this pattern's period while leaving its
        own cursor untouched.
        """
        if self._period_cache is None:
            snap = self._snapshot()
            try:
                self._current = 0
                _reset_runtime(self._root)
                self._period_cache = tuple(self._next_value() for _ in range(self._pattern_length))
            finally:
                self._restore(snap)
        return self._period_cache

    def _snapshot(self):
        return {
            'current': self._current,
            'root': child_snapshot(self._root),
        }

    def _restore(self, state):
        self._current = state['current']
        child_restore(self._root, state['root'])

    def _next_value(self):
        if self._current >= self._pattern_length and not (self._end is False or self._end is None):
            return next(self._end) if isinstance(self._end, Pattern) else self._end
        value = _advance_runtime(self._root)
        self._current += 1
        return value

    def __iter__(self):
        return self

    def __next__(self):
        return self._next_value()

    def __len__(self):
        return self._pattern_length

    def __str__(self):
        return str(list(self._iterable)) if isinstance(self._iterable, list) else str(self._iterable)

    def __repr__(self):
        return f"Pattern({self._iterable!r}, end={self._end!r})"

    @staticmethod
    def from_random(
        elements: List[T],
        length: int = 5,
        max_nesting_level: int = 3,
        max_inner_length: int = 3,
        weights: Optional[List[float]] = None,
        nesting_probability: float = 0.333,
        seed=None,
    ) -> 'Pattern':
        """
        Build a Pattern with randomly generated nested structure.

        Parameters
        ----------
        elements : list
            The pool of values to draw from.
        length : int, optional
            Number of top-level slots. Default 5.
        max_nesting_level : int, optional
            Maximum depth of nested sub-patterns. Default 3.
        max_inner_length : int, optional
            Maximum length of a nested sub-pattern (0 disables
            nesting). Default 3.
        weights : list of float, optional
            Relative draw weights, one per element (normalized to sum
            to 1). Uniform when omitted.
        nesting_probability : float, optional
            Chance that a slot becomes a nested sub-pattern instead of
            a single element. Default 0.333.
        seed : int, numpy.random.Generator, or None, optional
            Seed for reproducible structure (anything
            ``numpy.random.default_rng`` accepts). When None (default), draws
            from the global numpy stream, so ``np.random.seed`` still works as
            it always has.

        Returns
        -------
        Pattern
            A pattern over the generated nested structure.

        Raises
        ------
        ValueError
            If ``weights`` is given with a length different from
            ``elements``.
        """
        from klotho.utils.algorithms.lists import normalize_sum

        if weights is not None:
            if len(weights) != len(elements):
                raise ValueError("Length of weights must match length of elements")
            normalized_weights = normalize_sum(weights)
        else:
            normalized_weights = [1.0 / len(elements)] * len(elements)

        rng = np.random if seed is None else np.random.default_rng(seed)
        # np.random has randint and no integers; Generator has integers and no
        # randint. random/choice are on both.
        _randint = rng.randint if seed is None else rng.integers

        def _generate_structure(target_length: int, current_nesting_level: int) -> List[Union[T, List[Any]]]:
            structure = []
            for _ in range(target_length):
                if max_inner_length > 0 and current_nesting_level > 0 and rng.random() < nesting_probability:
                    nested_length = int(_randint(2, max_inner_length + 1))
                    nested_structure = _generate_structure(nested_length, current_nesting_level - 1)
                    structure.append(nested_structure)
                else:
                    index = rng.choice(len(elements), p=normalized_weights)
                    structure.append(elements[index])
            return structure

        return Pattern(_generate_structure(length, max_nesting_level))


# class Golomb:

#     def __init__(self, length: int, order: int, *, reflections=False):
#         self._length = length
#         self._order = order
#         self._reflections = reflections
#         self._rulers = self._golomb_rulers_of_length(length, order, reflections=reflections)

#     def _is_golomb_ruler(marks):
#         diffs = set()

#         for i in range(len(marks)):
#             for j in range(i + 1, len(marks)):
#                 d = marks[j] - marks[i]
#                 if d in diffs:
#                     return False
#                 diffs.add(d)

#         return True

#     def _golomb_rulers_of_length(length, order, *, reflections=True):
#         if order < 1:
#             raise ValueError("order must be >= 1")

#         if order == 1:
#             return [[0]] if length == 0 else []

#         if order == 2:
#             return [[0, length]] if length > 0 else []

#         rulers = []

#         for interior in combinations(range(1, length), order - 2):
#             marks = [0, *interior, length]

#             if not _is_golomb_ruler(marks):
#                 continue

#             if not reflections:
#                 reflected = [length - x for x in reversed(marks)]
#                 if marks > reflected:
#                     continue

#             rulers.append(marks)

#         return rulers
