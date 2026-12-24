from klotho.topos.graphs import Tree
from klotho.topos.graphs.trees import TreeLayer
from .algorithms import *
from klotho.tonos.utils.interval_normalization import reduce_interval
from typing import Tuple, Union
from decimal import Decimal
from fractions import Fraction
import math
import numbers


def _odd_prime_generator():
    yield 3
    primes = [3]
    n = 5
    while True:
        if all(n % p != 0 for p in primes if p * p <= n):
            primes.append(n)
            yield n
        n += 2


def _check_factor(factor, equave):
    """Refuse a factor that no harmonic can be computed from.

    A factor is a finite number other than 0. With an *equave* it is also
    positive, because the reduced ratio of a negative number does not exist.
    """
    if (not isinstance(factor, (numbers.Real, Decimal))
            or isinstance(factor, bool)):
        raise TypeError(
            f"HarmonicTree cannot use factor {factor!r}: a factor is a number, "
            f"such as 3, Fraction(1, 2) or 2.76."
        )
    # An exact number is finite however large, and may not fit a float.
    if factor == 0 or not (isinstance(factor, numbers.Rational)
                           or math.isfinite(factor)):
        raise ValueError(
            f"HarmonicTree cannot use factor {factor!r}: a factor multiplies "
            f"every harmonic below it, so it must be finite and not 0."
        )
    if equave is not None and factor < 0:
        size = abs(factor)
        undertone = (f"Fraction({size.denominator}, {size.numerator})"
                     if isinstance(size, numbers.Rational) else f"{1 / size!r}")
        raise ValueError(
            f"HarmonicTree cannot use factor {factor!r} with "
            f"equave={equave}: a negative harmonic has no ratio inside the "
            f"equave. For the undertone below the fundamental write "
            f"{undertone}."
        )


class HarmonicLayer(TreeLayer):
    """Layer that owns harmonic ``factor`` data and derives harmonic values.

    Owned key: ``factor`` (writable). Derived keys: ``multiple``, ``harmonic``,
    ``ratio`` (computed by the tree's ``_evaluate``; direct writes rejected).
    """

    owned_keys = frozenset({'factor'})
    derived_keys = frozenset({'multiple', 'harmonic', 'ratio'})

    def normalize_attrs(self, tree, node, attrs, op):
        """Reject ``label`` writes (HarmonicTree nodes use ``factor``)."""
        normalized = dict(attrs) if isinstance(attrs, dict) else {}
        if 'label' in normalized:
            raise ValueError("HarmonicTree does not accept 'label'; use 'factor'")
        return normalized

    def validate_attrs(self, tree, node, attrs, op):
        """Reject any key other than ``factor`` (derived keys are read-only),
        a node left without a factor, and a factor that is not usable."""
        mutable_keys = {'factor'}
        illegal = [k for k in attrs if k not in mutable_keys]
        if illegal:
            raise ValueError(f"Illegal HarmonicTree node attribute update: {illegal}")
        if 'multiple' in attrs or 'harmonic' in attrs or 'ratio' in attrs:
            raise ValueError("multiple, harmonic, and ratio are derived and cannot be set directly")
        if 'factor' in attrs:
            _check_factor(attrs['factor'], tree.equave)
        elif op in ('add_child', 'replace_node'):
            raise ValueError(f"HarmonicTree {op} needs a factor, e.g. factor=3")

    def data_scope(self, tree, node, changed_keys, op):
        """Return the recompute scope for a factor change: the changed node itself."""
        if 'factor' in changed_keys:
            return node
        return None

    def on_structure_changed(self, tree, scope, op):
        """Re-run ``_evaluate`` from the changed scope down."""
        tree._evaluate(scope)


class HarmonicTree(Tree):
    """
    A tree structure that models multiplicative harmonic relationships.

    Each leaf node's *harmonic* value is the product of node factors along
    the path from the root. When an equave is specified, leaf ratios are
    reduced into the equave window controlled by *span*.

    This is useful for building spectra, combination tones, and other
    structures derived from a chain of harmonic multiplications.

    Parameters
    ----------
    root : int, float, or Fraction, optional
        The factor of the root node (typically the fundamental partial
        number). Default is 1.
    children : tuple of int, float, or Fraction, optional
        Child factors that define the branching structure. Default is ``(1,)``.
        Whole numbers are harmonics; a ``Fraction`` such as ``1/2`` is an
        undertone and a float an inharmonic partial.
    equave : Fraction, int, float, str, or None, optional
        Interval of equivalence for ratio reduction. ``None`` disables
        reduction.
    span : int, optional
        Number of equaves for the reduction window. Default is 1.

    Raises
    ------
    TypeError
        If a factor is not a number.
    ValueError
        If a factor is 0, infinite or NaN, or is negative while *equave* is
        given.

    Notes
    -----
    What a negative factor means is not settled. Without an equave it is
    accepted: ``harmonic`` keeps the sign, ``multiple`` reads it as the
    undertone ``1/n``, and playback refuses it. Write an undertone as a
    ``Fraction``.
    """

    _node_value_attr = 'factor'

    def __init__(self,
                 root:int                                  = 1,
                 children:Tuple[int, ...]                  = (1,),
                 equave:Union[Fraction,int,float,str,None] = None,
                 span:int                                  = 1):
        
        super().__init__(root, children)
        
        self._meta['equave'] = Fraction(equave) if equave is not None else None
        self._meta['span']   = span
        for node in self.nodes:
            _check_factor(self[node]['factor'], self.equave)
        
        self._evaluate()
        self._group_dirty = False

    def _init_layers(self):
        self.attach_layer(HarmonicLayer())

    def _post_structure_clone(self):
        super()._post_structure_clone()
        self._meta['equave'] = None
        self._meta['span'] = 1
        non_root = [n for n in self._rx.node_indices() if n != self._root]
        nodes_by_depth = sorted(non_root, key=lambda n: self.depth_of(n), reverse=True)
        odd_primes = _odd_prime_generator()
        factor_map = {n: next(odd_primes) for n in nodes_by_depth}
        self._rx[self._root] = {'factor': 1}
        for node in non_root:
            self._rx[node] = {'factor': factor_map[node]}
        self._evaluate()

    def _evaluate(self, root_node=None):
        if root_node is None:
            root_node = self.root

        if root_node == self.root:
            parent_harmonic = 1
        else:
            parent = self.parent(root_node)
            if parent is None or 'harmonic' not in self[parent]:
                self._evaluate(self.root)
                return
            parent_harmonic = self[parent]['harmonic']

        def process_subtree(node, inherited_harmonic):
            value = self[node]['factor']
            harmonic = value * inherited_harmonic
            if value > 0:
                self._rx[node]['multiple'] = value
            elif isinstance(value, numbers.Rational):
                self._rx[node]['multiple'] = Fraction(1, abs(value))
            else:
                self._rx[node]['multiple'] = 1 / abs(value)
            self._rx[node]['harmonic'] = harmonic
            if self.equave is not None:
                self._rx[node]['ratio'] = reduce_interval(harmonic, self.equave, self.span)
            else:
                self._rx[node]['ratio'] = harmonic
            for child in self.successors(node):
                process_subtree(child, harmonic)

        process_subtree(root_node, parent_harmonic)

    # ------------------------------------------------------------------
    # The add verbs APPEND: the new child gets an id that sorts last
    # ------------------------------------------------------------------
    def add_child(self, parent, **attr):
        """Append a child under ``parent``. Returns the new child's id.

        Unlike :meth:`Tree.add_child <klotho.topos.graphs.trees.Tree.add_child>`,
        this IS a guaranteed append: the new child is always ``parent``'s
        last child, so ``harmonics`` and ``ratios`` list it after its
        siblings::

            ht = HarmonicTree(1, (3, 5, 7))
            ht.prune(ht.leaf_nodes[1])        # harmonics (3, 7)
            ht.add_child(ht.root, factor=11)
            ht.harmonics                      # (3, 7, 11)

        Child order is ascending node id, and rustworkx gives a freed id to
        the next node allocated. Before this (docket AF1-8, contract F24) the
        11 above was given the 5's freed id, so it landed between the 3 and
        the 7 and ``harmonics`` read ``(3, 11, 7)``: the right chord in the
        wrong order, with nothing raised. Now the new child is given an id
        that sorts after every sibling (see :meth:`_allocate_last_child`).

        No node that was already in the tree moves or changes id, so an id
        you kept -- for a sibling, or from an earlier ``add_child`` -- still
        names the same node after the call.
        """
        child, skipped = self._allocate_last_child(parent)
        try:
            self._attach_child_raw(parent, child, attr)
        except BaseException:
            self._free_last_child(child, skipped)
            raise
        self._post_mutation(scope_node=parent, op='add_child')
        return child

    def add_subtree(self, parent, subtree):
        """Append a copy of ``subtree`` under ``parent``. Returns the id of its root.

        A guaranteed append, for the reason given in :meth:`add_child`: the
        copied root is given an id that sorts after every child of ``parent``
        (see :meth:`_allocate_donor_ids`), and no node that was already in the
        tree moves or changes id.
        """
        if isinstance(subtree, Tree):
            self._check_donor(subtree, subtree.nodes)
        return super().add_subtree(parent, subtree)

    def graft_subtree(self, target_node, subtree, mode='replace'):
        """Graft a tree at a leaf, as
        :meth:`Tree.graft_subtree <klotho.topos.graphs.trees.Tree.graft_subtree>`.

        A donor whose factors this tree cannot use is refused before
        anything is copied.
        """
        if isinstance(subtree, Tree):
            self._check_donor(subtree, (
                n for n in subtree.nodes
                if mode != 'adopt' or n != subtree.root))
        return super().graft_subtree(target_node, subtree, mode)

    def _check_donor(self, donor, nodes):
        """Refuse a donor with a node this tree could not compute.

        ``add_subtree`` and ``graft_subtree`` copy node data as it is, so the
        layer does not see it, and evaluating it after the copy would fail
        with the donor half in place.
        """
        for node in nodes:
            data = donor.nodes[node]
            if 'factor' not in data:
                raise ValueError(
                    f"cannot attach a {type(donor).__name__} to a "
                    f"HarmonicTree: its node {node} has no factor. Build the "
                    f"part to attach as a HarmonicTree."
                )
            _check_factor(data['factor'], self.equave)

    def _allocate_donor_ids(self, parent, subtree):
        """``add_subtree``'s allocation: the donor root's id sorts last.

        So :meth:`~klotho.topos.graphs.trees.Tree.add_subtree` appends, for
        the reason given in :meth:`add_child`, and no existing node moves.
        The other donor nodes are paired by ``_map_donor_ids``, which keeps
        their sibling order. None of them is a sibling of ``parent``'s
        children, so their ids can come from anywhere.
        """
        # Read the donor's ids BEFORE allocating: the donor can be this tree.
        others = [n for n in subtree.nodes if n != subtree.root]
        root, _ = self._allocate_last_child(parent)
        mapping = self._map_donor_ids(others)
        mapping[subtree.root] = root
        return mapping

    def _allocate_last_child(self, parent):
        """Allocate an empty node whose id sorts after every child of ``parent``.

        rustworkx hands out freed ids first, last freed first, then fresh
        ones, and a fresh id is larger than every live id. So this takes ids
        until one is larger than every sibling, keeps that one, and puts the
        others back in reverse order: the free list is then as it was, minus
        the id taken. On a tree that never lost a node the first id is fresh
        and nothing else is taken.

        Only the freed slots below the largest live id can sort before a
        sibling, so taking one more id than there are such slots always gets
        one that sorts last. They are taken in one rustworkx batch, not a
        Python loop. The work still grows with the number of such slots, and
        an edit that prunes a first child and appends a new one leaves one
        more behind each time: 3000 of those edits take about 1 s (a Python
        loop took 10.9 s; reusing the freed id, which put the child in the
        wrong place, took 0.13 s).

        Returns ``(node, skipped)``: ``skipped`` counts the ids taken before
        ``node``, which :meth:`_free_last_child` needs to undo this exactly.
        """
        last = max(self.successors(parent), default=-1)
        taken = [self._rx.add_node({})]
        if taken[0] < last:
            # taken[0] filled a slot below the largest live id; `vacant` is
            # the rest of them, so vacant + 1 more ids include one past it.
            live = self._rx.node_indices()
            vacant = max(live) + 1 - len(live)
            taken.extend(self._rx.add_nodes_from([None] * (vacant + 1)))
        k = next(i for i, n in enumerate(taken) if n > last)
        node = taken[k]
        self._rx[node] = {}
        self._rx.remove_nodes_from((taken[:k] + taken[k + 1:])[::-1])
        self._invalidate_caches()
        return node, k

    def _free_last_child(self, node, skipped):
        """Free a node from :meth:`_allocate_last_child` that was refused.

        The ``skipped`` ids are back on the free list in front of ``node``'s
        place, and freeing ``node`` alone would put it in front of them. So
        take them off again, free ``node``, and put them back in reverse.
        The free list is then as it was before the call, as a refused
        ``Tree.add_child`` leaves it.
        """
        held = list(self._rx.add_nodes_from([None] * skipped))
        self._rx.remove_node(node)
        self._rx.remove_nodes_from(held[::-1])
        self._invalidate_caches()

    @property
    def harmonics(self):
        """tuple : Raw harmonic values at each leaf node (product along path from root).

        In tree order -- the order :attr:`leaf_nodes` and :attr:`group` show.
        :meth:`add_child` and :meth:`add_subtree` append, so new content comes
        after its siblings, whatever was removed from the tree before.
        """
        return tuple(self[n]['harmonic'] for n in self.leaf_nodes)

    @property
    def ratios(self):
        """tuple : Equave-reduced ratios at each leaf node (or raw harmonics if no equave).

        In the same tree order as :attr:`harmonics`.
        """
        return tuple(self[n]['ratio'] for n in self.leaf_nodes)
    
    @property
    def equave(self):
        """Fraction or None : The interval of equivalence, or None if reduction is disabled."""
        return self._meta['equave']
    
    @property
    def span(self):
        """int : Number of equaves used for the reduction window."""
        return self._meta['span']
    
    # @property
    # def inverse(self):
    #     return HarmonicTree(
    #         root     = self.__root,
    #         children = self.__children,
    #         equave   = self.__equave,
    #         span = self.__span,
    #         inverse  = not self.__inverse
    #     )
    