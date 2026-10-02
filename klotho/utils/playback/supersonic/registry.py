"""Runtime, in-memory registry for SuperSonic SynthDefs.

This module lets callers register compiled SuperCollider SynthDefs at
runtime (e.g. ones authored with Supriya) so the SuperSonic engine can
load them in the browser and the instrument layer can build a
:class:`~klotho.thetos.instruments.synthdef.SynthDefInstrument` for them
-- all without writing any files to the package assets directory.

Two pieces of state must be made available for a registered synth:

- the compiled ``.scsyndef`` bytes (base64-encoded) so the browser
  scsynth can ``loadSynthDef`` them, and
- the ``{control_name: default_value}`` controls dict so the Python
  instrument layer and the browser auto-release logic can introspect it.

The on-disk asset/manifest loaders in
:mod:`klotho.utils.playback.supersonic.engine` and
:mod:`klotho.thetos.instruments._shared` overlay these runtime maps on
each call, so registrations take effect immediately (no reimport).
"""

import base64

_RUNTIME: dict[str, dict] = {}

#: Folder name -> taxonomy kind, mirroring the layout under ``synthdefs/``.
_FOLDER_TO_KIND = {"instruments": "inst", "effects": "fx", "infra": "infra"}
_REGISTRY_VERSION = 0


def _round_default(v):
    """Undo float32 round-off in a SynthDef control default.

    A compiled ``.scsyndef`` stores defaults as float32, so ``0.08`` comes
    back as ``0.07999999821186066``. The bundled manifest is built with this
    applied (see ``scripts/regenerate_manifest.build_manifest``), so runtime
    registration must apply it too or the same synth reports different
    defaults depending on how it was loaded.
    """
    try:
        return float(f"{v:.7g}")
    except (TypeError, ValueError):
        return v


def registry_version() -> int:
    """Monotonic counter bumped on every runtime (un)registration; lets
    consumers memoize merged manifest views."""
    return _REGISTRY_VERSION


def register_compiled(def_name: str, compiled_bytes: bytes, controls: dict,
                      kind: str = "inst", mono_safe: bool = False) -> str:
    """Register a compiled SynthDef's bytes + controls under ``def_name``.

    Parameters
    ----------
    def_name : str
        The SynthDef name (must match the name embedded in the compiled
        bytes so the browser registers it under the same key).
    compiled_bytes : bytes
        The compiled ``.scsyndef`` blob.
    controls : dict
        ``{control_name: default_value}`` for the synth.
    kind : str, optional
        ``'inst'`` (default) or ``'fx'`` — how the def participates in
        the instrument/effect taxonomy.
    mono_safe : bool, optional
        Record, at registration, that this 2-out def's second channel is
        exactly 0.0 at ``pan=-1`` -- see :func:`mark_mono_safe`, which
        applies the same checks and is the usual way to set it.  An
        invalid claim raises and registers nothing.

    Returns
    -------
    str
        ``def_name`` (for convenience / chaining).
    """
    if kind not in ("inst", "fx"):
        raise ValueError(f"kind must be 'inst' or 'fx', got {kind!r}")
    entry = {
        "b64": base64.b64encode(bytes(compiled_bytes)).decode("ascii"),
        "controls": dict(controls),
        "kind": kind,
        "io": _io_from_compiled(compiled_bytes, def_name),
    }
    if mono_safe:
        problems = _mono_safe_problems(def_name, entry)
        if problems:
            raise ValueError(_mono_safe_refusal({def_name: problems}))
        entry["mono_safe"] = True
    global _REGISTRY_VERSION
    _RUNTIME[def_name] = entry
    _REGISTRY_VERSION += 1
    return def_name


#: Output UGens that ADD to the bus.  A mono-safe def on the last lane also
#: writes lane ``width`` (one past the end) with exactly 0.0; through these
#: that is a no-op, through ``ReplaceOut``/``XOut`` it would overwrite
#: whatever the next bus holds.
_ADDITIVE_WRITERS = frozenset({"Out", "OffsetOut"})


def _mono_safe_problems(def_name: str, entry: dict) -> list:
    """Every reason ``entry`` cannot carry the mono-safe mark; ``[]`` if it can."""
    problems = []
    io = entry.get("io") or {}
    outs = io.get("outs")
    if outs != 2:
        problems.append(
            f"writes {outs if outs is not None else 'an unrecorded number of'} "
            f"channel{'' if outs == 1 else 's'}; mono-safe is a claim about a "
            f"2-channel def's second channel")
    writers = sorted({w.get("ugen") for w in io.get("writes") or []})
    bad = [w for w in writers if w not in _ADDITIVE_WRITERS]
    if bad:
        problems.append(
            f"writes with {', '.join(bad)}, which would overwrite the lane "
            f"above the last speaker; only an additive Out/OffsetOut stage "
            f"leaves it untouched")
    if "pan" not in (entry.get("controls") or {}):
        problems.append("declares no pan control, so nothing pins it to one speaker")
    return problems


def _mono_safe_refusal(by_name: dict) -> str:
    lines = [f"  {name!r}: " + "; ".join(reasons)
             for name, reasons in by_name.items()]
    return (
        "mark_mono_safe refused (nothing was marked):\n" + "\n".join(lines) +
        "\nThe mark says a 2-out def's second channel is exactly 0.0 at pan=-1, "
        "as an NRT render showed; it lets the def sit on the LAST speaker of an "
        "array as a point source."
    )


def mark_mono_safe(def_names) -> list:
    """Record that each named runtime def is **mono-safe**: a 2-out def
    whose second channel is bit-exact 0.0 at ``pan=-1``.

    This is the loader's claim, not Klotho's inference -- Klotho cannot
    see an output stage.  Make it only after rendering the def through
    scsynth NRT at ``pan=-1`` and checking that every sample of its second
    channel is 0.0 (a ``Pan2``/``Balance2`` LAST in the graph passes; a
    def that pans and then adds a stereo reverb does not).  The Sonic
    Pavilion bank's canary list is produced exactly this way.

    With the mark, ``_apply_spatial_routing`` lets the def sit on the LAST
    lane of a speaker array when its pan is pinned or authored to -1: the
    second channel then lands one lane past the array as exactly 0.0,
    which an additive ``Out``/``OffsetOut`` turns into a no-op.  Without
    it the lane-overrun refusal stands.

    Refused, all-or-nothing and naming every reason, for a name that is
    not registered at runtime (bundled defs are not markable: nothing
    rendered them), a def that does not write exactly 2 channels, one with
    no ``pan`` control, or one whose output UGen is not additive.

    Returns the names, in order, for chaining.
    """
    names = list(def_names)
    problems = {}
    for name in names:
        entry = _RUNTIME.get(name)
        if entry is None:
            problems[name] = [
                "not registered at runtime -- only a def registered with "
                "register_compiled()/register_compiled_file() can be marked, "
                "because the mark is a claim about those compiled bytes"]
            continue
        found = _mono_safe_problems(name, entry)
        if found:
            problems[name] = found
    if problems:
        raise ValueError(_mono_safe_refusal(problems))
    global _REGISTRY_VERSION
    for name in names:
        _RUNTIME[name]["mono_safe"] = True
    _REGISTRY_VERSION += 1
    return names


def is_mono_safe(def_name) -> bool:
    """True iff ``def_name`` is a runtime def carrying the mono-safe mark."""
    from klotho.thetos.instruments._shared import canonical_def_name
    entry = _RUNTIME.get(canonical_def_name(def_name))
    return bool(entry and entry.get("mono_safe"))


def runtime_mono_safe() -> frozenset:
    """The names of every runtime def marked mono-safe."""
    return frozenset(name for name, entry in _RUNTIME.items()
                     if entry.get("mono_safe"))


def runtime_assets() -> dict:
    """Return ``{def_name: base64_bytes}`` for all runtime-registered synths."""
    return {name: entry["b64"] for name, entry in _RUNTIME.items()}


def runtime_controls() -> dict:
    """Return ``{def_name: {control: default}}`` for all runtime synths."""
    return {name: dict(entry["controls"]) for name, entry in _RUNTIME.items()}


def runtime_kinds() -> dict:
    """Return ``{def_name: kind}`` for all runtime-registered synths."""
    return {name: entry.get("kind", "inst") for name, entry in _RUNTIME.items()}


def runtime_io() -> dict:
    """Return ``{def_name: io_record}`` for all runtime-registered synths.

    Same record shape as ``assets/io.json`` (``ins``/``outs``/``reads``/
    ``writes``), and produced by the same function, so a Supriya-authored
    def is width-checkable exactly like a bundled one.  A def whose widths
    could not be derived is **omitted**, not recorded as zero: a missing
    entry means "refuse", and a zero would read as "touches no bus".
    """
    return {name: entry["io"] for name, entry in _RUNTIME.items()
            if entry.get("io")}


def is_registered(def_name: str) -> bool:
    """Return True if ``def_name`` has been registered at runtime."""
    return def_name in _RUNTIME


def clear_runtime() -> None:
    """Drop all runtime registrations (primarily for tests)."""
    global _REGISTRY_VERSION
    _RUNTIME.clear()
    _REGISTRY_VERSION += 1


def _controls_from_compiled(compiled_bytes: bytes, def_name: str) -> dict:
    """Extract ``{control: default}`` from compiled SynthDef bytes.

    Uses the vendored ``synthdef_parser`` (SCgf v2).  Falls back to the
    first synth in the file if ``def_name`` is not found.
    """
    from klotho.utils.playback.supersonic._vendor.synthdef_parser import (
        parse_synthdef,
    )

    parsed = parse_synthdef(bytes(compiled_bytes))
    synths = parsed.get("synths", {})
    synth = synths.get(def_name)
    if synth is None and synths:
        synth = next(iter(synths.values()))
    if synth is None:
        return {}
    return {k: _round_default(v)
            for k, v in synth.get("named_parameters", {}).items()}


def _io_from_compiled(compiled_bytes: bytes, def_name: str):
    """Extract the ``io.json`` record from compiled SynthDef bytes.

    Delegates to ``scripts.regenerate_manifest._io_for_synth`` -- the same
    derivation that built the bundled sidecar -- so a runtime-registered
    def and a bundled one can never disagree about what ``outs`` means.
    Imported lazily: that module imports this one at module scope.

    Returns ``None`` when the bytes cannot be parsed or the named synth is
    not in them.  ``None`` propagates as "no recorded width", which the
    width validators refuse on; inventing a 2 here is exactly the guess
    that would reserve a loudspeaker channel that does not exist.
    """
    from klotho.utils.playback.supersonic._vendor.synthdef_parser import (
        parse_synthdef,
    )
    from klotho.utils.playback.supersonic.scripts.regenerate_manifest import (
        _io_for_synth,
    )

    try:
        parsed = parse_synthdef(bytes(compiled_bytes))
    except Exception:
        return None
    synths = parsed.get("synths", {})
    synth = synths.get(def_name)
    if synth is None and synths:
        synth = next(iter(synths.values()))
    if synth is None:
        return None
    try:
        return _io_for_synth(synth)
    except Exception:
        return None


def register_compiled_file(path, kind: str = None):
    """Register every SynthDef in a compiled ``.scsyndef`` file on disk.

    The parsing and control extraction this does were previously reachable
    only by re-deriving them from ``build_manifest``, which builds the whole
    bundled manifest rather than registering one file.

    Parameters
    ----------
    path : str or pathlib.Path
        The ``.scsyndef`` file to read.
    kind : str, optional
        ``'inst'`` or ``'fx'``. When omitted it is inferred from the parent
        directory name (``instruments`` -> ``'inst'``, ``effects`` -> ``'fx'``).

    Returns
    -------
    str or list of str
        The registered def name, or the list of them when the file holds
        more than one synth.

    Raises
    ------
    ValueError
        If the file holds no SynthDef, or if *kind* resolves to ``'infra'`` --
        infrastructure defs (bus routers, the chain limiter) are Klotho
        internals and are bundled, not registered by callers.
    """
    from pathlib import Path

    from klotho.utils.playback.supersonic._vendor.synthdef_parser import (
        parse_synthdef_file,
    )

    p = Path(path)
    if kind is None:
        kind = _FOLDER_TO_KIND.get(p.parent.name, "inst")
    if kind == "infra":
        raise ValueError(
            f"{p.name} resolves to kind 'infra'. Infrastructure SynthDefs are "
            f"Klotho internals and ship with the package; pass kind='inst' or "
            f"kind='fx' explicitly if you really mean to register this one."
        )

    blob = p.read_bytes()
    synths = parse_synthdef_file(str(p)).get("synths", {})
    if not synths:
        raise ValueError(f"No SynthDef found in {p}")

    names = []
    for synth_name, synth in synths.items():
        controls = {k: _round_default(v)
                    for k, v in synth.get("named_parameters", {}).items()}
        register_compiled(synth_name, blob, controls, kind=kind)
        names.append(synth_name)
    return names[0] if len(names) == 1 else names


def register_synthdef(supriya_synthdef, name: str = None, pfields: dict = None,
                      kind: str = "inst"):
    """Compile + register a Supriya ``SynthDef`` and return an instrument.

    Supriya is imported lazily here so it is never a runtime dependency
    of Klotho itself; only callers that actually author SynthDefs need it
    installed.

    Parameters
    ----------
    supriya_synthdef : supriya.ugens.core.SynthDef
        A built Supriya SynthDef (e.g. from the ``@synthdef`` decorator or
        ``SynthDefBuilder.build()``).
    name : str, optional
        Override the registered def name.  Defaults to
        ``supriya_synthdef.name``.  Note the compiled bytes embed the
        Supriya name, so the browser will register under that name; pass
        ``name`` only when you also built the def with that name.
    pfields : dict, optional
        Extra pfield overrides applied on top of the synth's controls
        when building the :class:`SynthDefInstrument`.
    kind : str, optional
        ``'inst'`` (default) registers an instrument; ``'fx'`` registers
        an insert effect (usable with ``SynthDefFX`` / ``Score.track``
        but rejected by ``set_instrument``).

    Returns
    -------
    SynthDefInstrument
        An instrument whose ``defName`` is the registered name and whose
        pfields are the synth's controls (with ``pfields`` overrides).
        For ``kind='fx'``, returns ``None`` (build a ``SynthDefFX`` with
        the registered name instead).
    """
    from klotho.thetos.instruments.synthdef import SynthDefInstrument

    compiled = supriya_synthdef.compile()
    def_name = name or supriya_synthdef.name
    controls = _controls_from_compiled(compiled, supriya_synthdef.name)
    register_compiled(def_name, compiled, controls, kind=kind)
    if kind == "fx":
        return None
    return SynthDefInstrument.from_manifest(def_name, **(pfields or {}))
