# Topos — Foundation Layer

> *"The name topos has been chosen to communicate a double message…
> to unite philosophical insight with mathematical explicitness."*
> — after Guerino Mazzola, *The Topos of Music*

`klotho.topos` provides the abstract mathematical and structural
primitives on which every other subpackage is built.  Nothing in this
layer has musical semantics—it is pure graph theory, set theory, and
formal grammars.

---

## Module Map

```
topos/
├── __init__.py
├── types.py               # abstract structural types
├── collections/
│   ├── _pattern.py        # Pattern runtime internals (NodeSpec, delegates)
│   ├── patterns.py        # permutations, autoref family, Haddad chaining
│   ├── sequences.py       # Nørgård infinity series, Pattern iterator
│   └── sets.py            # Operations, Sieve, GenCol, CombinationSet, PartitionSet
├── formal_grammars/
│   ├── alphabet.py        # Alphabet — symbol inventory
│   ├── rules.py           # RuleSet — production rules
│   ├── rewriting.py       # RewriteSystem, History + legacy helpers
│   ├── derivation.py      # DerivationTree, derive()
│   ├── interpreter.py     # Interpreter, State (turtle-style word interpretation)
│   └── markov.py          # markov_walk()
├── shapes/
│   └── polyominoes.py     # Shape + polyomino generation/placement
└── graphs/
    ├── core.py            # GraphCore — read-only base (RustworkX) + views
    ├── graphs.py          # Graph — mutable general-purpose graph
    ├── generators.py      # module-level topology generators
    ├── trees/
    │   ├── trees.py       # Tree (rooted DAG, layer-aware)
    │   ├── layers.py      # TreeLayer protocol
    │   └── group.py       # Group — immutable (D, S) tuple
    └── lattices/
        ├── lattices.py    # Lattice (n-dimensional grid)
        └── algorithms.py  # lattice-specific algorithms
```

---

## 1. GraphCore and Graph

**Files:** `topos/graphs/core.py` (`GraphCore`), `topos/graphs/graphs.py` (`Graph`)  
**Backend:** `rustworkx.PyGraph` (undirected) or `rustworkx.PyDiGraph` (directed)

`GraphCore` is the **read-only root** of every graph-shaped structure in
Klotho.  It wraps a RustworkX graph (stored as `self._rx`) and exposes
views, traversal, and query operations only — no public mutators.
`Graph(GraphCore)` adds free-form topology and node-data mutation for
general-purpose use.  Everything else (`Tree`, `Lattice`,
`CombinationSet`, …) inherits `GraphCore` directly and exposes either a
disciplined subset of mutators or none at all.

**Immutability is the absence of mutators**, not a runtime flag: an
immutable class like `Lattice` simply never defines `add_node`, so
calling it raises a plain `AttributeError`.

### Class Diagram

```mermaid
classDiagram
    class GraphCore {
        -_rx : rx.PyGraph | rx.PyDiGraph
        -_meta : dict
        -_structure_version : int
        +nodes : GraphNodeView
        +edges : GraphEdgeView
        +neighbors(node) list
        +predecessors(node) tuple
        +successors(node) tuple
        +descendants(node) tuple
        +ancestors(node) tuple
        +topological_sort()
        +subgraph(node) GraphCore
        +root_nodes : tuple
        +has_edge(u, v) bool
        +copy()
        +to_networkx()
        +to_directed() Graph
        #_add_node_raw(**attr) int
        #_add_edge_raw(u, v, **attr)
        #_write_node_data(node, attrs, replace)
        #_invalidate_caches()
    }

    class Graph {
        +add_node(**attr) int
        +add_edge(u, v, **attr)
        +remove_node(node)
        +remove_edge(u, v)
        +set_node_data(node, **attr)
        +update_node_data(node, attrs)
        +replace_node_data(node, attrs)
        +update(edges, nodes)
        +clear()
    }

    class GraphNodeView {
        +__getitem__(node) MappingProxyType
        +__iter__()
        +__contains__(node)
        +__len__()
        +__call__(data=False)
    }

    class GraphEdgeView {
        +__iter__()
        +__len__()
        +__call__(data=False)
        +__getitem__(edge) MappingProxyType
    }

    GraphCore <|-- Graph
    GraphCore *-- GraphNodeView
    GraphCore *-- GraphEdgeView
```

### Raw Write Primitives

Subclasses and internal code perform sanctioned writes through the
protected `_*_raw` primitives on `GraphCore` (`_add_node_raw`,
`_add_edge_raw`, `_remove_node_raw`, `_remove_edge_raw`,
`_write_node_data`).  These write directly to `self._rx` and invalidate
caches, but apply **no validation or recomputation policy** — policy
lives in the public mutators of each subclass (`Graph` passes writes
straight through; `Tree` routes them through attached layers, see §2).

### Constructors on `Graph`

| Classmethod | Description |
|---|---|
| `from_rustworkx(rx_graph)` | Wrap an existing RustworkX graph |
| `from_networkx(nx_graph)` | Convert from NetworkX |
| `from_nodes_edges(nodes, edges)` | Build from explicit lists |
| `from_edges(edges)` | Infer nodes from edge list |
| `empty_graph(n)` | *n* isolated nodes |
| `directed()` / `digraph()` | Empty directed graph |

### Topology Generators (module-level)

Topology builders are **module-level functions** in
`topos/graphs/generators.py`, re-exported from `klotho.topos.graphs`.
They were moved out of `Graph` so they are not inherited (and broken)
by subclasses such as `Tree` or `RhythmTree`.  Each returns a mutable
`Graph`:

| Function | Description |
|---|---|
| `path_graph(n_nodes)` | Linear chain |
| `cycle_graph(n_nodes)` | Ring |
| `star_graph(n_nodes, center=0)` | Hub-and-spoke |
| `random_graph(n_nodes, p=0.3)` | Erdős–Rényi random |
| `complete_graph(n_nodes)` | Fully connected |
| `grid_graph(dims, periodic=False)` | *n*-dimensional grid |
| `from_cost_matrix(matrix, items)` | Complete weighted graph |

```python
from klotho.topos.graphs import complete_graph
g = complete_graph(5)          # a mutable Graph
```

### Payload Access Is Read-Only

`GraphCore`'s views hand out node and edge payloads as a
`MappingProxyType`, so a direct write raises `TypeError`:

- node data: `graph.nodes[n]`, `graph[n]`, `graph.nodes(data=True)` and
  `graph.nodes_with_data()`;
- edge data: `graph.edges[u, v]` and `graph.edges(data=True)`.

`Lattice` has its own edge view (`LatticeEdgeView`, §4), which still
yields plain dicts from `edges(data=True)`.

All node-data mutation goes through the sanctioned methods
(`set_node_data`, `update_node_data`, `replace_node_data`).  There is
**no edge-data setter**: to change an edge's payload, call
`remove_edge(u, v)` and then `add_edge(u, v, **attr)`.  (Calling
`add_edge` on a pair that already has an edge adds a second, parallel
edge; it does not update the first.)

A proxy is not a `dict`.  Code that consumes view output should test for
`collections.abc.Mapping`, and call `dict(...)` to get a copy it can
change, serialise or pickle.  `Graph.from_edges` and
`Graph.from_nodes_edges` accept view output directly.

### Directed-Only Questions

`descendants`, `ancestors` and `topological_sort` follow edge direction,
so on an undirected graph they raise `TypeError`; use `neighbors()` for
adjacency.  `to_directed()` copies every node and edge payload one
level deep, so a later write on either graph is not seen by the other.

### Cache Invalidation

- `_structure_version` is an integer counter bumped on every structural
  change.
- `@lru_cache` decorates `descendants`, `ancestors`, `successors`,
  `predecessors`; the cached methods read `_structure_version` so stale
  entries are never returned.
- `_invalidate_caches()` clears these caches and is called
  automatically by every raw write primitive.

---

## 2. Tree

**File:** `topos/graphs/trees/trees.py`  
**Inherits:** `GraphCore` (always directed)

A rooted directed acyclic tree built from nested `(D, S)` tuple
notation, where `D` is a value and `S` is a tuple of children.

`Tree` does **not** inherit `Graph`, so it never exposes free-form
`add_node`/`add_edge`.  Structural changes go exclusively through its
sanctioned mutators (`add_child`, `insert_child`, `add_subtree`,
`prune`, `graft_subtree`, `move_subtree`, …), and node-data writes are
routed through attached **layers** (see below).

### Class Diagram

```mermaid
classDiagram
    GraphCore <|-- Tree

    class Tree {
        +_node_value_attr : str = "label"
        -_layers : list~TreeLayer~
        +root : int
        +group : Group
        +layers : tuple
        +depth : int
        +k : int
        +leaf_nodes : tuple
        +subtree_leaves(node) tuple
        +depth_of(node) int
        +parent(node) int
        +ancestors(node) tuple
        +descendants(node) tuple
        +branch(node) tuple
        +siblings(node) tuple
        +lowest_common_ancestor(a, b) int
        +subtree(node, renumber=True) Tree
        +at_depth(n, operator='==') list
        +path_signature(root, target) tuple
        +node_from_signature(root, signature) int
        +map_parallel_nodes(other_tree) dict
        +attach_layer(layer)
        +set_id_state_observer(callback)
        +set_node_data(node, **attr)
        +update_node_data(node, attrs)
        +replace_node_data(node, attrs)
        +add_child(parent, **attr) int
        +insert_child(parent, index, **attr) int
        +add_subtree(parent, subtree)
        +prune(node)
        +remove_subtree(node)
        +replace_node(old_node, **attr)
        +graft_subtree(target, subtree, mode)
        +move_subtree(node, new_parent)
        +prune_to_depth(max_depth)
        +prune_leaves(n)
    }

    class TreeLayer {
        +owned_keys : frozenset
        +derived_keys : frozenset
        +on_attach(tree)
        +normalize_attrs(tree, node, attrs, op)
        +validate_attrs(tree, node, attrs, op)
        +data_scope(tree, node, changed_keys, op)
        +on_structure_changed(tree, scope, op)
        +invalidate(tree)
        +on_nodes_remapped(tree, mapping)
        +on_clone(tree)
        +clone_state(source_layer, new_tree, memo)
    }

    class Group {
        +D : value
        +S : tuple
    }

    Tree o-- TreeLayer : notifies
    Tree *-- Group
```

`set_id_state_observer` registers the owner of id-keyed state that lives
*outside* the tree; the callback gets exactly what an attached layer gets
from `on_nodes_remapped`.  See **Id-Keyed State Follows Content** below.

### Construction from Nested Tuples

Trees are built from a recursive `(D, S)` notation:

```python
Tree(root=4, children=(1, (2, (1, 1)), 1))
```

This produces:

```
       4
      /|\
     1  2  1
       / \
      1   1
```

During `__init__`, `_build_tree` recursively walks the tuple, using the
protected raw primitives (`_add_node_raw` / `_add_edge_raw`) inherited
from `GraphCore`.  There is no public `add_node`/`add_edge` on `Tree`
at any point — post-construction structural changes must go through
`add_child`, `add_subtree`, `prune`, etc., which always end in
`_post_mutation`.

### Child Order Is Node Index

**Child order is ascending rustworkx node index, and nothing else.**
`GraphCore.successors` returns `tuple(sorted(...))`, so *the sort is the
ordering model*.  There is no separate edge-order concept anywhere in the
tree stack — nothing stores a rank, and no edge attribute carries one.

Two consequences follow directly:

- **Rank means index rank.**  `insert_child(parent, k, **attr)` therefore
  cannot renumber; it shifts the **content** of ranks `k…n−1` one slot
  right and writes the new content into the vacated slot `k`.  Content is
  the pair (node data, child list), so a shifted sibling carries its whole
  subtree with it.  Negative indices count from the end as in
  `list.insert`; out of range raises `IndexError` instead of clamping.
- **Node identity follows position, not content.**  Slot `k` keeps its id
  and receives the *new* content, so an external handle to a shifted
  sibling now denotes a different node than it did before the call.  The
  tree's **own** id-keyed state is not an external handle: instrument
  bindings, slurs and the `Bind` memo move with the content they
  describe.  See *Id-Keyed State Follows Content* below.

This is also why no renumbering machinery exists:
**`GraphCore.renumber_nodes` is a no-op stub** — it validates the `method`
argument and returns `self` unchanged.

`insert_child` inserts a **leaf**.  A composed operand needs no second
primitive — subdivide the returned id afterwards:

```python
new_id = rt.insert_child(parent, 1, proportion=3)
rt.subdivide(new_id, (1, 2))
```

There is deliberately no `insert_subtree`.  Note also that `add_child`
cannot promise a last position: rustworkx **reuses freed node indices**,
so a new node can land anywhere in the sorted order — including a slot
that a removed node used to occupy.

### Id-Keyed State Follows Content

Because freed indices are reused, state keyed by node id does not merely
leak when its node dies: it **re-attaches** to whatever lands in the
freed slot.  A node id is therefore an address, not an identity, and any
map keyed by one has to be told when the tree moves things around.
There are two seams for this, and neither is the caller's job.

- **Death is generic and belongs to the layer.**  Every structural
  mutator ends in `_post_mutation`, which calls
  `TreeLayer.on_structure_changed`, so a layer drops the entries whose
  nodes are gone there — one place covering `prune`, `remove_subtree`,
  `prune_leaves` and `prune_to_depth` at once.  `ParameterLayer` does
  exactly this for instrument bindings.
- **Relocation is raised by whoever moves content.**
  `Tree._notify_nodes_relocated(mapping)` announces that content moved
  between ids.  It is raised today by `Tree.insert_child`,
  `RhythmTree._respell`, and `CompositionalTree`'s leaf-surface
  announcement after `subdivide`/`graft_subtree` (a node that stopped
  being a leaf keeps its id but must not keep leaf-level overlays).

The mapping is **total over the ids that survived** — old id → the id
now holding that content — so a receiver never has to ask whether an id
still exists.  Mid-`_respell` it could not answer: every new slot is "in
the tree" and half of them are recycled indices, so the question returns
a lie.  An id absent from the mapping was **destroyed**, and every
id-keyed map must drop it.

`_notify_nodes_relocated` reaches every attached layer through
`TreeLayer.on_nodes_remapped`, and one further receiver:
`Tree.set_id_state_observer(callback)` registers the owner of id-keyed
state that lives **outside** the tree.  A `CompositionalUnit` keeps slur
specs, the `Bind` memo and control-envelope targets on itself, and the
tree's verbs are reachable without going through it (`uc._rt.insert(…)`),
so the unit registers an observer rather than wrapping every verb.

Two limits are the useful half:

- **A pure deletion raises no relocation.**  `prune` and
  `remove_subtree` notify layers only; an owner outside the tree is not
  told, and purges in its own deleter — which is what
  `CompositionalUnit.prune` and `.remove_subtree` do.
- **A clone gets no observer.**  `subtree`, `from_tree_structure`,
  `structural_clone` and `__deepcopy__` all set it back to `None`: the
  clone belongs to a different owner, which rebinds itself.  If it
  inherited the observer, editing the copy would rewrite the original's
  overlays.

### Tree Layers

Domain behavior (rhythm, harmony, parameters) lives in `TreeLayer`
objects (`topos/graphs/trees/layers.py`) attached to a tree, not in
subclass method overrides.  A layer owns a set of writable node-data
keys (`owned_keys`), declares the keys it computes (`derived_keys`),
and implements recompute rules.  Subclasses attach their layers in the
`_init_layers` hook:

- **`RhythmLayer`** (chronos) — owns `proportion`/`tied`, derives
  `metric_duration`/`metric_onset`.
- **`HarmonicLayer`** (tonos) — owns `factor`, derives
  `multiple`/`harmonic`/`ratio`.
- **`ParameterLayer`** (thetos) — owns pfield/mfield overrides,
  instruments, and the effective-value cache.

Multiple layers can be attached to a single tree:
`CompositionalTree` carries **both** a rhythm layer and a parameter
layer on one topology, which is how a `CompositionalUnit` avoids
mirroring two trees.

### Node-Data Write Pipeline

Every node-data write (`set_node_data`, `update_node_data`,
`replace_node_data`) is routed through the attached layers:

```mermaid
flowchart LR
    A["set_node_data(node, **attr)"] --> B["layer.normalize_attrs (each layer)"]
    B --> C["layer.validate_attrs (each layer)"]
    C --> D["layer.data_scope → scope node"]
    D --> E["_write_node_data (raw)"]
    E --> F["_post_mutation(scope)"]
    F --> G["_invalidate_caches"]
    F --> H["layer.on_structure_changed (each layer)"]
```

Structural mutators (`add_child`, `prune`, …) skip the data hooks but
also end in `_post_mutation`, so layers always get a chance to
recompute derived fields (e.g. `RhythmLayer` re-runs the rhythm-tree
evaluation for the affected scope).

### `_node_value_attr`

Subclasses override this class attribute to use a domain-specific name:

| Subclass | `_node_value_attr` |
|---|---|
| `Tree` | `'label'` |
| `RhythmTree` | `'proportion'` |
| `HarmonicTree` | `'factor'` |
| `ParameterTree` | `'label'` (popped from node data after init) |

### `from_tree_structure`

A key factory: creates a new tree instance with the **same topology**
as a source tree but **empty node data**, then re-runs `_init_layers`.
Used to derive parameter-tree snapshots from a rhythm-bearing tree's
shape.

---

## 3. Group

**File:** `topos/graphs/trees/group.py`  
**Inherits:** `tuple` (immutable)

An immutable `(D, S)` pair representing a duration and its
subdivisions.  Provides `.D` and `.S` properties plus helper functions:

| Function | Purpose |
|---|---|
| `factor_children` | Multiply all children by a factor |
| `refactor_children` | Normalize children to a new sum |
| `get_signs` | Extract the sign of each child |
| `get_abs` | Absolute value of each child |
| `rotate_children` | Cyclic rotation of subdivision list |
| `format_subdivisions` | Pretty-print a subdivision tuple |

---

## 4. Lattice

**File:** `topos/graphs/lattices/lattices.py`  
**Inherits:** `GraphCore` (undirected)

An *n*-dimensional grid graph with coordinate-based access.  The grid
itself is produced by the `grid_graph` generator during construction.

### Class Diagram

```mermaid
classDiagram
    GraphCore <|-- Lattice

    class Lattice {
        -_coord_to_node : dict
        -_node_to_coord : dict
        -_dimensionality : int
        -_resolution : list[int]
        -_bipolar : bool
        -_periodic : bool
        +dimensionality : int
        +resolution : list[int]
        +bipolar : bool
        +coords : list[tuple]
        +get_node(coord) int
        +get_coordinates(node_id) tuple
        +neighbors(coord) list[tuple]
        +symmetries(reflections=False) list
        +number_of_nodes() int
        +number_of_edges() int
        +__getitem__(coord) MappingProxyType
        +__contains__(coord) bool
    }

    class LatticeEdgeView {
        +__iter__() yields (coord_a, coord_b, data)
    }

    Lattice *-- LatticeEdgeView
```

### Key Properties

- **`dimensionality`** — number of axes (default 2).
- **`resolution`** — points per axis (int or list; default 10).
- **`bipolar`** — if `True` (default), coordinates range `[-res, +res]`;
  otherwise `[0, res]`.
- **`periodic`** — wraps edges at boundaries (torus topology).

Large or high-dimensional lattices are built **lazily**: when the
estimated size crosses a threshold (`_should_use_lazy`), coordinates
are materialized on demand (`_materialize_coord`) instead of eagerly
building the full grid.  `symmetries(reflections=False)` enumerates
the lattice's orientation symmetries (used for shape placement,
10.9.0).

### Coordinate ↔ Node Mapping

Externally, lattice nodes are addressed by coordinate tuples
`(x, y, ...)`.  Internally, each coordinate maps to an integer node ID
in the RustworkX graph.  The `Lattice` acts as an adapter between these
two addressing schemes.

### Immutability

`Lattice` builds its graph during construction and then exposes **no
mutators** — since it inherits only `GraphCore`, there is no
`add_node`/`set_node_data` to call, and attempting one raises a plain
`AttributeError`.  Subclasses that need writable node data
(`ParameterField`) add their own sanctioned write methods (e.g.
`set_field_value`) on top.

---

## 5. Collections

### 5.1 `Operations` (static set operations)

Pure static methods for mathematical set operations:

`union`, `intersect`, `diff`, `symm_diff`, `is_subset`, `is_superset`,
`invert`, `transpose`, `complement`, `congruent`, `intervals`,
`interval_vector`.

### 5.2 `Sieve`

Implements Xenakis-style sieves — modular-arithmetic pitch/rhythm
filters composed with logical operations (`&`, `|`, `^`, `~`).

### 5.3 `GenCol`

Generated collection: multiplicative construction from a generator
ratio iterated within a period
(`GenCol(generator='3/2', period=2, iterations=7)`).  Exposes
`collection`, `normalized_collection` (period-reduced), and `steps`.

### 5.4 `CombinationSet`

**Inherits:** `GraphCore`

Generates all *r*-combinations from a set of factors and **is itself a
graph**: a complete graph with combinations as nodes, built during
construction into the backing rustworkx handle.  There is no separate
`.graph` property — query the object directly (`cs.nodes`,
`cs.edges`, …).  Key properties: `factors`, `rank`, `combos`,
`factor_to_alias`, `alias_to_factor`.  As with all `GraphCore`-only
classes, it exposes no mutators.  `CombinationProductSet` (tonos)
extends it.

### 5.5 `PartitionSet`

A plain (non-graph) class.  Generates all partitions of an integer *n*
into exactly *k* parts and computes structural features.  Key
properties: `data` (pandas DataFrame with `partition`, `unique_count`,
`span`, `variance` columns), `partitions`, `mean`.

### 5.6 `Pattern`

Cyclical iterator over nested structure
(`Pattern(iterable, end=False)`).  A nested list is a **sub-pattern**
that advances by one element each time the enclosing pattern reaches
it (it does *not* flatten):

```python
p = Pattern([1, [2, 3], 4])
[next(p) for _ in range(6)]  # [1, 2, 4, 1, 3, 4]
```

The full cycle length is exposed as `length`; `materialize_period()`
returns one full period without disturbing iteration state;
`position` and `reset()` manage the cursor.  The compiled structure
is available as `spec` (a `NodeSpec` from `_pattern.py`).

### 5.7 `patterns.py` — permutation and autoreference

**File:** `topos/collections/patterns.py`

The combinatorial generators most of `chronos` builds subdivision specs
from.  All return plain nested tuples, ready to pass as `subdivisions`.

| Function | Purpose |
|---|---|
| `permute_list(lst, pt, preserve_signs=False)` | Haddad's Algorithm 4 — permute a list by a permutation index |
| `autoref(*args, preserve_signs=False, depth=1)` | Algorithm 5 — pair each rotation of the list with the list itself.  `depth > 1` recurses: a list of length *n* yields `n ** (depth + 1)` leaves.  `preserve_signs=True` is **refused above depth 1**, because from the second level a member is a subtree and a sign has no meaning on one |
| `autoref_rotmat(*args, mode='G', preserve_signs=False)` | The four named rotation matrices.  Modes `G`, `S`, `D`, `C` |
| `autoref_rotmat_all(*args, preserve_signs=False)` | **The fifth process** — the full `n²` matrix, every head rotation against every tail rotation, row-major as `k = n·p + q`.  The four named modes are **lines through it**: `S` is `p = 0`, `D` is `q = 0`, `G` is the diagonal `q = p`, and `C` is `q = 2p` |
| `iso_pairs(*lists)` | Cyclic tuples across any number of lists |
| `substitute(elements)` | Haddad's rhythmic substitution (§2.3.6, *« De la substitution »* — "On substitution"): each element becomes the head of a `(D, S)` pair whose tail holds the **single** next element, circularly.  Every resulting group has exactly one child |
| `pair_adjacent(elements)` | **Not Haddad's** — Klotho's own width-2 variant of the same idea.  Kept distinct on purpose; do not read it as the thesis operation |
| `nested_chain(elements)` | Nested chain structure |
| `alternate_sequence(elements)` | Elements alternate between head and tail |

Both `autoref` and `autoref_rotmat` accept **one** list, or **two lists
of equal length** — the two-list form is a Klotho extension, not in the
thesis.

### 5.8 `Norg` (Nørgård infinity series)

Per Nørgård's self-similar integer sequence, used as a pitch or
rhythm generator.  Static methods: `inf(start=0, size=128, step=1)`,
`inf_num(n)`, `n_partite(seed, inv_pat, size=128)`, `lake()`.

### Collection Relationships Diagram

```mermaid
classDiagram
    class Operations {
        +union()$
        +intersect()$
        +diff()$
        +transpose()$
        +invert()$
        +complement()$
    }

    class Sieve {
        +modulus : int
        +residue : int
        +N : int
        +period
        +r
        +congr
        +compl
        +__and__()
        +__or__()
        +__sub__()
        +__xor__()
        +__invert__()
    }

    class GenCol {
        +generator : Fraction
        +period : Fraction
        +iterations : int
        +collection : list
        +normalized_collection : list
        +steps : set
    }

    class CombinationSet {
        +factors : tuple
        +rank : int
        +combos : set
        +factor_to_alias : dict
        +alias_to_factor : dict
    }

    class PartitionSet {
        +data : DataFrame
        +partitions : tuple
        +mean : float
    }

    class Pattern {
        +length : int
        +position : int
        +__next__()
        +reset()
        +materialize_period() tuple
    }

    class Norg {
        +inf(start, size, step)$
        +inf_num(n)$
        +n_partite(seed, inv_pat, size)$
        +lake()$
    }

    GraphCore <|-- CombinationSet
```

---

## 6. Formal Grammars

`topos/formal_grammars/` is a full rewriting-system package (expanded
in 10.5.0/10.6.0 from the old single-module engine):

| Symbol | Module | Purpose |
|---|---|---|
| `Alphabet` | `alphabet.py` | Symbol inventory of a rewriting system |
| `RuleSet(rules, alphabet=None)` | `rules.py` | Mapping of production rules (weighted options allowed) |
| `RewriteSystem(rules, axiom, alphabet=None, rng=None)` | `rewriting.py` | L-system-style rewriting; `step(word)`, `generate(generations, word_limit=None, mutation=0.0)` → `History` |
| `History(words, rules)` | `rewriting.py` | Sequence of words, one per generation |
| `DerivationTree` / `derive(axiom, rules, max_depth=4, rng=None)` | `derivation.py` | Recursive (possibly stochastic) derivation as a tree |
| `Interpreter(state=None, actions=None, brackets=None, …)` / `State` | `interpreter.py` | Turtle-style word interpretation; `run(word)` |
| `markov_walk(table, start=None, length=16, rng=None)` | `markov.py` | First-order Markov chain walk |

Word utilities in `rewriting.py`: `balance_brackets(word)`,
`bracket_depth(word)`, `show_generations(history)`,
`word_stats(word, alphabet=None)`.

Legacy helpers (kept, now in `rewriting.py`):

| Function | Purpose |
|---|---|
| `rand_rules(symbols, word_length_min=1, word_length_max=3)` | Generate random production rules |
| `constrain_rules(rules, constraints)` | Mutate rules to satisfy constraints |
| `apply_rules(rules, axiom)` | One step of rule application |
| `gen_str(generations=0, axiom='', rules=None, display=False)` | Dict of strings, one per derivation step |

---

## 7. Shapes (`topos/shapes/`)

Polyomino generation and placement (new in 10.8.0):

| Symbol | Purpose |
|---|---|
| `Shape` | Immutable tuple of cells with canonical form |
| `polyominoes(n, dims=2, kind='one-sided')` | Generate all polyominoes (or polycubes) of *n* cells |
| `normalize(cells)` | Translate cells to canonical origin |
| `translate(cells, offset)` | Shift cells by an offset |
| `rotations(cells, reflections=False, group=None)` | All orientations of a cell set |
| `center(cells)` | Centroid of a cell set |
| `fits(cells, lattice)` / `placements(piece, lattice, orientations=True)` | Test / enumerate placements on a lattice |
| `overlap(a, b)` / `contact(a, b)` | Cell-set intersection / adjacency tests |

Shapes pair with `Lattice.symmetries()` and the
`plot(lattice, layout='cells', shape=…)` board-style visualization
(see the semeios doc).

---

## Inheritance Summary

```mermaid
classDiagram
    GraphCore <|-- Graph
    GraphCore <|-- Tree
    GraphCore <|-- Lattice
    GraphCore <|-- CombinationSet
    Tree <|-- RhythmTree
    Tree <|-- HarmonicTree
    Tree <|-- ParameterTree
    RhythmTree <|-- CompositionalTree
    Lattice <|-- ToneLattice
    Lattice <|-- ParameterField
    CombinationSet <|-- CombinationProductSet

    class GraphCore { topos }
    class Graph { topos }
    class Tree { topos }
    class Lattice { topos }
    class CombinationSet { topos }
    class RhythmTree { chronos }
    class HarmonicTree { tonos }
    class ParameterTree { thetos }
    class CompositionalTree { thetos }
    class ToneLattice { tonos }
    class ParameterField { thetos }
    class CombinationProductSet { tonos }
```

All domain-specific graph structures trace back to **`GraphCore`**
through `Tree`, `Lattice`, or `CombinationSet`, inheriting the views,
traversal/query API, and cache system.  Mutation is opt-in per class:
`Graph` for free-form graphs, `Tree` for structural mutators plus
layer-validated node data, and nothing at all for the immutable
classes.  (`CompositionalTree` additionally mixes in
`ParameterApiMixin` — see the thetos doc.)
