"""
Base class for typed musical units with NumPy integration.
"""

import numbers
import numpy as np
from fractions import Fraction

__all__ = ['Unit', '_to_fraction_array']


def _to_fraction_array(value):
    """
    Convert a value to Fraction(s), preserving shape. Accepts int, Fraction, str,
    or array-like of those. Returns ndarray with dtype=object (0-d for scalar).
    """
    if isinstance(value, (list, tuple, np.ndarray)):
        arr = np.asarray(value)
        out = np.array([Fraction(x) for x in arr.flat], dtype=object)
        return out.reshape(arr.shape)
    return np.array(Fraction(value), dtype=object)


def _scaled_frequency(ufunc, inputs):
    """Position of the frequency in ``frequency x ratio``, else ``None``.

    The one mixed operation with a plain musical meaning: a frequency times
    or over a frequency ratio (or a partial number) is a frequency.
    """
    if len(inputs) != 2 or not all(isinstance(x, Unit) for x in inputs):
        return None
    kinds = [x.unit_type for x in inputs]
    if kinds[0] == 'frequency' and kinds[1] in ('ratio', 'partial'):
        return 0 if ufunc in (np.multiply, np.divide) else None
    if kinds[1] == 'frequency' and kinds[0] in ('ratio', 'partial'):
        return 1 if ufunc is np.multiply else None
    return None


class Unit:
    """
    Base class for typed musical units with NumPy integration.

    Wraps a numeric magnitude with unit metadata, supporting transparent
    NumPy array operations via ``__array__`` and ``__array_ufunc__``.

    NumPy's elementwise functions (its ufuncs) keep the unit:
    ``np.add(cent(700), 2)`` is 702 cents. So does a division of two
    quantities in one unit, whose answer is really a plain number: use
    ``.magnitude`` for a ratio of two units. Other NumPy functions, such as
    ``np.clip`` and ``np.mean``, return plain numbers.
    A comparison returns plain booleans. Two different units do not combine:
    ``np.add(cent(700), ratio('3/2'))`` raises ``TypeError``. Two quantities
    in the same unit do, such as a real onset and a real duration, both in
    seconds; the result is of the first one's kind. A frequency may also be
    multiplied or divided by a ratio or a partial, and stays a frequency.

    Parameters
    ----------
    magnitude : scalar or array-like
        The numeric value(s) of the unit.
    unit_type : str
        Identifier for the unit type (e.g., 'frequency', 'amplitude').
    unit_symbol : str, optional
        Display symbol for the unit (default is ``""``).
    """
    def __init__(self, magnitude, unit_type, unit_symbol=""):
        self.magnitude = np.asarray(magnitude)
        self.unit_type = unit_type
        self.unit_symbol = unit_symbol

    def _like(self, magnitude):
        """A unit of this kind with another magnitude."""
        if type(self) is Unit:
            return Unit(magnitude, self.unit_type, self.unit_symbol)
        return type(self)(magnitude)

    def _same_kind(self, other):
        """Same quantity, or two quantities in one unit (onset, duration)."""
        return (self.unit_type == other.unit_type
                or (self.unit_symbol != ''
                    and self.unit_symbol == other.unit_symbol))

    def __array__(self, dtype=None, copy=None):
        return np.array(self.magnitude, dtype=dtype, copy=copy)

    def __array_ufunc__(self, ufunc, method, *inputs, **kwargs):
        # reduceat and at take indices after the first operand
        units = [x for x in inputs if isinstance(x, Unit)]
        kind = units[0] if units else self
        magnitudes = [x.magnitude if isinstance(x, Unit) else x
                      for x in inputs]

        scaled = _scaled_frequency(ufunc, inputs)
        if scaled is not None:
            kind = inputs[scaled]
            magnitudes[1 - scaled] = np.asarray(magnitudes[1 - scaled],
                                                dtype=float)
        else:
            named = [kwargs.get('initial'), *(kwargs.get('out') or ())]
            for other in units[1:] + [x for x in named if isinstance(x, Unit)]:
                if not kind._same_kind(other):
                    raise TypeError(
                        f"{ufunc.__name__} cannot combine {kind.unit_type} "
                        f"({kind}) with {other.unit_type} ({other}): the "
                        f"numbers count different things. Convert one to the "
                        f"unit of the other first, or take the plain numbers "
                        f"with .magnitude."
                    )

        out = kwargs.get('out')
        if out is not None:
            kwargs['out'] = tuple(x.magnitude if isinstance(x, Unit) else x
                                  for x in out)
        if isinstance(kwargs.get('initial'), Unit):
            kwargs['initial'] = kwargs['initial'].magnitude
        result = getattr(ufunc, method)(*magnitudes, **kwargs)
        if out is not None:
            return out[0] if len(out) == 1 else out
        if isinstance(result, tuple):
            return tuple(kind._wrap(r) for r in result)
        return kind._wrap(result)

    def _wrap(self, result):
        """Put the unit back on a result, unless the result is a yes or no."""
        if result is None or np.asarray(result).dtype == bool:
            return result
        return self._like(result)

    def __float__(self):
        return float(self.magnitude)

    def __int__(self):
        return int(self.magnitude)

    def __repr__(self):
        return self.__str__()

    def __str__(self):
        return f"{self.magnitude} {self.unit_symbol}"

    def __getitem__(self, key):
        return self._like(self.magnitude[key])
