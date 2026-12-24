"""ParameterField.gradient and find_navigation_path, against hand values."""
import numpy as np
import pytest

from klotho.thetos import ParameterField
from klotho.thetos.parameters.parameter_fields.algorithms import (
    find_navigation_path)
from klotho.topos.graphs.lattices import Lattice


def _field(values, resolution, **kw):
    """A field holding ``values(*coord)``, a function of the COORDINATE."""
    field = ParameterField(len(resolution), list(resolution), **kw)
    for c in field.coords:
        field[c] = values(*c)
    return field


# --------------------------------------------------------------- gradient

@pytest.mark.parametrize('coord', [
    (0, 0), (2, -1), (4, 0), (-4, 0), (0, 4), (4, 4), (-4, 4), (4, -4)])
def test_a_plane_has_its_own_slope_everywhere(coord):
    """Inside, on an edge and in a corner alike."""
    field = _field(lambda x, y: 3 * x - 2 * y + 7, (4, 4))
    np.testing.assert_allclose(field.gradient(coord), [3, -2], atol=1e-12)


def test_the_central_difference_of_a_curve():
    field = _field(lambda x: x ** 3, (4,))
    # ((x + 1)^3 - (x - 1)^3) / 2 = 3 x^2 + 1
    for x in range(-3, 4):
        np.testing.assert_allclose(field.gradient((x,)), [3 * x * x + 1],
                                   atol=1e-12)
    # at the two ends, the step that is there: 64 - 27
    np.testing.assert_allclose(field.gradient((4,)), [37], atol=1e-12)
    np.testing.assert_allclose(field.gradient((-4,)), [37], atol=1e-12)


def test_the_unit_is_the_lattice_step_not_the_range():
    # x runs from -1 to 1 in 20 steps of 0.1, so 5 * x climbs 0.5 a step
    field = ParameterField(1, 10, lambda p: 5 * p[:, 0])
    np.testing.assert_allclose(field.gradient((3,)), [0.5], atol=1e-12)


def test_three_dimensions_and_uneven_resolution():
    field = _field(lambda x, y, z: x + 10 * y + 100 * z, (1, 2, 3),
                   bipolar=False)
    for coord in [(0, 0, 0), (1, 2, 3), (0, 1, 2)]:
        np.testing.assert_allclose(field.gradient(coord), [1, 10, 100],
                                   atol=1e-10)


def test_a_periodic_field_steps_across_the_seam():
    # seven points in a ring, -3 .. 3; the neighbours of 3 are 2 and -3
    values = {-3: 5.0, -2: 1.0, -1: 0.0, 0: 2.0, 1: 4.0, 2: 11.0, 3: 6.0}
    ring = _field(lambda x: values[x], (3,), periodic=True)
    np.testing.assert_allclose(ring.gradient((3,)), [(5 - 11) / 2], atol=1e-12)
    np.testing.assert_allclose(ring.gradient((-3,)), [(1 - 6) / 2], atol=1e-12)
    np.testing.assert_allclose(ring.gradient((0,)), [(4 - 0) / 2], atol=1e-12)


def test_diagonal_edges_do_not_bend_a_plane():
    from klotho.tonos import Tonnetz
    field = ParameterField.from_lattice(Tonnetz(resolution=2), lambda p: p[:, 0])
    for x, y in field.coords:
        field[(x, y)] = 3 * x - 2 * y
    np.testing.assert_allclose(field.gradient((0, 0)), [3, -2], atol=1e-12)


def test_a_coordinate_outside_the_field_is_refused():
    with pytest.raises(KeyError, match='not found in field'):
        ParameterField(2, 2).gradient((3, 0))


# ------------------------------------------------------------------- path

def test_the_path_by_hand_in_a_bipolar_field():
    field = _field(lambda x, y: 100 * x + y, (10, 10))
    path = find_navigation_path(field, steps=4, frequency=np.pi / 2)
    # x = 10 sin a cos .3a,  y = 10 cos 1.5a sin .4a,  a = 0, 90, 180, 270 deg
    # (0, 0)  (8.91, -4.16)  (0, 0)  (-1.56, 6.73)
    assert path == [((0, 0), 0.0), ((9, -4), 896.0), ((0, 0), 0.0),
                    ((-2, 7), -193.0)]


def test_the_path_by_hand_in_a_unipolar_field():
    field = _field(lambda x, y: 100 * x + y, (10, 10), bipolar=False)
    path = find_navigation_path(field, steps=4, frequency=np.pi / 2)
    # the same figure at half the size around (5, 5):
    # (5, 5)  (9.46, 2.92)  (5, 5)  (4.22, 8.36)
    assert [c for c, _ in path] == [(5, 5), (9, 3), (5, 5), (4, 8)]


def test_the_path_stays_in_the_field_and_reads_its_values():
    field = _field(lambda x, y, z: x * y + z, (4, 3, 2))
    path = find_navigation_path(field, steps=300)
    assert len(path) == 300 and len({c for c, _ in path}) > 20
    for (x, y, z), value in path:
        assert (x, y, z) in field and value == x * y + z


def test_a_path_of_no_steps_is_empty_and_a_plain_lattice_walks():
    assert find_navigation_path(ParameterField(1, 3), steps=0) == []
    assert [c for c, _ in find_navigation_path(Lattice(resolution=[2, 2]),
                                               steps=1)] == [(0, 0)]
