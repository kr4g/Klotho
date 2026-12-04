"""
Dynamics classes and utilities for musical expression.

This module provides classes for working with musical dynamics, including
individual dynamic markings and dynamic ranges.
"""

import math
from types import MappingProxyType

import numpy as np
from .utils import dbamp
from ..envelopes.utils.curves import _curve_progress

__all__ = [
    'Dynamic',
    'DynamicRange',
]

DYNAMIC_MARKINGS = ('ppp', 'pp', 'p', 'mp', 'mf', 'f', 'ff', 'fff')

class Dynamic:
    """
    Represents a musical dynamic marking with both symbolic and numeric representations.
    
    A Dynamic object encapsulates both the traditional musical marking (e.g., 'f', 'pp')
    and its corresponding decibel value, providing seamless conversion between symbolic
    and numeric representations of dynamics.
    
    Parameters
    ----------
    marking : str
        The symbolic dynamic marking (e.g., 'f', 'pp', 'mf').
    db_value : float
        The decibel value corresponding to this dynamic level.
        
    Examples
    --------
    >>> dyn = Dynamic('f', -12)
    >>> dyn.marking
    'f'
    >>> dyn.db
    -12
    >>> dyn.amp
    0.251188643150958
    """
    def __init__(self, marking, db_value):
        self._marking = marking
        self._db_value = db_value
    
    @property
    def marking(self):
        """str : The symbolic dynamic marking."""
        return self._marking
    
    @property
    def db(self):
        """float : The decibel value."""
        return self._db_value
        
    @property
    def amp(self):
        """float : The linear amplitude value converted from decibels."""
        return dbamp(self._db_value)
    
    def __float__(self):
        return float(self._db_value)
    
    def __repr__(self):
        return f"Dynamic(marking='{self._marking}', db={self._db_value:.2f}, amp={self.amp:.4f})"


class DynamicRange:
    """
    Manages a range of musical dynamics with customizable curve mapping.
    
    DynamicRange creates a mapping between traditional dynamic markings and their
    corresponding decibel values, with optional curve shaping for non-linear
    dynamic progressions.
    
    +------------------+---------+------------------+
    | Name             | Letters | Level            |
    +==================+=========+==================+
    | fortississimo    | fff     | very very loud   |
    +------------------+---------+------------------+
    | fortissimo       | ff      | very loud        |
    +------------------+---------+------------------+
    | forte            | f       | loud             |
    +------------------+---------+------------------+
    | mezzo-forte      | mf      | moderately loud  |
    +------------------+---------+------------------+
    | mezzo-piano      | mp      | moderately quiet |
    +------------------+---------+------------------+
    | piano            | p       | quiet            |
    +------------------+---------+------------------+
    | pianissimo       | pp      | very quiet       |
    +------------------+---------+------------------+
    | pianississimo    | ppp     | very very quiet  |
    +------------------+---------+------------------+
    
    Parameters
    ----------
    min_dynamic : float, optional
        Minimum decibel value for the quietest dynamic (default is -60).
        Must be finite and strictly below ``max_dynamic``.
    max_dynamic : float, optional
        Maximum decibel value for the loudest dynamic (default is -3).
        Must be finite.
    curve : float, optional
        Curve shaping factor. 0 = linear, positive = logarithmic,
        negative = exponential (default is 0). Must be finite.
    dynamics : tuple of str, optional
        Tuple of dynamic markings to use (default is standard 8-level dynamics).

    Raises
    ------
    ValueError
        If fewer than two markings are given; if ``min_dynamic``,
        ``max_dynamic`` or ``curve`` is NaN or infinite; or if
        ``min_dynamic`` is not strictly below ``max_dynamic``.

    Examples
    --------
    >>> dr = DynamicRange()
    >>> dr['f'].db
    -19.285714285714285
    >>> dr.at(0.5).marking
    'mp'
        
    References
    ----------
    .. [1] Wikipedia: Dynamics (music).
       https://en.wikipedia.org/wiki/Dynamics_(music)
    """
    def __init__(self, min_dynamic=-60, max_dynamic=-3, curve=0, dynamics=DYNAMIC_MARKINGS):
        # A range needs two ends. One marking divided by zero when the
        # normalized position was computed; none constructed silently and then
        # made .min_dynamic raise IndexError, a page from the actual mistake.
        dynamics = tuple(dynamics)
        if len(dynamics) < 2:
            raise ValueError(
                f"dynamics must contain at least 2 markings to span a range; "
                f"got {len(dynamics)}: {dynamics}"
            )
        # Every marking's dB is interpolated from these three numbers, so one
        # NaN made every .db in the range NaN, and so did an infinite end
        # (-inf + 0 * inf is NaN). Only .amp refused it, several steps
        # downstream; .db and .ranges passed the NaN on (RETRO-113).
        for name, number in (('min_dynamic', min_dynamic),
                             ('max_dynamic', max_dynamic),
                             ('curve', curve)):
            if not math.isfinite(float(number)):
                raise ValueError(f"{name} must be a finite number; got {number!r}")
        # The markings run from the quietest to the loudest, so the range has
        # to rise (ENV-26). An inverted one made ppp louder than fff, and a
        # flat one gave every marking the same level; both constructed and
        # answered without complaint.
        if not float(min_dynamic) < float(max_dynamic):
            raise ValueError(
                f"min_dynamic must be strictly below max_dynamic, so that the "
                f"quietest marking is quieter than the loudest; got "
                f"min_dynamic={min_dynamic!r}, max_dynamic={max_dynamic!r}"
            )
        self._min_db = min_dynamic
        self._max_db = max_dynamic
        self._curve = curve
        self._dynamics = dynamics
        self._range = self._calculate_range()

    @property
    def min_dynamic(self):
        """Dynamic : The quietest dynamic in the range."""
        return self._range[self._dynamics[0]]
    
    @property
    def max_dynamic(self):
        """Dynamic : The loudest dynamic in the range."""
        return self._range[self._dynamics[-1]]
    
    @property
    def curve(self):
        """float : The curve shaping factor."""
        return self._curve
    
    @property
    def ranges(self):
        """Mapping : Read-only view of dynamic markings to Dynamic objects.

        A ``MappingProxyType``, per this package's read-only-view doctrine.
        The property used to hand out the instance's own dict, so a caller
        assigning through it changed what ``dr['f']`` answered, and a caller
        deleting a key made ``.min_dynamic`` raise KeyError for the rest of
        the object's life.

        The proxy is built per access and deliberately NOT cached. Caching it
        on the instance made a ``DynamicRange`` that had been READ stop being
        copyable and picklable -- a ``mappingproxy`` is neither -- while one
        that had not been read still was. That is the worst available shape for
        a defect: the same object copies fine, then silently stops, depending
        on whether anything happened to touch a property. The cache also bought
        nothing; ``MappingProxyType()`` is an O(1) wrapper.
        """
        return MappingProxyType(self._range)

    def _calculate_range(self):
        min_db = float(self._min_db)
        max_db = float(self._max_db)
        num_dynamics = len(self._dynamics)
        
        result = {}
        for i, dyn in enumerate(self._dynamics):
            normalized_pos = i / (num_dynamics - 1)
            
            if self._curve == 0:
                curved_pos = normalized_pos
            else:
                curved_pos = _curve_progress(normalized_pos, self._curve)
                
            db_value = min_db + curved_pos * (max_db - min_db)
            result[dyn] = Dynamic(dyn, db_value)
            
        return result

    def __getitem__(self, dynamic):
        return self._range[dynamic]

    def at(self, position):
        """
        Get the dynamic at a normalized position within the range.
        
        Parameters
        ----------
        position : float
            Position between 0 and 1, where 0 is the quietest and 1 is the loudest.
            
        Returns
        -------
        Dynamic
            The dynamic at the given position, with interpolated dB value.
            
        Raises
        ------
        ValueError
            If position is not between 0 and 1.
        """
        # per-instance memo — the old @lru_cache on this method was
        # process-global keyed on self and retained every DynamicRange
        # for the life of the interpreter
        memo = self.__dict__.setdefault('_at_memo', {})
        hit = memo.get(position)
        if hit is not None:
            return hit

        if position < 0 or position > 1:
            raise ValueError(f"Position {position} must be between 0 and 1")

        if position == 0:
            result = memo[position] = self._range[self._dynamics[0]]
            return result
        if position == 1:
            result = memo[position] = self._range[self._dynamics[-1]]
            return result
        
        num_dynamics = len(self._dynamics)
        dynamic_positions = np.linspace(0, 1, num_dynamics)
        
        zone_index = 0
        for i in range(num_dynamics - 1):
            if position < dynamic_positions[i + 1]:
                zone_index = i
                break
        else:
            zone_index = num_dynamics - 1
        
        marking = self._dynamics[zone_index]
        
        min_db = float(self._min_db)
        max_db = float(self._max_db)
        
        if self._curve == 0:
            curved_pos = position
        else:
            curved_pos = _curve_progress(position, self._curve)
            
        db_value = min_db + curved_pos * (max_db - min_db)

        result = memo[position] = Dynamic(marking, db_value)
        return result 