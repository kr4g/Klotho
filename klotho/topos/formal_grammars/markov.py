"""
Weighted random walks over transition tables.
"""

from klotho.utils._rng import _coerce_rng

__all__ = ['markov_walk']


def markov_walk(table, start=None, length=16, rng=None):
    """
    Walk a first-order Markov chain.

    Parameters
    ----------
    table : dict
        Mapping of state to ``{next_state: weight}`` transition options.
        A state with no row, or an empty one, can only end the walk.
    start : hashable, optional
        Starting state. Defaults to a random key of *table*.
    length : int, optional
        Total path length (including the start). Default is 16; ``0`` gives
        an empty list.
    rng : random.Random or int, optional
        Source of randomness (or a seed).

    Returns
    -------
    list
        The visited states, starting with *start*.

    Raises
    ------
    ValueError
        If the walk must go on from a state that has no transitions, if
        *length* is negative, or if there is no state to start from.

    Examples
    --------
    >>> table = {0: {3: 6, 4: 6}, 3: {4: 6, 0: 3}, 4: {0: 6, 3: 3}}
    >>> path = markov_walk(table, start=0, length=8)
    """
    rng = _coerce_rng(rng)
    if length < 0:
        raise ValueError(f"markov_walk needs length to be 0 or more, got {length!r}.")
    if length == 0:
        return []
    if start is None:
        if not table:
            raise ValueError("markov_walk needs a table with at least one state, got an empty one.")
        start = rng.choice(list(table))
    path = [start]
    for _ in range(length - 1):
        state = path[-1]
        try:
            options = table[state]      # not .get(): a defaultdict may answer
        except KeyError:
            options = None
        if not options:
            raise ValueError(
                f"markov_walk cannot go on from state {state!r}: the table has "
                f"no transitions for it, after {len(path)} of the "
                f"length={length} states. Give it a row, such as "
                f"{{{state!r}: {{next_state: weight}}}}, or ask for a shorter "
                f"walk."
            )
        states = list(options)
        weights = list(options.values())
        path.append(rng.choices(states, weights=weights)[0])
    return path
