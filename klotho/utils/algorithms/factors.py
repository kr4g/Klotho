from fractions import Fraction
import numbers
from sympy import factorint, primepi, isprime
from typing import Union, Dict, List, Optional, Sequence
from functools import lru_cache
import numpy as np
import sympy as sp

from klotho.utils.algorithms.exact_solve import precompute_exact_solver, solve_exact

def to_factors(value: Union[int, Fraction, str]) -> Dict[int, int]:
    """
    Convert a numeric value to its prime factorization representation.
    
    Decompose a rational number into its prime factors, returning a dictionary
    mapping prime numbers to their exponents. Negative exponents represent
    factors in the denominator.

    Parameters
    ----------
    value : int, Fraction, or str
        The value to factorize. Can be an integer (a numpy integer too),
        Fraction object, or string representation of a fraction (e.g.,
        '3/2'). A float is refused: it is rarely the ratio that was meant.

    Returns
    -------
    Dict[int, int]
        Dictionary mapping prime numbers to their exponents. Positive
        exponents represent factors in the numerator, negative exponents
        represent factors in the denominator.

    Raises
    ------
    TypeError
        If input type is not supported.
    ValueError
        If the value is zero or negative. Prime factorization is defined
        only for positive rationals.

    Notes
    -----
    Zero and negative values used to come back carrying keys that are not
    primes -- ``to_factors(0)`` was ``{0: 1}`` and ``to_factors(-6)`` was
    ``{2: 1, 3: 1, -1: 1}``, following sympy's ``factorint`` convention.
    Every consumer here reads the keys as primes, so the ``0`` or ``-1``
    entry surfaced far downstream as an error about a *lattice* or a
    *basis*, pointing away from the actual bad input. Refusing here names
    the real problem at the place it enters.

    Examples
    --------
    Factor an integer:

    >>> to_factors(12)
    {2: 2, 3: 1}

    Factor a fraction:

    >>> to_factors(Fraction(3, 2))
    {3: 1, 2: -1}

    Factor from string representation:

    >>> to_factors('5/4')
    {5: 1, 2: -2}
    """
    if isinstance(value, str):
        ratio = Fraction(value)
    elif isinstance(value, numbers.Rational):
        ratio = Fraction(int(value.numerator), int(value.denominator))
    else:
        raise TypeError(
            f"to_factors takes an int, a Fraction or a string such as '3/2'; "
            f"got {type(value).__name__}: {value!r}."
        )
    if ratio <= 0:
        raise ValueError(
            f"to_factors requires a positive value, got {value!r}. Prime "
            "factorization is defined only for positive rationals."
        )
    # callers may mutate the returned dict, so the memo stores an
    # immutable snapshot (factorint dominates the cost: this sits under
    # indigestibility, interval-cost, and coordinate paths)
    return dict(_to_factors_cached(ratio))


@lru_cache(maxsize=8192)
def _to_factors_cached(ratio: Fraction):
    num_factors = factorint(ratio.numerator)
    den_factors = factorint(ratio.denominator)
    for p, e in den_factors.items():
        num_factors[p] = num_factors.get(p, 0) - e
    return tuple(num_factors.items())

def from_factors(factors: Dict[int, int]) -> Fraction:
    """
    Reconstruct a fraction from its prime factorization.
    
    Convert a dictionary of prime factors back to a Fraction object.
    Positive exponents contribute to the numerator, negative exponents
    contribute to the denominator.

    Parameters
    ----------
    factors : Dict[int, int]
        Dictionary mapping prime numbers to their exponents. Positive
        exponents represent factors in the numerator, negative exponents
        represent factors in the denominator. An exponent of 0 is allowed
        and changes nothing; :func:`to_factors` does not write it back.

    Returns
    -------
    Fraction
        The reconstructed fraction from the prime factorization.

    Raises
    ------
    TypeError
        If an exponent is not a whole number.
    ValueError
        If a key is not a prime.

    Examples
    --------
    Reconstruct from prime factors:
    
    >>> from_factors({2: 2, 3: 1})
    Fraction(12, 1)
    
    Handle negative exponents:
    
    >>> from_factors({2: -1, 3: 1})
    Fraction(3, 2)
    
    Empty factorization returns 1:
    
    >>> from_factors({})
    Fraction(1, 1)
    """
    numerator = 1
    denominator = 1
    for prime, exp in factors.items():
        if not isinstance(prime, numbers.Integral) or not isprime(int(prime)):
            raise ValueError(
                f"the keys of a factorization must be primes; got {prime!r}. "
                f"Split it into its prime factors, e.g. {{2: 2}} for 4."
            )
        if isinstance(exp, bool) or not isinstance(exp, numbers.Integral):
            raise TypeError(
                f"the exponent of {prime} must be a whole number; got "
                f"{type(exp).__name__}: {exp!r}."
            )
        prime, exp = int(prime), int(exp)      # numpy integers overflow
        if exp > 0:
            numerator *= prime ** exp
        elif exp < 0:
            denominator *= prime ** (-exp)
    return Fraction(numerator, denominator)

@lru_cache(maxsize=256)
def nth_prime(prime: int) -> int:
    """
    Find the index (position) of a prime number in the sequence of primes.
    
    Determine which position a given prime number occupies in the ordered
    sequence of all prime numbers (2 is 1st, 3 is 2nd, 5 is 3rd, etc.).

    Parameters
    ----------
    prime : int
        The prime number to find the index for. Must be a valid prime number.
    
    Returns
    -------
    int
        The 1-based index of the prime in the sequence of all primes.

    Raises
    ------
    ValueError
        If the input number is not prime.

    Examples
    --------
    Find index of small primes:
    
    >>> nth_prime(2)
    1
    
    >>> nth_prime(3)
    2
    
    >>> nth_prime(7)
    4
    
    >>> nth_prime(11)
    5
    """
    if not isprime(prime):
        raise ValueError(f"{prime} is not a prime number")

    # pi(p) IS the ordinal of a prime p — the old loop recomputed
    # sympy.prime(n) for every n up to the answer
    return int(primepi(prime))


@lru_cache(maxsize=256)
def _prime_at(index: int) -> int:
    """The ``index``-th prime, 1-based: ``_prime_at(1) == 2``.

    Inverse of :func:`nth_prime`, and cached for the same reason:
    ``factors_to_lattice_vector`` walks ``1..target_size`` on every call
    and ``ratios_to_coordinates`` calls it once per ratio.
    """
    return int(sp.prime(index))

def factors_to_lattice_vector(factors: Dict[int, int], vector_size: Optional[int] = None) -> np.ndarray:
    """
    Convert a prime-factor dictionary to a prime-coordinate vector.
    
    Transform a dictionary of prime factors into a vector in prime basis space.
    This is efficient when factors are already available and factorization work
    can be skipped.

    Parameters
    ----------
    factors : Dict[int, int]
        Dictionary mapping prime numbers to their exponents.
    vector_size : int, optional
        Target size for the output vector. Must be at least as large as
        needed to represent the largest prime factor. If None, uses the
        minimum required size. Default is None.

    Returns
    -------
    numpy.ndarray
        Immutable vector of prime exponents with optional zero-padding.
        Position ``i`` corresponds to the (i+1)-th prime.

    Raises
    ------
    ValueError
        If ``vector_size`` is too small to represent the highest prime.

    Examples
    --------
    Convert factors to minimal vector:
    
    >>> factors = {2: 1, 3: 1, 5: -1}
    >>> factors_to_lattice_vector(factors)
    array([ 1,  1, -1])
    
    Convert with padding:
    
    >>> factors_to_lattice_vector(factors, vector_size=5)
    array([ 1,  1, -1,  0,  0])

    Notes
    -----
    Returned arrays are immutable.
    """
    if not factors:
        arr = np.zeros(vector_size or 1, dtype=int)
        arr.setflags(write=False)
        return arr
    
    max_prime = max(factors.keys())
    min_size = nth_prime(max_prime)
    
    if vector_size is not None and vector_size < min_size:
        raise ValueError(f"vector_size ({vector_size}) must be at least {min_size} to represent prime {max_prime}")
    
    target_size = vector_size or min_size
    primes = [_prime_at(i) for i in range(1, target_size + 1)]
    arr = np.array([factors.get(p, 0) for p in primes], dtype=int)
    arr.setflags(write=False)
    return arr

def _exact_ratio(ratio) -> Fraction:
    """The ratio as a Fraction; a float is refused, whatever its value.

    ``Fraction(0.1)`` is 3602879701896397/36028797018963968, and factoring a
    number of that size takes so long that a notebook looks frozen.
    """
    if isinstance(ratio, numbers.Real) and not isinstance(ratio, numbers.Rational):
        raise TypeError(
            f"ratio must be an int, a Fraction or a string; got "
            f"{type(ratio).__name__}: {ratio!r}. A float is not exact: write "
            f"Fraction(1, 10) or '1/10', not 0.1."
        )
    return Fraction(ratio)


def ratio_to_coordinate(
    ratio: Union[int, Fraction, str],
    vector_size: Optional[int] = None,
    generators: Optional[Sequence[Union[int, Fraction, str]]] = None,
    basis_primes: Optional[Sequence[int]] = None,
) -> np.ndarray:
    """
    Convert a ratio to a coordinate vector.

    Behavior depends on ``generators``:

    - If ``generators`` is ``None``, return prime coordinates (monzo-style) in
      the canonical prime basis.
    - If ``generators`` is provided, solve for integer generator coordinates
      using ``basis_primes`` and a linear Diophantine system.

    Parameters
    ----------
    ratio : int | Fraction | str
        Ratio to convert. Floats are not accepted.
    vector_size : int, optional
        Output length. If larger than required, result is zero-padded.
        If smaller, raises ``ValueError``.
    generators : sequence[int | Fraction | str], optional
        Generator basis used for coordinates. Floats are not accepted.
    basis_primes : sequence[int], optional
        Prime basis used to express generator monzos. If omitted, inferred from
        the generator factorizations.

    Returns
    -------
    numpy.ndarray
        Immutable integer coordinate vector.

    Raises
    ------
    TypeError
        If the ratio or a generator is a float.
    ValueError
        If the basis is invalid, if representation is not unique/integer, or if
        ``vector_size`` is inconsistent.
    """
    ratio_fraction = _exact_ratio(ratio)
    if generators is None:
        factors = to_factors(ratio_fraction)
        return factors_to_lattice_vector(factors, vector_size)

    parsed_generators: List[Fraction] = []
    for g in generators:
        if isinstance(g, (float, np.floating)):
            raise TypeError("generators must be int, Fraction, or str; floats are not supported")
        parsed_generators.append(Fraction(g))
    if not parsed_generators:
        raise ValueError("generators must not be empty")

    if basis_primes is None:
        all_primes = set()
        for g in parsed_generators:
            all_primes.update(to_factors(g).keys())
        primes = sorted(all_primes)
    else:
        primes = [int(p) for p in basis_primes]
    if len(set(primes)) != len(primes):
        raise ValueError("basis_primes must be unique")
    if any(not isprime(p) for p in primes):
        raise ValueError("basis_primes must contain only prime numbers")

    ratio_factors = to_factors(ratio_fraction)
    missing_primes = [p for p, e in ratio_factors.items() if e != 0 and p not in primes]
    if missing_primes:
        raise ValueError(
            f"ratio contains primes not present in basis_primes: {sorted(missing_primes)}"
        )

    solver = _generator_solver(tuple(parsed_generators), tuple(primes))
    x = [ratio_factors.get(p, 0) for p in primes]
    status, y = solve_exact(solver, x)
    if status == 'inconsistent':
        raise ValueError("ratio is not representable with provided generators")
    if status == 'non_unique':
        raise ValueError("ratio does not have a unique integer coordinate in provided generators")
    if any(v.denominator != 1 for v in y):
        raise ValueError("ratio is not representable with integer generator coordinates")

    coord = [int(v) for v in y]
    if vector_size is not None:
        if vector_size < len(coord):
            raise ValueError(
                f"vector_size ({vector_size}) must be at least {len(coord)} for provided generators"
            )
        if vector_size > len(coord):
            coord = coord + [0] * (vector_size - len(coord))
    arr = np.array(coord, dtype=int)
    arr.setflags(write=False)
    return arr


@lru_cache(maxsize=256)
def _generator_solver(parsed_generators, primes):
    """Precomputed exact solver per (generators, primes) basis — the
    batch loop in ratios_to_coordinates hits the same basis per call."""
    return precompute_exact_solver(
        [
            [to_factors(g).get(p, 0) for g in parsed_generators]
            for p in primes
        ]
    )


def ratios_to_coordinates(
    ratios: Sequence[Union[int, Fraction, str]],
    vector_size: Optional[int] = None,
    generators: Optional[Sequence[Union[int, Fraction, str]]] = None,
    basis_primes: Optional[Sequence[int]] = None,
) -> List[np.ndarray]:
    """
    Convert multiple ratios to coordinate vectors.

    This is the batch companion to ``ratio_to_coordinate`` and preserves input
    order in the returned list.

    Parameters
    ----------
    ratios : sequence[int | Fraction | str]
        Ratios to convert. Floats are not accepted.
    vector_size : int, optional
        Target output length for each coordinate vector.
    generators : sequence[int | Fraction | str], optional
        Generator basis for conversion. If omitted, prime coordinates are used.
    basis_primes : sequence[int], optional
        Prime basis used with ``generators``.

    Returns
    -------
    list[numpy.ndarray]
        Immutable coordinate vectors aligned with input order.

    Raises
    ------
    TypeError
        If a ratio or a generator is a float.
    """
    ratios_list = list(ratios)
    if generators is None and vector_size is None:
        all_factors = [to_factors(_exact_ratio(ratio)) for ratio in ratios_list]
        all_primes = set()
        for factors in all_factors:
            all_primes.update(factors.keys())
        if all_primes:
            max_prime = max(all_primes)
            inferred_size = nth_prime(max_prime)
        else:
            inferred_size = 1
        return [
            ratio_to_coordinate(
                ratio=ratio,
                vector_size=inferred_size,
                generators=generators,
                basis_primes=basis_primes,
            )
            for ratio in ratios_list
        ]
    return [
        ratio_to_coordinate(
            ratio=ratio,
            vector_size=vector_size,
            generators=generators,
            basis_primes=basis_primes,
        )
        for ratio in ratios_list
    ]
