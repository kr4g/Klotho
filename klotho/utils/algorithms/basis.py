from fractions import Fraction
from typing import Union, List, Tuple
import sympy as sp

from .ratios import validate_primes
from .factors import to_factors

__all__ = [
    'monzo_from_ratio',
    'ratio_from_monzo',
    'basis_matrix',
    'is_unimodular',
    'change_of_basis',
    'prime_to_generator_coords',
    'generator_to_prime_coords',
    'ratio_from_prime_coords',
    'ratio_from_generator_coords',
]


def monzo_from_ratio(ratio: Union[int, float, Fraction, str], primes: List[int]) -> sp.Matrix:
    """
    Convert a ratio to its monzo (prime exponent vector) representation.
    
    A monzo is a vector of prime exponents that represents a ratio.
    For primes [p1, p2, ..., pn] and ratio r = p1^e1 * p2^e2 * ... * pn^en,
    the monzo is [e1, e2, ..., en].
    
    Parameters
    ----------
    ratio : int, float, Fraction, or str
        The ratio to convert, above 0. Prefer a Fraction or a string: a float
        is taken at its exact binary value, which is right for 1.5 and not
        for 0.1.
    primes : List[int]
        Ordered list of prime numbers defining the basis. It must hold every
        prime the ratio is made of.

    Returns
    -------
    sympy.Matrix
        Column vector of prime exponents.

    Raises
    ------
    ValueError
        If the ratio needs a prime that is not in *primes*, or is not above
        0; or if *primes* is not a list of distinct primes.

    Examples
    --------
    >>> monzo_from_ratio('3/2', [2, 3, 5])
    Matrix([
    [-1],
    [ 1],
    [ 0]])
    
    >>> monzo_from_ratio('5/4', [2, 3, 5])
    Matrix([
    [-2],
    [ 0],
    [ 1]])
    """
    return _monzo(ratio, validate_primes(primes))


def _monzo(ratio, primes) -> sp.Matrix:
    """:func:`monzo_from_ratio` on primes that are already checked.

    Only the primes of the basis are divided out. Factoring the ratio in full
    could take minutes on what a float such as 0.1 turns into.
    """
    given, ratio = ratio, Fraction(ratio)
    if ratio <= 0:
        raise ValueError(f"a ratio must be above 0 to have a monzo; got {given!r}.")
    num, den = ratio.numerator, ratio.denominator
    exponents = []
    for p in primes:
        e = 0
        while num % p == 0:
            num, e = num // p, e + 1
        while den % p == 0:
            den, e = den // p, e - 1
        exponents.append(e)
    if num * den != 1:
        if isinstance(given, float):
            fix = (f"A float is read at its exact binary value, {ratio}; "
                   f"write the ratio as a Fraction or a string, e.g. '1/10'.")
        elif num * den < 10 ** 12:
            missing = ', '.join(str(p) for p in sorted(to_factors(num * den)))
            fix = f"It needs {missing} as well: add it to primes."
        else:
            fix = f"{Fraction(num, den)} is left over."
        raise ValueError(
            f"{given} cannot be written in the primes {list(primes)}. {fix}"
        )
    return sp.Matrix(exponents)


def ratio_from_monzo(monzo: Union[List[int], sp.Matrix], primes: List[int]) -> Fraction:
    """
    Convert a monzo (prime exponent vector) back to a ratio.
    
    Parameters
    ----------
    monzo : List[int] or sympy.Matrix
        Vector of prime exponents, one for each prime.
    primes : List[int]
        Ordered list of prime numbers defining the basis.

    Returns
    -------
    Fraction
        The ratio represented by the monzo.

    Raises
    ------
    ValueError
        If there is not one exponent for each prime, or an exponent is not a
        whole number.

    Examples
    --------
    >>> ratio_from_monzo([-1, 1, 0], [2, 3, 5])
    Fraction(3, 2)
    
    >>> ratio_from_monzo([-2, 0, 1], [2, 3, 5])
    Fraction(5, 4)
    """
    primes = list(primes)
    monzo = _one_exponent_each(monzo, primes, 'monzo', 'prime')
    
    numerator = 1
    denominator = 1
    for exp, prime in zip(monzo, primes):
        if exp > 0:
            numerator *= prime ** exp
        elif exp < 0:
            denominator *= prime ** (-exp)
    return Fraction(numerator, denominator)


def basis_matrix(primes: List[int], generators: List[Union[int, float, Fraction, str]]) -> sp.Matrix:
    """
    Construct the change-of-basis matrix from generator monzos.
    
    The columns of the matrix are the monzos (prime exponent vectors)
    of the generators.
    
    Parameters
    ----------
    primes : List[int]
        Ordered list of prime numbers defining the prime basis. It must hold
        every prime the generators are made of.
    generators : List[Fraction-like]
        List of generator ratios. Length must equal len(primes).

    Returns
    -------
    sympy.Matrix
        Square matrix where column i is the monzo of generator i.

    Raises
    ------
    ValueError
        If a generator needs a prime that is not in *primes*.

    Examples
    --------
    >>> A = basis_matrix([2, 3, 5], ['2/1', '5/4', '6/5'])
    >>> A
    Matrix([
    [ 1, -2,  1],
    [ 0,  0,  1],
    [ 0,  1, -1]])
    """
    primes = validate_primes(primes)
    cols = [_monzo(g, primes) for g in generators]
    return sp.Matrix.hstack(*cols)


def is_unimodular(matrix: sp.Matrix) -> bool:
    """
    Check if an integer matrix is unimodular (det = +/-1).
    
    A unimodular matrix has an integer inverse, meaning it represents
    a valid change of basis that spans the same lattice.
    
    Parameters
    ----------
    matrix : sympy.Matrix
        Square integer matrix to check.

    Returns
    -------
    bool
        True if the matrix is unimodular (det = +/-1), False otherwise.

    Examples
    --------
    >>> A = basis_matrix([2, 3, 5], ['2/1', '5/4', '6/5'])
    >>> is_unimodular(A)
    True
    
    >>> A = basis_matrix([2, 3, 5], ['2/1', '3/2', '5/4'])
    >>> is_unimodular(A)
    False
    """
    det = int(matrix.det())
    return det in (1, -1)


def change_of_basis(
    primes: List[int], 
    generators: List[Union[int, float, Fraction, str]]
) -> Tuple[sp.Matrix, sp.Matrix]:
    """
    Compute the change-of-basis matrices for a generator set.
    
    Given a set of generators, returns both the forward transformation
    matrix A and its inverse A^-1 for converting between prime coordinates
    and generator coordinates.
    
    Parameters
    ----------
    primes : List[int]
        Ordered list of prime numbers defining the prime basis.
    generators : List[Fraction-like]
        List of generator ratios. Must form a unimodular basis.

    Returns
    -------
    Tuple[sympy.Matrix, sympy.Matrix]
        (A, A_inv) where:
        - A converts generator coords to prime coords: x = A @ y
        - A_inv converts prime coords to generator coords: y = A_inv @ x

    Raises
    ------
    ValueError
        If the generators do not form a unimodular basis, or need a prime
        that is not in *primes*.

    Examples
    --------
    >>> primes = [2, 3, 5]
    >>> generators = ['2/1', '5/4', '6/5']
    >>> A, A_inv = change_of_basis(primes, generators)
    >>> is_unimodular(A)
    True
    """
    primes = validate_primes(primes)

    A = basis_matrix(primes, generators)
    det = int(A.det())
    
    if det not in (1, -1):
        raise ValueError(f"generator set is not unimodular (det={det})")
    
    return A, A.inv()


def _is_whole(v) -> bool:
    """Whether a number is whole; sympy's ``Float(2.0) == 2`` can be False."""
    return bool(sp.sympify(v - int(v)).is_zero)


def _whole_coords(coords, name) -> List[int]:
    """Coordinates as ints; ``int(1.7)`` is 1, another point."""
    for given in coords:
        if not _is_whole(given):
            raise ValueError(
                f"{name} must hold whole numbers; got {given!s}. Each one is "
                f"an exponent, so a fraction is not a point of the lattice."
            )
    return [int(v) for v in coords]


def _one_exponent_each(coords, basis, name, member) -> List[int]:
    """*coords* as ints, refused unless there is one for each of *basis*."""
    coords = list(coords)
    if len(coords) != len(basis):
        raise ValueError(
            f"{name} needs one exponent for each {member}: got {len(coords)} "
            f"exponents {coords} for {len(basis)} {member}s. Write 0 for a "
            f"{member} that is not used."
        )
    return _whole_coords(coords, name)


def _whole_product(matrix, coords, name, matrix_name) -> List[int]:
    """``matrix * coords`` as ints, or a refusal that says which is at fault."""
    coords = list(coords)
    result = matrix * sp.Matrix(_whole_coords(coords, name))
    if not all(_is_whole(v) for v in result):
        entry = next(v for v in matrix if not _is_whole(v))
        raise ValueError(
            f"{name} {coords} has no whole-number coordinates here, because "
            f"{matrix_name} holds {entry}, which is not a whole number. Take "
            f"A and A_inv from change_of_basis: it accepts only generators "
            f"that reach every ratio of the primes, and then both matrices "
            f"hold whole numbers."
        )
    return [int(v) for v in result]


def prime_to_generator_coords(
    prime_coords: Union[List[int], sp.Matrix], 
    A_inv: sp.Matrix
) -> List[int]:
    """
    Convert prime coordinates to generator coordinates.
    
    Given a ratio expressed in prime coordinates (monzo), compute
    its representation in the generator basis.
    
    Parameters
    ----------
    prime_coords : List[int] or sympy.Matrix
        Prime exponent vector (monzo).
    A_inv : sympy.Matrix
        Inverse of the basis matrix (from change_of_basis).

    Returns
    -------
    List[int]
        Generator exponent vector.

    Raises
    ------
    ValueError
        If a coordinate is not a whole number, or if the point has no
        whole-number coordinates because ``A_inv`` holds fractions. The
        ``A_inv`` of :func:`change_of_basis` never does.

    Examples
    --------
    >>> A, A_inv = change_of_basis([2, 3, 5], ['2/1', '5/4', '6/5'])
    >>> prime_to_generator_coords([-2, 0, 1], A_inv)  # monzo of 5/4
    [0, 1, 0]
    """
    return _whole_product(A_inv, prime_coords, 'prime_coords', 'A_inv')


def generator_to_prime_coords(
    gen_coords: Union[List[int], sp.Matrix], 
    A: sp.Matrix
) -> List[int]:
    """
    Convert generator coordinates to prime coordinates.
    
    Given a ratio expressed in the generator basis, compute
    its representation in prime coordinates (monzo).
    
    Parameters
    ----------
    gen_coords : List[int] or sympy.Matrix
        Generator exponent vector.
    A : sympy.Matrix
        The basis matrix (from change_of_basis).

    Returns
    -------
    List[int]
        Prime exponent vector (monzo).

    Raises
    ------
    ValueError
        If a coordinate is not a whole number, or if the result is not one
        because ``A`` holds fractions. A matrix from :func:`basis_matrix` or
        :func:`change_of_basis` never does.

    Examples
    --------
    >>> A, A_inv = change_of_basis([2, 3, 5], ['2/1', '5/4', '6/5'])
    >>> generator_to_prime_coords([0, 1, 0], A)  # 5/4 in generator coords
    [-2, 0, 1]
    """
    return _whole_product(A, gen_coords, 'gen_coords', 'A')


def ratio_from_prime_coords(
    primes: List[int], 
    prime_coords: Union[List[int], sp.Matrix]
) -> Fraction:
    """
    Compute a ratio from its prime coordinates (monzo).
    
    This is an alias for ratio_from_monzo for clarity in coordinate
    conversion contexts.
    
    Parameters
    ----------
    primes : List[int]
        Ordered list of prime numbers defining the prime basis.
    prime_coords : List[int] or sympy.Matrix
        Prime exponent vector (monzo).

    Returns
    -------
    Fraction
        The ratio represented by the coordinates.

    Examples
    --------
    >>> ratio_from_prime_coords([2, 3, 5], [-2, 0, 1])
    Fraction(5, 4)
    """
    primes = validate_primes(primes)
    return ratio_from_monzo(prime_coords, primes)


def ratio_from_generator_coords(
    generators: List[Union[int, float, Fraction, str]], 
    gen_coords: Union[List[int], sp.Matrix]
) -> Fraction:
    """
    Compute a ratio from its generator coordinates.
    
    Parameters
    ----------
    generators : List[Fraction-like]
        The generator ratios defining the basis.
    gen_coords : List[int] or sympy.Matrix
        Generator exponent vector, one exponent for each generator.

    Returns
    -------
    Fraction
        The ratio represented by the coordinates.

    Raises
    ------
    ValueError
        If there is not one exponent for each generator, or an exponent is
        not a whole number.

    Examples
    --------
    >>> generators = ['2/1', '5/4', '6/5']
    >>> ratio_from_generator_coords(generators, [0, 1, 1])
    Fraction(3, 2)
    """
    generators = [Fraction(g) for g in generators]
    
    gen_coords = _one_exponent_each(
        gen_coords, generators, 'gen_coords', 'generator')
    
    result = Fraction(1, 1)
    for g, e in zip(generators, gen_coords):
        if e != 0:
            result *= g ** e
    
    return result
