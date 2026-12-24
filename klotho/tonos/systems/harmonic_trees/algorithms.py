from typing import Union, Tuple

__all__ = [
    'measure_partials',
]

def _multiple(partial):
    """The frequency multiple of a partial number; ``-n`` is the undertone ``1/n``."""
    if partial > 0:
        return partial
    if partial < 0:
        return 1 / abs(partial)
    raise ValueError(
        f"measure_partials cannot use partial {partial!r}: a partial is a "
        f"positive number, or a negative one for an undertone (-2 is 1/2)."
    )

def measure_partials(partials:Tuple[int], f:Union[int,float]=1):
    """
    Recursively compute absolute partial values from a nested partial specification.

    Supports both flat sequences of partials and nested ``(factor, sub_partials)``
    tuples for hierarchical harmonic structures.

    Parameters
    ----------
    partials : tuple
        Partial numbers. An element may be a number or a
        ``(factor, sub_partials)`` tuple for recursion. A negative partial
        or factor ``-n`` is the undertone ``1/n``.
    f : int or float, optional
        Cumulative multiplication factor from parent levels. Default is 1.

    Returns
    -------
    tuple
        Flat tuple of computed partial values.

    Raises
    ------
    ValueError
        If a partial or factor is 0 or NaN.

    Examples
    --------
    >>> measure_partials((2, -2, (3, (1, 2))))
    (2, 0.5, 3, 6)
    """
    result = []
    for s in partials:
        if isinstance(s, tuple):
            F, P = s
            result.extend(measure_partials(P, f * _multiple(F)))
        else:
            result.append(f * _multiple(s))
    return tuple(result)
