"""Prime factors, monzos and generator coordinates: exact answers, or a
refusal that names what is wrong."""
from decimal import Decimal
from fractions import Fraction as F

import numpy as np
import pytest
import sympy as sp

from klotho.utils.algorithms import factors as factors_module
from klotho.utils.algorithms import (
    basis_matrix, change_of_basis, from_factors, generator_to_prime_coords,
    monzo_from_ratio, prime_to_generator_coords, ratio_from_monzo,
    ratio_to_coordinate, ratios_to_coordinates, to_factors, validate_primes)


# ------------------------------------------------- a float is not a ratio

@pytest.mark.parametrize('call', [
    lambda: ratio_to_coordinate(0.1),
    lambda: ratio_to_coordinate(0.2, generators=['3/2', 2]),
    lambda: ratios_to_coordinates([0.1, '3/2']),
    lambda: ratios_to_coordinates([0.1], vector_size=3),
])
def test_a_float_ratio_is_refused_before_it_is_factored(call, monkeypatch):
    """0.1 is 3602879701896397/36028797018963968, which used to hang here."""
    def _factoring(n):
        raise AssertionError(f'factoring {n}')
    monkeypatch.setattr(factors_module, 'factorint', _factoring)
    with pytest.raises(TypeError, match='ratio must be .*float.*Fraction'):
        call()


@pytest.mark.parametrize('bad', [1.5, 0.25, float('nan'), np.float32(1.5),
                                 np.float64(2.0)])
def test_no_float_is_let_through(bad):
    with pytest.raises(TypeError, match='float'):
        ratio_to_coordinate(bad)
    with pytest.raises(TypeError, match='float'):
        ratio_to_coordinate('3/2', generators=[bad, 2])


def test_exact_ratios_still_have_coordinates():
    for spelled in ('3/2', F(3, 2)):
        assert ratio_to_coordinate(spelled).tolist() == [-1, 1]
    assert ratio_to_coordinate(np.int64(6)).tolist() == [1, 1]


@pytest.mark.parametrize('value, factors', [
    (np.int64(12), {2: 2, 3: 1}), (np.int8(7), {7: 1}),
    ('5/4', {5: 1, 2: -2}), (F(3, 2), {3: 1, 2: -1}), (1, {}),
])
def test_to_factors_by_hand(value, factors):
    assert to_factors(value) == factors


@pytest.mark.parametrize('bad', [1.5, None, Decimal('1.5'), [2], np.float32(2)])
def test_to_factors_names_what_it_takes(bad):
    with pytest.raises(TypeError) as e:
        to_factors(bad)
    said = str(e.value)
    assert type(bad).__name__ in said and 'Fraction' in said and "'3/2'" in said


# ---------------------------------------------------------- from_factors

@pytest.mark.parametrize('factors, ratio', [
    ({}, F(1)), ({2: 2, 3: 1}, F(12)), ({2: -1, 3: 1}, F(3, 2)),
    ({2: 1, 3: 0}, F(2)), ({np.int64(2): np.int64(70)}, F(2 ** 70)),
    ({7: -30}, F(1, 7 ** 30)),
])
def test_from_factors_by_hand(factors, ratio):
    assert from_factors(factors) == ratio
    assert to_factors(ratio) == {p: e for p, e in factors.items() if e}


@pytest.mark.parametrize('key', [4, 1, 0, -1, -3, 9, 2.0, '2', F(2), True, None])
@pytest.mark.parametrize('exponent', [1, 0, -1])
def test_from_factors_refuses_a_key_that_is_not_a_prime(key, exponent):
    with pytest.raises(ValueError, match='must be primes') as e:
        from_factors({3: 1, key: exponent})
    assert repr(key) in str(e.value)


@pytest.mark.parametrize('exponent', [1.5, 1.0, '1', None, True, F(1)])
def test_from_factors_refuses_an_exponent_that_is_not_an_int(exponent):
    with pytest.raises(TypeError, match='exponent of 2'):
        from_factors({2: exponent})


# ------------------------------------------------------- validate_primes

@pytest.mark.parametrize('given', [
    [np.float32(3.0), 5], [np.float16(3.0), np.float64(5.0)],
    [np.int8(3), np.int64(5)], ['3', 5], ['3.0', '10/2'], [Decimal(3), F(5)],
    np.array([3, 5]), np.array([3, 5], dtype=np.float32), (3, 5),
])
def test_validate_primes_reads_whole_numbers_in_any_type(given):
    out = validate_primes(given)
    assert out == [3, 5] and all(type(p) is int for p in out)


@pytest.mark.parametrize('bad', [
    np.float32(2.5), np.float32('nan'), np.float32('inf'), float('nan'),
    '3/2', 'three', None])
def test_validate_primes_refuses_what_is_not_whole(bad):
    with pytest.raises(ValueError, match='whole numbers'):
        validate_primes([2, bad])


def test_validate_primes_refuses_a_bare_string():
    """'35' used to be read as the list 3, 5."""
    for bad in ('35', '2', ''):
        with pytest.raises(TypeError, match='list of primes'):
            validate_primes(bad)
    assert 'string' in validate_primes.__doc__


# ---------------------------------------------------------------- monzos

@pytest.mark.parametrize('ratio, primes, monzo', [
    ('3/2', [2, 3, 5], [-1, 1, 0]), ('5/4', [2, 3, 5], [-2, 0, 1]),
    ('7/4', [2, 7], [-2, 1]), (1.5, [2, 3], [-1, 1]), (1, [2, 3], [0, 0]),
    ('81/80', [5, 3, 2], [-1, 4, -4]),          # the order of the primes
    ('3/2', ['2', 3.0], [-1, 1]),               # used to be all zeros
    (F(3 * 2 ** 400), [2, 3], [400, 1]),
])
def test_monzo_by_hand(ratio, primes, monzo):
    out = monzo_from_ratio(ratio, primes)
    assert out == sp.Matrix(monzo)
    assert ratio_from_monzo(out, validate_primes(primes)) == F(ratio)


@pytest.mark.parametrize('ratio, primes, missing', [
    ('7/4', [2, 3, 5], '7'), ('4/7', [2, 3, 5], '7'), ('1/49', [2, 3, 5], '7'),
    ('77/64', [2, 3, 5], '7, 11'), (6, [3], '2'),
])
def test_a_prime_outside_the_basis_is_named(ratio, primes, missing):
    with pytest.raises(ValueError) as e:
        monzo_from_ratio(ratio, primes)
    said = str(e.value)
    assert f'{ratio} cannot be written' in said and f'needs {missing} as' in said
    with pytest.raises(ValueError, match='cannot be written'):
        basis_matrix(primes, [ratio] + primes[1:])
    with pytest.raises(ValueError, match='cannot be written'):
        change_of_basis(primes, [ratio] + primes[1:])


def test_a_float_that_is_not_the_ratio_meant_is_named():
    with pytest.raises(ValueError, match='0.1 cannot be written.*binary value'):
        monzo_from_ratio(0.1, [2, 3, 5])


@pytest.mark.parametrize('ratio', [0, -2, '-3/2', '0/1'])
def test_a_ratio_must_be_above_zero(ratio):
    with pytest.raises(ValueError, match='above 0'):
        monzo_from_ratio(ratio, [2, 3])


def test_a_basis_is_made_of_primes():
    with pytest.raises(ValueError, match='must be prime'):
        monzo_from_ratio('3/2', [4, 3])
    with pytest.raises(ValueError, match='unique'):
        basis_matrix([2, 2], [2, 4])


# ------------------------------------------- prime and generator coords

def test_coordinates_go_there_and_back():
    A, A_inv = change_of_basis([2, 3, 5], ['2/1', '5/4', '6/5'])
    # 3/2 = 5/4 * 6/5
    assert prime_to_generator_coords([-1, 1, 0], A_inv) == [0, 1, 1]
    assert generator_to_prime_coords([0, 1, 1], A) == [-1, 1, 0]
    assert prime_to_generator_coords(sp.Matrix([-1.0, 1.0, 0.0]), A_inv) == [0, 1, 1]
    assert prime_to_generator_coords((x for x in (-1, 1, 0)), A_inv) == [0, 1, 1]


def test_generators_that_do_not_reach_the_ratio_are_named():
    # 4 and 3 reach 4 and 12, not 2
    A_inv = basis_matrix([2, 3], [4, 3]).inv()
    assert prime_to_generator_coords([2, 1], A_inv) == [1, 1]
    with pytest.raises(ValueError) as e:
        prime_to_generator_coords([1, 0], A_inv)
    said = str(e.value)
    assert 'prime_coords [1, 0]' in said and 'A_inv holds 1/2' in said
    assert 'change_of_basis' in said
    with pytest.raises(ValueError, match='A holds 1/2'):
        generator_to_prime_coords([1, 0], sp.Matrix([[sp.Rational(1, 2), 0],
                                                     [0, 1]]))


def test_a_fractional_coordinate_is_not_rounded_down():
    A, A_inv = change_of_basis([2, 3], [2, 3])
    for bad in (1.7, F(3, 2), sp.Rational(1, 2)):
        with pytest.raises(ValueError, match='gen_coords must hold whole'):
            generator_to_prime_coords([bad, 0], A)
        with pytest.raises(ValueError, match='prime_coords must hold whole'):
            prime_to_generator_coords([bad, 0], A_inv)


def test_a_matrix_of_whole_floats_counts_as_whole():
    assert prime_to_generator_coords([2, 1], sp.Matrix([[1.5, 0], [0, 1.0]])) == [3, 1]
