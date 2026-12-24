from ..core import GraphCore
from ..graphs import Graph
from .layers import TreeLayer
import rustworkx as rx
from collections.abc import Mapping
from functools import cached_property
from .group import Group
import copy
import operator
from fractions import Fraction

_IMMUTABLE_META_TYPES = (str, int, float, bool, type(None), Fraction)


class Tree(GraphCore):
    """A directed acyclic graph tree structure.

    Represents a rooted tree where each node has at most one parent. Built from
    nested tuple structures and backed by a RustworkX directed graph inherited
    from :class:`GraphCore`.

    ``Tree`` is read-only at the topology level except through its sanctioned
    structural mutators (``add_child``, ``subdivide`` on subclasses, ``prune``,
    ``graft_subtree``, ``move_subtree``, ...). It does not inherit the free-form
    ``add_node``/``add_edge`` of :class:`Graph`.

    Domain behavior (rhythm, harmony, parameters) is provided by attached
    :class:`TreeLayer` objects rather than by overriding a mutation pipeline.

    Subclasses can override ``_node_value_attr`` to use a different attribute
    name for the node value (e.g. RhythmTree uses ``'proportion'``).

    Parameters
    ----------
    root : hashable
        The value for the root node of the tree.
    children : tuple
        Nested tuple structure defining the tree's children.
    """
    _node_value_attr = 'label'

    def __init__(self, root, children: tuple):
        super().__init__(directed=True)
        self._layers = []
        self._id_state_observer = None
        self._group_dirty = False
        self._root = self._build_tree(root, children)
        self._list = Group((root, children))
        self._init_layers()
        self._group_dirty = False

    # ------------------------------------------------------------------
    # Layer management
    # ------------------------------------------------------------------
    def _init_layers(self):
        """Subclass hook: create and attach domain layers. Base trees have none."""
        pass

    def attach_layer(self, layer: TreeLayer):
        """Attach a :class:`TreeLayer` to this tree."""
        self._layers.append(layer)
        layer.on_attach(self)
        return layer

    @property
    def layers(self):
        """tuple of TreeLayer : The domain layers attached to this tree."""
        return tuple(getattr(self, '_layers', ()))

    def set_id_state_observer(self, callback):
        """Register the owner of id-keyed state that lives OUTSIDE this tree.

        Attached layers already hear about relocations through
        :meth:`~klotho.topos.graphs.trees.layers.TreeLayer.on_nodes_remapped`,
        but an owner can hold id-keyed state of its own -- a
        ``CompositionalUnit`` keeps slur specs, the Bind memo and control
        envelope targets on itself -- and the tree's own verbs are reachable
        without going through it (``uc._rt.insert(...)``). ``callback(mapping)``
        receives exactly what the layers receive.

        A clone gets NO observer: it belongs to a different owner, which
        rebinds itself.
        """
        self._id_state_observer = callback

    def _notify_nodes_relocated(self, mapping):
        """Announce that content moved between node ids.

        ``mapping`` is TOTAL over the ids that survived: old id -> the id now
        holding that content. An id absent from it was DESTROYED and every
        id-keyed map must drop it -- rustworkx reuses freed indices, so an
        entry left behind does not merely leak, it re-attaches to whatever
        lands in the slot.
        """
        for layer in self._layers:
            layer.on_nodes_remapped(self, mapping)
        observer = getattr(self, '_id_state_observer', None)
        if observer is not None:
            observer(mapping)

    @property
    def root(self):
        """int : The root node id."""
        return self._root

    @property
    def group(self):
        """Group : The tree's ``(D, S)`` tuple representation, rebuilt lazily after mutation."""
        if getattr(self, '_group_dirty', False):
            self._rebuild_group()
            self._group_dirty = False
        return self._list

    @classmethod
    def from_tree_structure(cls, source_tree):
        """Create a new instance with the same topology as source_tree but no node data."""
        inst = cls.__new__(cls)
        # `_copy_rx`, not a bare `_rx.copy()`: rustworkx duplicates the node
        # and edge TABLES but keeps every payload BY REFERENCE, and blanking
        # the node payloads below leaves the EDGE payloads still shared with
        # the source. This was the only clone route that did not go through
        # the shared helper.
        inst._rx = cls._copy_rx(source_tree._rx)
        for idx in inst._rx.node_indices():
            inst._rx[idx] = {}
        inst._root = source_tree._root
        # ``group``, which rebuilds after an edit, not the list as last built.
        inst._list = copy.deepcopy(source_tree.group)
        inst._meta = {}
        inst._structure_version = 0
        inst._layers = []
        inst._id_state_observer = None
        inst._group_dirty = False
        inst._init_layers()
        inst._post_structure_clone()
        inst._group_dirty = False
        return inst

    def _post_structure_clone(self):
        """Subclass hook: initialize domain-specific state after topology-only cloning."""
        for layer in self._layers:
            layer.on_clone(self)

    # ------------------------------------------------------------------
    # Node-data write pipeline (routes through attached layers)
    # ------------------------------------------------------------------
    def set_node_data(self, node, **attr):
        """Update data for an existing node (routed through layers)."""
        self._apply_layer_node_write(node, attr, replace=False, op='set_node_data')

    def update_node_data(self, node, attrs: dict):
        """Update data for an existing node from a dictionary (routed through layers)."""
        self._apply_layer_node_write(node, attrs, replace=False, op='update_node_data')

    def replace_node_data(self, node, attrs: dict):
        """Replace all data for an existing node (routed through layers)."""
        self._apply_layer_node_write(node, attrs, replace=True, op='replace_node_data')

    def set_node_attributes(self, node, attributes):
        """Set attributes for a node (routed through layers)."""
        self._apply_layer_node_write(node, attributes, replace=False, op='set_node_attributes')

    def _validate_node_data_payload(self, node, attrs, op):
        """Refuse a payload this write path cannot honour, before anything is written.

        Two shapes used to be accepted and then answered with a corrupt tree:

        * a **non-mapping** -- a list of pairs is valid ``dict()`` input and
          was coerced to ``{}`` in silence;
        * an **empty mapping** -- which is not the no-op it looks like.

        The empty case is the load-bearing one and it is worth naming exactly,
        because a guard is all that stands in front of it. An empty payload
        makes ``changed_keys`` empty, so ``RhythmLayer.data_scope`` returns
        ``None`` meaning *defer*; but ``_resolve_write_scope`` below seeds
        ``scope = node`` and only overrides on a **non-**``None`` return, so
        "defer" silently resolves to "recompute from the written node" and
        ``RhythmTree._evaluate`` then treats a LEAF as a subtree root.
        Measured on ``RhythmTree(meas='4/4', subdivisions=(3, 1, 1, 1))``:
        ``update_node_data(leaf0, {})`` moved that leaf from ``1/2`` to
        ``3/2`` and the bar stopped summing to 1, with no exception.

        **The root cause is still open.** This guard sandboxes it at the four
        public writers; it does NOT resolve the ``data_scope``-returns-``None``
        confusion, which remains reachable from any future caller that reaches
        ``_resolve_write_scope`` with no changed keys. Fixing that is a
        ``TreeLayer`` contract change and is deliberately not attempted here.
        """
        if not isinstance(attrs, Mapping):
            raise TypeError(
                f"{op} expects a mapping of node attributes; got "
                f"{type(attrs).__name__}. A list of pairs is valid dict() "
                f"input but this write path discards it in silence, so it is "
                f"refused here rather than accepted and ignored. Pass "
                f"dict(attrs) instead."
            )
        if not attrs:
            raise ValueError(
                f"{op} received an empty attribute dict. An empty write is "
                f"not a no-op on this path: it recomputes node {node} as if "
                f"it were a subtree root and silently rewrites its "
                f"metric_duration; replace_node_data with an empty dict also "
                f"erases the node's payload and leaves the tree unreadable. "
                f"To reset a node's STRUCTURAL attributes use "
                f"replace_node(node), which drops them to the layer's own "
                f"defaults -- on a RhythmTree, proportion 1; it does NOT read "
                f"the parent, and on a CompositionalTree it leaves the "
                f"parameter data in place (use clear_fields or remove_fields "
                f"for that half). To write nothing, do not call this."
            )

    def _apply_layer_node_write(self, node, attrs, replace, op):
        if node not in self:
            raise KeyError(f"Node {node} not found in graph")
        self._validate_node_data_payload(node, attrs, op)
        normalized = dict(attrs)
        for layer in self._layers:
            normalized = layer.normalize_attrs(self, node, normalized, op)
        for layer in self._layers:
            layer.validate_attrs(self, node, normalized, op)
        changed_keys = tuple(sorted(normalized.keys()))
        scope = self._resolve_write_scope(node, changed_keys, op)
        self._write_node_data(node, normalized, replace=replace)
        self._post_mutation(scope_node=scope, op=op)

    def _resolve_write_scope(self, node, changed_keys, op):
        scope = node
        for layer in self._layers:
            s = layer.data_scope(self, node, changed_keys, op)
            if s is not None:
                scope = s
        return scope if (scope is None or scope in self) else None

    def _post_mutation(self, scope_node=None, op=None):
        if scope_node is not None and scope_node not in self:
            scope_node = None
        self._invalidate_caches()
        for layer in self._layers:
            layer.on_structure_changed(self, scope_node, op)

    def _invalidate_caches(self):
        """Invalidate all tree caches"""
        super()._invalidate_caches()
        for attr in ['depth', 'k', 'leaf_nodes', 'leaf_index_map']:
            if attr in self.__dict__:
                del self.__dict__[attr]
        self._group_dirty = True
        for layer in getattr(self, '_layers', ()):
            layer.invalidate(self)

    @cached_property
    def depth(self):
        """Maximum depth of the tree."""
        if not hasattr(self, '_root') or self._root is None:
            return 0
        root_idx = self._get_node_index(self._root)
        if root_idx is None:
            return 0

        def edge_cost_fn(edge_data):
            return 1.0

        distances = rx.digraph_dijkstra_shortest_path_lengths(
            self._rx, root_idx, edge_cost_fn
        )

        return int(max(distances.values())) if distances else 0

    @cached_property
    def k(self):
        """Maximum branching factor of the tree"""
        return max((self.out_degree(n) for n in self.nodes), default=0)

    @cached_property
    def leaf_nodes(self):
        """Return leaf nodes (nodes with no successors) in tree traversal order."""
        leaf_nodes_list = []

        def collect_leaves(node):
            if self.out_degree(node) == 0:
                leaf_nodes_list.append(node)
            else:
                for child in self.successors(node):
                    collect_leaves(child)

        collect_leaves(self.root)
        return tuple(leaf_nodes_list)

    @cached_property
    def leaf_index_map(self):
        """dict : Leaf node id -> ordinal position among the tree's leaves.

        O(1) leaf-membership tests and ordinal lookups for every consumer
        (kit round-robin ordinals, node handles, selectors) instead of
        repeated ``list(leaf_nodes).index(...)`` scans.
        """
        return {leaf: i for i, leaf in enumerate(self.leaf_nodes)}

    def subtree_leaves(self, node):
        """Return leaf nodes of the subtree rooted at the given node, in left-right order."""
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")

        leaves = []

        def collect_leaves(n):
            if self.out_degree(n) == 0:
                leaves.append(n)
            else:
                for child in self.successors(n):
                    collect_leaves(child)

        collect_leaves(node)
        return tuple(leaves)

    def depth_of(self, node):
        """Return the depth of a node in the tree (0 for root)."""
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")

        root_idx = self._get_node_index(self._root)
        node_idx = self._get_node_index(node)

        if root_idx == node_idx:
            return 0

        depth = 0
        current = node_idx

        while current != root_idx:
            parents = list(self._rx.predecessor_indices(current))
            if not parents:
                raise ValueError(f"Node {node} is not reachable from root")
            current = parents[0]
            depth += 1

        return depth

    def parent(self, node):
        """Returns the parent of a node, or None if the node is the root.

        Raises
        ------
        ValueError
            If ``node`` is not in the tree. ``None`` means "the root" only;
            an absent node is refused, as :meth:`ancestors` refuses it, rather
            than reported as a root (TREE-10).
        """
        cache = self._traversal_cache()
        key = ('t_parent', node)
        try:
            return cache[key]
        except KeyError:
            pass
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")
        parents = list(self.predecessors(node))
        result = parents[0] if parents else None
        cache[key] = result
        return result

    def ancestors(self, node):
        """Return all ancestors of a node from root to parent (excluding the node)."""
        cache = self._traversal_cache()
        key = ('t_anc', node)
        try:
            return cache[key]
        except KeyError:
            pass
        cache[key] = result = self._ancestors_uncached(node)
        return result

    def _ancestors_uncached(self, node):
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")

        if node == self._root:
            return tuple()

        root_idx = self._get_node_index(self._root)
        node_idx = self._get_node_index(node)

        ancestor_indices = []
        current = node_idx

        while current != root_idx:
            parents = list(self._rx.predecessor_indices(current))
            if not parents:
                raise ValueError(f"Node {node} is not reachable from root")
            current = parents[0]
            ancestor_indices.append(current)

        ancestor_indices.reverse()
        return tuple(self._get_node_object(ai) for ai in ancestor_indices)

    def descendants(self, node):
        """Return all descendants of a node in depth-first order."""
        cache = self._traversal_cache()
        key = ('t_desc', node)
        try:
            return cache[key]
        except KeyError:
            pass
        cache[key] = result = self._descendants_uncached(node)
        return result

    def _descendants_uncached(self, node):
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")

        node_idx = self._get_node_index(node)

        dfs_edges = rx.dfs_edges(self._rx, node_idx)

        descendant_indices = []
        visited = {node_idx}

        for src, tgt in dfs_edges:
            if src == node_idx or src in visited:
                if tgt not in visited:
                    descendant_indices.append(tgt)
                    visited.add(tgt)

        return tuple(self._get_node_object(di) for di in descendant_indices)

    def branch(self, node):
        """Return all nodes on the branch from the root to the given node (inclusive).

        (Version-keyed per-instance cache: the old @lru_cache here was
        never cache_clear()'d by _invalidate_caches, so it could serve
        stale branches after structural mutations.)
        """
        cache = self._traversal_cache()
        key = ('t_branch', node)
        try:
            return cache[key]
        except KeyError:
            pass
        cache[key] = result = self._branch_uncached(node)
        return result

    def _branch_uncached(self, node):
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")

        if node == self._root:
            return (self._root,)

        root_idx = self._get_node_index(self._root)
        node_idx = self._get_node_index(node)

        branch_indices = []
        current = node_idx

        while current != root_idx:
            branch_indices.append(current)
            parents = list(self._rx.predecessor_indices(current))
            if not parents:
                return tuple()
            current = parents[0]

        branch_indices.append(root_idx)
        branch_indices.reverse()
        return tuple(self._get_node_object(idx) for idx in branch_indices)

    def path_signature(self, root_node, target_node):
        """Return child-index path from ``root_node`` to ``target_node``."""
        if root_node not in self:
            raise ValueError(f"Root node {root_node} not found in tree")
        if target_node not in self:
            raise ValueError(f"Target node {target_node} not found in tree")

        branch = list(self.branch(target_node))
        if root_node not in branch:
            raise ValueError(
                f"Node {target_node} is not in subtree rooted at {root_node}"
            )

        root_idx = branch.index(root_node)
        signature = []
        for i in range(root_idx + 1, len(branch)):
            parent = branch[i - 1]
            current = branch[i]
            children = list(self.successors(parent))
            signature.append(children.index(current))
        return tuple(signature)

    def node_from_signature(self, root_node, signature):
        """Resolve a node by child-index signature from ``root_node``."""
        if root_node not in self:
            raise ValueError(f"Root node {root_node} not found in tree")

        current = root_node
        for idx in signature:
            children = list(self.successors(current))
            if idx < 0 or idx >= len(children):
                raise ValueError(
                    f"Invalid child index {idx} for node {current} with {len(children)} children"
                )
            current = children[idx]
        return current

    def map_parallel_nodes(self, other_tree, self_root=None, other_root=None):
        """Map nodes between topologically parallel subtrees."""
        if not isinstance(other_tree, Tree):
            raise TypeError("other_tree must be a Tree instance")

        self_root = self.root if self_root is None else self_root
        other_root = other_tree.root if other_root is None else other_root

        if self_root not in self:
            raise ValueError(f"Node {self_root} not found in source tree")
        if other_root not in other_tree:
            raise ValueError(f"Node {other_root} not found in target tree")

        mapping = {}
        stack = [(self_root, other_root)]
        while stack:
            src_node, dst_node = stack.pop()
            mapping[src_node] = dst_node

            src_children = list(self.successors(src_node))
            dst_children = list(other_tree.successors(dst_node))
            if len(src_children) != len(dst_children):
                raise ValueError(
                    "Topology mismatch while mapping parallel subtrees"
                )
            for src_child, dst_child in zip(reversed(src_children), reversed(dst_children)):
                stack.append((src_child, dst_child))
        return mapping

    def siblings(self, node):
        """Returns the siblings of a node (nodes with the same parent).

        The root has no siblings. Raises ``ValueError`` if ``node`` is not in
        the tree (see :meth:`parent`).
        """
        parent = self.parent(node)
        # TREE-7: the root's id is 0, so a truthiness test here took every
        # child of the root for the root itself and gave it no siblings.
        if parent is None:
            return tuple()
        return tuple(n for n in self.successors(parent) if n != node)

    def lowest_common_ancestor(self, node_a, node_b):
        """
        Find the deepest node that is an ancestor of both given nodes.

        Parameters
        ----------
        node_a : int
            First node id.
        node_b : int
            Second node id.

        Returns
        -------
        int
            The id of the lowest common ancestor (the root in the
            worst case).

        Raises
        ------
        ValueError
            If either node is not in the tree.
        """
        if node_a not in self or node_b not in self:
            raise ValueError("Both nodes must exist in the tree")
        branch_a = self.branch(node_a)
        branch_b = self.branch(node_b)
        lca = self.root
        for a, b in zip(branch_a, branch_b):
            if a != b:
                break
            lca = a
        return lca

    def subgraph(self, node, renumber=True):
        """The subtree under *node*, of this tree's own class.

        Everything reachable from a node of a tree is its subtree, so this is
        :meth:`subtree`. It used to rebuild a bare ``Tree`` from the labels:
        the subgraph of a rhythm tree had no durations (AUD-66).
        """
        return self.subtree(node, renumber=renumber)

    def subtree(self, node, renumber=True):
        """Extract a tree subtree rooted at the given node.

        The copy reads exactly what it was pointed at, sibling order
        included.

        Notes
        -----
        AF-1b / audit H1, second door. Child order is ascending node id
        (:meth:`~klotho.topos.graphs.core.GraphCore.successors` sorts), so a
        copy is faithful only if old-to-new is MONOTONE. The destination
        graph is empty, so it hands ids out ``0, 1, 2, ...`` in whatever
        order the copy loop visits the source -- and the loop used to visit
        in :meth:`descendants` order, which is ``rx.dfs_edges``, i.e.
        rustworkx ADJACENCY order, i.e. EDGE-INSERTION order.

        Insertion order and ascending id are the same list only while no id
        has ever been reused. **The rustworkx free list is LIFO**, so as soon
        as a removal hands a low id back to a late insert the two diverge and
        the extracted subtree came back permuted: ``(B X D E)`` was copied as
        ``(B D E X)``, and on a :class:`~klotho.thetos.parameters.parameter_tree.ParameterTree`
        the per-node values and instrument bindings moved rank with it -- no
        exception, just other plausible numbers on the wrong notes.

        Sorting the descendants makes the pairing a monotone bijection, so
        every sibling group keeps its order at every depth -- the same
        reasoning as :meth:`_map_donor_ids`. ``node`` itself is placed first
        and separately, as :meth:`_graft_replace_leaf` places the donor root:
        it is a sibling of nothing, and keeping it at index 0 leaves a tree
        whose ids were never reused byte-identical to before (such a tree is
        built depth-first, so its insertion order already WAS ascending).

        The give-away for the old behaviour was self-contradiction: the
        ``Group`` rebuilt below walks ``sorted(children)`` over the SOURCE
        ids and was always right, so one extracted object answered ``(B X D
        E)`` from ``group`` and ``(B D E X)`` from the graph.
        """
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")

        descendants = [node] + sorted(self.descendants(node))

        new_tree = self.__class__.__new__(self.__class__)
        new_tree._rx = rx.PyDiGraph()
        new_tree._meta = self._meta.copy()
        new_tree._structure_version = 0
        new_tree._layers = []
        new_tree._id_state_observer = None
        new_tree._group_dirty = False

        node_mapping = {}
        for old_node in descendants:
            new_node_id = new_tree._rx.add_node(self[old_node].copy())
            node_mapping[old_node] = new_node_id

        for old_node in descendants:
            for successor in self.successors(old_node):
                if successor in descendants:
                    new_tree._rx.add_edge(
                        node_mapping[old_node],
                        node_mapping[successor],
                        None
                    )

        new_tree._root = node_mapping[node]

        attr = getattr(self, '_node_value_attr', 'label')

        def build_group_structure(root_node):
            children = [child for child in descendants if self.parent(child) == root_node]
            if not children:
                return self[root_node].get(attr, root_node)

            child_structures = []
            for child in sorted(children):
                child_structure = build_group_structure(child)
                child_structures.append(child_structure)

            root_val = self[root_node].get(attr, root_node)
            return (root_val, tuple(child_structures))

        structure = build_group_structure(node)
        if isinstance(structure, tuple) and len(structure) > 1:
            new_tree._list = Group(structure)
        else:
            new_tree._list = Group((structure, tuple()))

        new_tree._init_layers()
        for layer in new_tree._layers:
            layer.on_nodes_remapped(new_tree, node_mapping)

        if hasattr(self, '_after_subtree_built'):
            self._after_subtree_built(new_tree, node_mapping, renumber)
        if renumber:
            new_tree.renumber_nodes()

        return new_tree

    def at_depth(self, n, operator='=='):
        """Return nodes at a specific depth."""
        if operator not in ['==', '>=', '<=', '<', '>']:
            raise ValueError(f"Unsupported operator: {operator}")

        all_levels = []
        current_level = [self.root]
        current_depth = 0

        while current_level and current_depth <= self.depth:
            all_levels.append(current_level[:])

            if current_depth >= self.depth:
                break

            next_level = []
            for node in current_level:
                for child in self.successors(node):
                    next_level.append(child)

            current_level = next_level
            current_depth += 1

        matching_nodes = []

        if operator == '==':
            if n < len(all_levels):
                matching_nodes = all_levels[n]
        elif operator == '>=':
            for depth, level in enumerate(all_levels):
                if depth >= n:
                    matching_nodes.extend(level)
        elif operator == '<=':
            for depth, level in enumerate(all_levels):
                if depth <= n:
                    matching_nodes.extend(level)
        elif operator == '<':
            for depth, level in enumerate(all_levels):
                if depth < n:
                    matching_nodes.extend(level)
        elif operator == '>':
            for depth, level in enumerate(all_levels):
                if depth > n:
                    matching_nodes.extend(level)

        return matching_nodes

    # ------------------------------------------------------------------
    # Structural mutators
    # ------------------------------------------------------------------
    def _add_child_raw(self, parent, **attr):
        """Insert a child (layer-normalized/validated) WITHOUT the
        post-mutation sweep. For internal batch inserts — the caller MUST
        run _post_mutation over a scope covering every inserted node.

        The layers' ``normalize_attrs``/``validate_attrs`` are handed the NEW
        CHILD, as on every other write path, so a rule can read where the
        child lands (its parent, depth, siblings). The child is therefore
        allocated and attached FIRST, as an empty leaf, and its payload is
        written only once every layer accepts it; derived values (such as
        ``metric_duration``) are not computed yet while the layers run.

        A refusal removes the child again, so a refused call leaves the tree
        as it found it -- including the rustworkx free list, which an add
        then a remove restores. That matters because sibling order is
        ascending node id.
        """
        child_id = self._add_node_raw()
        try:
            self._attach_child_raw(parent, child_id, attr)
        except BaseException:
            self._remove_node_raw(child_id)
            raise
        return child_id

    def _attach_child_raw(self, parent, child_id, attr):
        """Attach the allocated, empty node ``child_id`` under ``parent``.

        The body of :meth:`_add_child_raw` without the allocation, for a
        subclass that chooses the id itself (``HarmonicTree`` picks one that
        sorts after every sibling). ``attr`` goes through the layers exactly
        as in :meth:`_add_child_raw`. On a refusal this raises and leaves
        ``child_id`` allocated: the caller frees it, because only the caller
        knows how to put the free list back.
        """
        self._add_edge_raw(parent, child_id)
        normalized = dict(attr)
        for layer in self._layers:
            normalized = layer.normalize_attrs(self, child_id, normalized, 'add_child')
        for layer in self._layers:
            layer.validate_attrs(self, child_id, normalized, 'add_child')
        self._write_node_data(child_id, normalized, replace=True)

    def add_child(self, parent, **attr):
        """Add a child node to a parent. Returns the new child node id.

        Node data is passed as keyword attributes only -- the owning layer
        names them (``proportion`` on a RhythmTree, ``factor`` on a
        HarmonicTree, arbitrary fields on a ParameterTree). A positional
        second argument raises TypeError rather than being discarded.

        Notes
        -----
        **This is not a guaranteed append.** Child order is ascending node
        index (see :meth:`insert_child`), and rustworkx reuses the indices
        freed by a deletion -- so on a tree that has had a node removed, the
        new child lands in whatever slot the free list hands back, which may
        be in the middle::

            rt = RhythmTree(meas='4/4', subdivisions=(1, (2, (1, 1)), 3))
            rt.remove_subtree(4)              # (4 (1 (2 (1)) 3))
            rt.add_child(rt.root, proportion=9)
            rt.group                          # (4 (1 (2 (1)) 9 3))  -- not last

        This is long-standing behaviour, not a consequence of positional
        insertion. Use :meth:`insert_child` when the position matters.
        """
        child_id = self._add_child_raw(parent, **attr)
        self._post_mutation(scope_node=parent, op='add_child')
        return child_id

    @staticmethod
    def _require_int_index(index):
        """Return ``index`` as an ``int``, or refuse the call by name.

        Positional insertion has to refuse a non-int BEFORE it writes.
        ``index < 0`` and ``0 <= index <= n`` are both legal comparisons for a
        float, a ``Fraction`` and a ``Decimal``, so those three passed every
        guard, the node was added, and the failure landed later on
        ``contents[:index]`` -- after the mutation, with ``_post_mutation``
        skipped. That left the layer pipeline un-run, so ``durations`` raised
        ``KeyError: 'metric_duration'`` from then on while ``group.S`` still
        reported a plausible shape. A refused call announced nothing and
        returned an unreadable tree.

        ``bool`` stays acceptable: it IS an ``int``, and ``True`` meant rank 1
        before this guard existed.
        """
        try:
            return operator.index(index)
        except TypeError:
            raise TypeError(
                f"insert_child index must be an integer rank, not "
                f"{type(index).__name__} ({index!r}) -- it is a position "
                f"among the siblings, taken exactly as list.insert takes one."
            ) from None

    def insert_child(self, parent, index, **attr):
        """Insert a child at a given rank among ``parent``'s children.

        Returns the id of the node that now holds the inserted content.

        Child order is ascending node index and nothing else --
        :meth:`~klotho.topos.graphs.core.GraphCore.successors` returns
        ``tuple(sorted(...))``, so the sort IS the ordering model. Rank is
        therefore index rank, and "insert at rank k" means exactly: shift the
        CONTENT of ranks k..n-1 one slot right, then write the new content
        into the vacated slot k. Content is the pair (node data, child list),
        so a shifted sibling carries its whole subtree with it. Nothing about
        ``successors``, the ``Group`` rebuild or the layer pipeline changes.

        Parameters
        ----------
        parent : int
            The node to insert under. It need not already have children.
        index : int
            The rank to insert BEFORE, 0-based. ``index == len(children)``
            puts the new child last. Negative indices count from the end
            exactly as ``list.insert`` does (``-1`` inserts before the last
            child), but out-of-range raises ``IndexError`` instead of
            clamping.
        **attr
            Node data for the new child, named by the owning layer -- the same
            keywords :meth:`add_child` takes.

        Raises
        ------
        ValueError
            If ``parent`` is not in the tree.
        TypeError
            If ``index`` is not an integer. A float, ``Fraction`` or
            ``Decimal`` rank is refused, not rounded.
        IndexError
            If ``index`` is out of range.

        Every one of those refusals happens BEFORE the first write, so a
        refused call leaves the tree exactly as it found it.

        Notes
        -----
        **Node identity follows POSITION, not content.** Slot k keeps its id
        and receives the new content, so an external handle to a shifted
        sibling now denotes a different node than it did before the call.
        This is inherent to rank == index rank, and is exactly why no
        renumbering machinery is needed (``renumber_nodes`` is a stub).
        The tree's OWN id-keyed state is not an external handle: instrument
        bindings, slurs and the Bind memo are moved with the content they
        describe (see :meth:`_notify_nodes_relocated`).

        **A composed operand needs no second primitive.** ``insert_child``
        inserts a leaf; subdividing the returned id afterwards builds the
        nested operand::

            new_id = rt.insert_child(parent, 1, proportion=3)
            rt.subdivide(new_id, (1, 2))

        There is deliberately no ``insert_subtree``.

        See Also
        --------
        add_child : Append-ish; see its note on freed-index reuse.
        """
        if parent not in self:
            raise ValueError(f"Node {parent} not found in tree")
        index = self._require_int_index(index)

        slots = list(self.successors(parent))
        n = len(slots)
        if index < 0:
            index += n
        if not (0 <= index <= n):
            raise IndexError(
                f"insert index {index} out of range for {n} children of "
                f"node {parent}"
            )

        # No append fast path: `add_child` cannot promise a last position
        # (freed indices are reused), so even index == n goes through the
        # content shift, which places the new content by slot rank.
        # Capture the content BEFORE any edge surgery. `contents` is in slot
        # order; the new node's own slot is not yet known because
        # _add_node_raw may return a REUSED index that lands anywhere in the
        # sorted order -- so the destination is computed from the merged
        # sorted list rather than assumed to be the maximum.
        # Read payloads through `self.nodes[...]`, never `self[...]`:
        # `ParameterTree.__getitem__` returns a ParameterNode PROXY that takes
        # string keys only, and `dict()` on a proxy with no `keys()` falls back
        # to the sequence protocol and asks it for key 0. That made
        # `insert_child` the one Tree mutator that could not run on a
        # ParameterTree at all. `self.nodes[...]` is the raw payload view --
        # the same read `add_subtree` below already uses.
        contents = [(dict(self.nodes[s]), list(self.successors(s)))
                    for s in slots]
        new_id = self._add_child_raw(parent, **attr)
        merged = sorted(slots + [new_id])
        desired = (contents[:index] + [(dict(self.nodes[new_id]), [])]
                   + contents[index:])

        for s in merged:
            for c in list(self.successors(s)):
                self._remove_edge_raw(s, c)
        for s, (payload, kids) in zip(merged, desired):
            self._write_node_data(s, payload, replace=True)
            for c in kids:
                self._add_edge_raw(s, c)

        # Content is the pair (node data, child list) -- but state keyed BY id
        # and held outside the graph (instrument bindings, slurs, the Bind
        # memo) is content too, and does not ride along on its own. Without
        # this the shifted sibling kept its data and lost its instrument.
        shifted = {old: merged[i if i < index else i + 1]
                   for i, old in enumerate(slots)}
        if any(old != new for old, new in shifted.items()):
            relocation = {n: n for n in self.nodes if n not in shifted}
            relocation.update(shifted)
            self._notify_nodes_relocated(relocation)

        self._post_mutation(scope_node=parent, op='insert_child')
        return merged[index]

    def _reject_donor_this_verb_cannot_carry(self, subtree):
        """Refuse an ``add_subtree`` donor whose state is not in its node payloads.

        S2: ``add_subtree`` copies node payloads verbatim and looks at nothing
        else, so a donor carrying a parameter registry or an instrument
        binding lost both. The values stayed in the raw node data, invisible,
        until an unrelated later write on the host registered the same key --
        and then resurfaced, so the donor's ``cutoff=1200.0`` reappeared in
        ``events`` long after the graft that dropped it.
        ``graft_subtree`` (the ``ParameterApiMixin`` override) merges the
        registries and remaps the bindings; this verb does not.

        Read through the donor's PUBLIC parameter surface via ``getattr``, so
        that a plain ``Tree``/``RhythmTree`` donor -- which has no such
        surface, and no state to lose -- is unaffected and no name from an
        upper package is hard-coded into the topology layer.

        Scoped to what would actually be LOST, which is narrower than "the
        donor has parameters". Per-node override VALUES ride along in the node
        payloads this verb does copy, so a key the host already has registered
        survives the trip intact; only a key the host does not know is buried.
        Every ``CompositionalUnit`` registers ``group`` by default, so
        refusing on "the donor has an mfield" would refuse every such donor
        for a key nothing loses. Instrument bindings are never carried and are
        refused unconditionally.
        """
        def _registry(tree, name):
            return set(getattr(tree, name, None) or ())

        lost = []
        for name, label in (('pfields', 'parameter fields'),
                            ('mfields', 'meta fields')):
            orphaned = _registry(subtree, name) - _registry(self, name)
            if orphaned:
                lost.append(f"{label} {sorted(orphaned)}")
        instruments = getattr(subtree, 'node_instruments', None)
        if instruments:
            lost.append(f"instrument bindings on {len(instruments)} node(s)")
        if not lost:
            return
        raise ValueError(
            f"add_subtree cannot attach a donor that carries "
            f"{'; '.join(lost)} -- it copies node payloads verbatim and would "
            f"drop the donor's registries and instruments, burying its "
            f"overrides until an unrelated later write resurrects them. Use "
            f"graft_subtree(target_leaf, donor, mode='replace'), which "
            f"carries them."
        )

    def _map_donor_ids(self, donor_nodes):
        """Allocate one host id per donor node, paired so sibling order holds.

        AF-1 / audit H1. Sibling order is ascending node id
        (:meth:`~klotho.topos.graphs.core.GraphCore.successors` sorts), and
        **the rustworkx free list is LIFO** -- nodes removed in ascending id
        order are reallocated DESCENDING. Copying a donor by walking its
        nodes and keeping whatever id each raw insert returned therefore
        permuted the donor's children on any host that had had a node
        removed: a grafted ``(5, 3, 1)`` arrived as ``(3, 5, 1)``, with no
        exception and plausible-looking durations.

        Pairing SORTED donor ids with SORTED host ids is a monotone
        bijection, so for any two donor nodes ``u < v`` the host ids satisfy
        ``map[u] < map[v]`` -- every sibling group keeps its order, at every
        depth. On a host with no freed ids the allocations are already
        ascending and this returns exactly the mapping the old loop built.

        The nodes come back EMPTY; the caller writes the payloads, because
        ``graft`` treats the donor root differently from the rest.
        """
        donor_nodes = sorted(donor_nodes)
        new_ids = sorted(self._add_node_raw() for _ in donor_nodes)
        return dict(zip(donor_nodes, new_ids))

    def _allocate_donor_ids(self, parent, subtree):
        """Allocate the host ids for an :meth:`add_subtree` donor.

        Here: :meth:`_map_donor_ids` over every donor node, so the donor root
        ranks among ``parent``'s children wherever its id falls -- the same
        not-an-append as :meth:`add_child`. ``HarmonicTree`` overrides this
        to give the donor root an id that sorts last.
        """
        return self._map_donor_ids(subtree.nodes)

    def add_subtree(self, parent, subtree):
        """Add a subtree as a child of a parent node. Returns the attached subtree root id."""
        if not isinstance(subtree, Tree):
            raise TypeError("subtree must be a Tree instance")

        self._reject_donor_this_verb_cannot_carry(subtree)

        node_mapping = self._allocate_donor_ids(parent, subtree)
        for node, new_id in node_mapping.items():
            self._write_node_data(new_id, dict(subtree.nodes[node]),
                                  replace=True)

        for u, v in subtree.edges:
            self._add_edge_raw(node_mapping[u], node_mapping[v])

        subtree_root = node_mapping[subtree.root]
        self._add_edge_raw(parent, subtree_root)

        self._post_mutation(scope_node=parent, op='add_subtree')
        return subtree_root

    def prune(self, node):
        """Remove a node and promote its children to its parent.

        They take its place among its siblings. Child order is ascending node
        id, and children added after the tree was built have higher ids than
        what follows them; they used to land there, so dissolving a group could
        send its notes to the end of the bar. Where the ids do not already say
        the right order, content moves between them as in :meth:`insert_child`:
        an id kept from before can then name another node, while instruments,
        slurs and envelopes follow what they were put on.
        """
        # LAYER-9: this used to check only the root, so pruning a node that is
        # not in the tree deleted nothing, mutated nothing and reported
        # success -- while `remove_subtree` raised for the identical argument
        # (it reaches `descendants`, which does check). Two public verbs, one
        # request, two answers. The wording below is `remove_subtree`'s so
        # they now answer alike.
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")
        if node == self.root:
            raise ValueError("Cannot prune the root node")

        parent = self.parent(node)
        children = list(self.successors(node))
        siblings = list(self.successors(parent))
        at = siblings.index(node)
        order = siblings[:at] + children + siblings[at + 1:]

        for child in children:
            self._add_edge_raw(parent, child)

        self._remove_node_raw(node)
        self._order_children(order)
        self._post_mutation(scope_node=parent, op='prune')

    def _order_children(self, order):
        """Make the siblings in *order* read in that order.

        Child order is ascending node id, so what moves is the content: the
        first id gets the first node's data and children, and so on, as in
        :meth:`insert_child`. Nothing happens when the order already holds.
        """
        slots = sorted(order)
        if slots == order:
            return
        contents = [(dict(self.nodes[n]), list(self.successors(n)))
                    for n in order]
        for n in slots:
            for c in list(self.successors(n)):
                self._remove_edge_raw(n, c)
        for slot, (payload, kids) in zip(slots, contents):
            self._write_node_data(slot, payload, replace=True)
            for c in kids:
                self._add_edge_raw(slot, c)
        relocation = {n: n for n in self.nodes}
        relocation.update(zip(order, slots))
        self._notify_nodes_relocated(relocation)

    def remove_subtree(self, node):
        """Remove a node and its entire subtree."""
        if node == self.root:
            raise ValueError("Cannot remove the root node")

        subtree_nodes = [node] + list(self.descendants(node))
        parent = self.parent(node)

        for n in subtree_nodes:
            self._remove_node_raw(n)
        self._post_mutation(scope_node=parent, op='remove_subtree')

    def replace_node(self, old_node, **attr):
        """Replace a node's attributes while preserving structure."""
        parent = self.parent(old_node)
        normalized = dict(attr)
        for layer in self._layers:
            normalized = layer.normalize_attrs(self, old_node, normalized, 'replace_node')
        for layer in self._layers:
            layer.validate_attrs(self, old_node, normalized, 'replace_node')
        self._write_node_data(old_node, copy.deepcopy(normalized if normalized else {}), replace=True)
        scope_node = parent if parent is not None else old_node
        self._post_mutation(scope_node=scope_node, op='replace_node')
        return old_node

    def _rebuild_group(self):
        """Rebuild the Group structure based on current graph state."""
        if hasattr(self, '_list'):
            attr = getattr(self, '_node_value_attr', 'label')

            def get_node_value(node):
                return self[node].get(attr, node)

            def get_children(node):
                return list(self.successors(node))

            structure = self._build_nested_structure(self.root, get_node_value, get_children)
            if isinstance(structure, tuple) and len(structure) > 1:
                self._list = Group(structure)
            else:
                self._list = Group((structure, tuple()))

    def graft_subtree(self, target_node, subtree, mode='replace'):
        """Graft a subtree onto the tree at the specified leaf node.

        This is the canonical description of the grafting modes; the
        RhythmTree and ParameterTree overrides refer back to it.

        Parameters
        ----------
        target_node : int
            The leaf to graft at. Grafting to a non-leaf raises.
        subtree : Tree
            The subtree to graft.
        mode : str, optional
            ``'replace'`` (default) -- the target leaf is replaced by the
            subtree's root, so the subtree stands in its place.
            ``'adopt'`` -- the target leaf is kept and the subtree's
            children are attached beneath it.

        Returns
        -------
        int
            The id of the grafted target node.
        """
        if not isinstance(subtree, Tree):
            raise TypeError("subtree must be a Tree instance")

        if target_node not in self:
            raise ValueError(f"Target node {target_node} not found in tree")

        if self.out_degree(target_node) > 0:
            raise ValueError(f"Target node {target_node} is not a leaf node. Can only graft to leaf nodes.")

        if mode not in ['replace', 'adopt']:
            raise ValueError(f"Invalid mode '{mode}'. Use 'replace' or 'adopt'")

        if mode == 'replace':
            return self._graft_replace_leaf(target_node, subtree)
        else:
            return self._graft_adopt_leaf(target_node, subtree)

    def _graft_replace_leaf(self, target_node, subtree):
        """Replace the leaf node with the subtree root."""
        parent = self.parent(target_node)

        # The donor root keeps the target's id; the rest are placed by sorted
        # rank so the free list's LIFO reuse cannot permute the donor's
        # siblings (see :meth:`_map_donor_ids`).
        node_mapping = self._map_donor_ids(
            n for n in subtree.nodes if n != subtree.root)
        for node, new_id in node_mapping.items():
            self._write_node_data(new_id, dict(subtree.nodes[node]),
                                  replace=True)
        node_mapping[subtree.root] = target_node

        self._write_node_data(target_node, copy.deepcopy(dict(subtree.nodes[subtree.root])), replace=True)

        for u, v in subtree.edges:
            if u == subtree.root:
                self._add_edge_raw(target_node, node_mapping[v])
            else:
                self._add_edge_raw(node_mapping[u], node_mapping[v])

        self._post_mutation(scope_node=parent, op='graft_subtree')
        return target_node

    def _graft_adopt_leaf(self, target_node, subtree):
        """Keep the leaf node and give it the children from subtree root."""
        subtree_nodes_except_root = [node for node in subtree.nodes if node != subtree.root]

        # Placed by sorted rank, not by allocation order -- see
        # :meth:`_map_donor_ids` for why the two differ.
        node_mapping = self._map_donor_ids(subtree_nodes_except_root)
        for node, new_id in node_mapping.items():
            self._write_node_data(new_id, dict(subtree.nodes[node]),
                                  replace=True)

        for u, v in subtree.edges:
            if u != subtree.root and v != subtree.root:
                self._add_edge_raw(node_mapping[u], node_mapping[v])

        subtree_root_children = list(subtree.successors(subtree.root))
        for child in subtree_root_children:
            self._add_edge_raw(target_node, node_mapping[child])

        self._post_mutation(scope_node=target_node, op='graft_subtree')
        return target_node

    def move_subtree(self, node, new_parent):
        """Move a subtree to a new parent.

        The moved node keeps its id, and child order is ascending node index
        (see :meth:`insert_child`), so it lands wherever its id ranks among
        the new parent's children -- NOT necessarily last.

        ``new_parent`` must be outside ``node``'s own subtree; moving a node
        under itself or under one of its descendants raises ``ValueError``.
        """
        # TREE-5: the only precondition here used to be the root check, so a
        # move into the moved node's own subtree removed one edge and added a
        # cycle. Nothing raised; `rx.is_directed_acyclic_graph` flipped to
        # False, and every traversal-based read (durations, events, onsets)
        # silently returned a truncated answer from then on -- measured, a
        # five-event tree reported two. Refusal, not repair: there is no
        # correct tree to build from the request.
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")
        if new_parent not in self:
            raise ValueError(f"Node {new_parent} not found in tree")
        if node == self.root:
            raise ValueError("Cannot move the root node")
        if new_parent == node or new_parent in self.descendants(node):
            relation = ("the node itself" if new_parent == node
                        else f"a descendant of {node}")
            raise ValueError(
                f"Cannot move node {node} under {new_parent}: {new_parent} is "
                f"{relation}. This would make the graph cyclic and every "
                f"traversal read would silently return a truncated answer. "
                f"Move {new_parent} out of {node}'s subtree first, or pick a "
                f"new parent outside it."
            )

        old_parent = self.parent(node)
        scope_node = new_parent
        if old_parent is not None and new_parent is not None:
            scope_node = self.lowest_common_ancestor(old_parent, new_parent)

        self._remove_edge_raw(old_parent, node)
        self._add_edge_raw(new_parent, node)

        self._post_mutation(scope_node=scope_node, op='move_subtree')

    def prune_to_depth(self, max_depth):
        """Prune the tree to a maximum depth."""
        if max_depth < 0:
            raise ValueError("max_depth must be non-negative")

        root_idx = self._get_node_index(self._root)

        depths = {}
        visited = set()
        queue = [(root_idx, 0)]

        while queue:
            node_idx, depth = queue.pop(0)
            if node_idx in visited:
                continue
            visited.add(node_idx)
            depths[node_idx] = depth

            for successor_idx in self._rx.successor_indices(node_idx):
                if successor_idx not in visited:
                    queue.append((successor_idx, depth + 1))

        indices_to_remove = [idx for idx, depth in depths.items() if depth > max_depth]

        for idx in indices_to_remove:
            node_obj = self._get_node_object(idx)
            self._remove_node_raw(node_obj)

        self._post_mutation(scope_node=None, op='prune_to_depth')

    def prune_leaves(self, n):
        """Prune n levels from each branch, starting from the leaves.

        The root is never removed: pruning stops once only the root is left,
        so a root-only tree is unchanged.
        """
        if n < 0:
            raise ValueError("n must be non-negative")
        if n == 0:
            return

        for _ in range(n):
            # TREE-6 / AUD-157: checked BEFORE the round, not after it. On a
            # root-only tree the root has out-degree 0 and is the round's
            # whole leaf list, so a check after the removal loop came too late:
            # the root was gone, `nodes` was empty, and `leaf_nodes` still
            # reported it.
            if self._rx.num_nodes() <= 1:
                break
            leaf_indices = [idx for idx in self._rx.node_indices() if self._rx.out_degree(idx) == 0]
            for idx in leaf_indices:
                node_obj = self._get_node_object(idx)
                self._remove_node_raw(node_obj)

        self._post_mutation(scope_node=None, op='prune_leaves')

    def structural_clone(self):
        """Fast data-preserving clone: same topology, same node ids.

        Clones the backing rustworkx graph (node ids preserved), gives every
        node a fresh payload dict (values shared — required because
        ``_evaluate`` and other internal writers mutate payload dicts in
        place), and carries layer state over via
        :meth:`~klotho.topos.graphs.trees.layers.TreeLayer.adopt_state`.
        Derived node data (e.g. evaluated metric durations) rides along
        verbatim, so the clone needs no re-evaluation.
        """
        cls = self.__class__
        new_tree = cls.__new__(cls)

        new_tree._rx = self._copy_rx(self._rx)
        meta = self._meta
        if all(isinstance(v, _IMMUTABLE_META_TYPES) for v in meta.values()):
            new_tree._meta = dict(meta)
        else:
            new_tree._meta = copy.deepcopy(meta)
        new_tree._structure_version = 0

        new_tree._root = self._root
        new_tree._list = self._list  # Group is an immutable tuple subclass
        new_tree._group_dirty = getattr(self, '_group_dirty', False)
        new_tree._layers = []
        # a clone belongs to a different owner: it rebinds its own observer
        new_tree._id_state_observer = None
        new_tree._init_layers()
        for old_layer, new_layer in zip(getattr(self, '_layers', ()), new_tree._layers):
            new_layer.adopt_state(old_layer, new_tree)

        return new_tree

    def _copy_own_state(self, new_tree):
        """Nothing here: :meth:`__deepcopy__` below carries a tree's state.

        Layers bind to one tree and an observer to one owner, so neither can
        be handed over as it stands.
        """

    def __deepcopy__(self, memo):
        """Create a deep copy of the tree including Tree-specific attributes.

        Topology, payloads and ``_meta`` are the base class's job:
        ``GraphCore.__deepcopy__`` freshens the payload dicts and says why
        (``_rx.copy()`` keeps them by reference, and ``_evaluate`` and other
        internal writers mutate them in place, so recomputing one twin would
        rewrite the other's cached durations and onsets). Values stay shared,
        which keeps Instrument/Envelope/Bind objects identical across the copy.
        This method adds only what a tree owns on top of that.
        """
        new_tree = super().__deepcopy__(memo)

        new_tree._root = self._root
        new_tree._list = copy.deepcopy(self._list, memo)
        new_tree._group_dirty = getattr(self, '_group_dirty', False)
        new_tree._layers = []
        # a clone belongs to a different owner: it rebinds its own observer
        new_tree._id_state_observer = None
        new_tree._init_layers()
        for old_layer, new_layer in zip(getattr(self, '_layers', ()), new_tree._layers):
            new_layer.clone_state(old_layer, new_tree, memo)

        return new_tree

    def _build_tree(self, root, children):
        """Build the tree structure from nested tuples."""
        attr = getattr(self, '_node_value_attr', 'label')
        root_id = self._add_node_raw(**{attr: root})
        self._add_children(root_id, children)
        return root_id

    def _add_children(self, parent_id, children_list):
        attr = getattr(self, '_node_value_attr', 'label')
        for child in children_list:
            match child:
                case tuple((D, S)):
                    duration_id = self._add_node_raw(**{attr: D})
                    self._add_edge_raw(parent_id, duration_id)
                    self._add_children(duration_id, S)
                case Tree():
                    child_attr = getattr(child, '_node_value_attr', 'label')
                    val = child[child.root].get(child_attr, child.root)
                    meta_val = child._meta if isinstance(child._meta, dict) else child._meta.to_dict('records')[0]
                    duration_id = self._add_node_raw(**{attr: val}, meta=meta_val)
                    self._add_edge_raw(parent_id, duration_id)
                    self._add_children(duration_id, child.group.S)
                case _:
                    child_id = self._add_node_raw(**{attr: child})
                    self._add_edge_raw(parent_id, child_id)

    @classmethod
    def _from_graph(cls, G, clear_attributes=False, renumber=True, node_attr='label'):
        """Create a Tree from a RustworkX graph or Graph."""
        if isinstance(G, GraphCore):
            graph = G
        else:
            graph = Graph.from_rustworkx(G)

        if not hasattr(graph._rx, 'in_degree'):
            raise TypeError("Tree graphs must be directed")

        def get_node_value(node_obj):
            node_data = graph[node_obj]
            if clear_attributes:
                return None
            value = node_data.get(node_attr)
            return value if value is not None else node_obj

        def get_children(node_obj):
            return list(graph.successors(node_obj))

        def _build_children_list(node_obj):
            return cls._build_nested_structure(node_obj, get_node_value, get_children)

        root_objects = [node for node in graph if graph.in_degree(node) == 0]
        if len(root_objects) != 1:
            raise ValueError(f"Graph must have exactly one root node, found {len(root_objects)}")

        root = root_objects[0]
        children_structure = _build_children_list(root)

        if cls is Tree:
            if isinstance(children_structure, tuple) and len(children_structure) > 1:
                tree = cls(children_structure[0], children_structure[1])
            else:
                tree = cls(children_structure, tuple())
        else:
            raise NotImplementedError(
                f"a {cls.__name__} cannot be built from a bare graph: a graph "
                f"does not carry what a {cls.__name__} needs beyond its nodes. "
                f"Use {cls.__name__}'s own constructors, or subtree() to take "
                f"a part of an existing one."
            )

        if renumber:
            tree.renumber_nodes()

        return tree

    @classmethod
    def _build_nested_structure(cls, root_node, get_node_value, get_children):
        """Build nested tuple structure from a tree starting at root_node."""
        children = get_children(root_node)
        if not children:
            return get_node_value(root_node)

        child_structures = []
        for child in sorted(children):
            child_structure = cls._build_nested_structure(child, get_node_value, get_children)
            child_structures.append(child_structure)

        root_value = get_node_value(root_node)
        return (root_value, tuple(child_structures))
