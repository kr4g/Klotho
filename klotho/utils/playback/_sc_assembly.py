import warnings

from klotho.utils.ids import fast_id

from klotho.thetos.instruments.synthdef import SynthDefInstrument
from klotho.thetos.instruments.base import Effect
from klotho.thetos.instruments.base import Kit
from klotho.thetos.instruments._shared import canonical_def_name
from klotho.utils.playback._amplitude import single_voice_amplitude
from klotho.utils.playback._converter_base import (
    _merge_pfields,
    lower_event_ir_to_voice_events,
    freq_to_midi,
    coerce_sc_pfield_values,
)

SC_EVENT_PRIORITY = {'new': 0, 'set': 1, 'release': 2}

# Once-per-process dedupe for the "unknown pfield / unknown SynthDef" FYI
# notes printed during lowering. The engine still plays; these are purely
# informational.
_WARNED_UNKNOWN_PFIELDS: set = set()
_WARNED_UNKNOWN_DEFNAMES: set = set()

# Keys legitimately present in event pfields that are not SynthDef controls
# (synthetic/engine-level), so the unknown-pfield FYI must skip them.
_PFIELD_WARN_EXEMPT = frozenset({'note', 'out', 'gate', 'dur', 'duration'})


def _warn_unknown_pfields(def_name, pfields, manifest):
    """Print a one-line FYI for pfields the target SynthDef does not declare.

    Deduped per ``(defName, key)`` for the life of the process. Infra defs
    (``__``-prefixed) and empty names are skipped. An unknown defName gets
    its own one-time FYI instead of per-key checks.
    """
    if not def_name or def_name.startswith('__'):
        return
    controls = manifest.get(def_name)
    if controls is None:
        if def_name not in _WARNED_UNKNOWN_DEFNAMES:
            _WARNED_UNKNOWN_DEFNAMES.add(def_name)
            print(
                f"Klotho FYI: SynthDef '{def_name}' is not in the manifest; "
                f"its pfields cannot be checked (playback continues)."
            )
        return
    for key in pfields:
        if key in _PFIELD_WARN_EXEMPT or key in controls:
            continue
        tag = (def_name, key)
        if tag in _WARNED_UNKNOWN_PFIELDS:
            continue
        _WARNED_UNKNOWN_PFIELDS.add(tag)
        print(
            f"Klotho FYI: SynthDef '{def_name}' has no control '{key}'; "
            f"the value will be ignored during playback."
        )


# NOTE on ``out``: an instrument's defaults can carry a control named ``out``
# (``kl_saw`` declares one) and it is carried straight into the payload here,
# as it always has been. On any path with a track the scheduler re-points it
# to the track's own bus, so the payload value only takes effect on the bare
# track-less path. Stripping it here is a possible future guard, deliberately
# not built now -- ``out`` stays settable.


def sort_sc_assembly_events(events):
    indexed = list(enumerate(events))
    indexed.sort(
        key=lambda item: (
            item[1].get("start", 0.0),
            SC_EVENT_PRIORITY.get(item[1].get("type"), 3),
            item[0],
        )
    )
    return [event for _, event in indexed]


def _normalize_sc_pfields(pfields):
    normalized = dict(pfields)
    if 'freq' in normalized and 'note' not in normalized:
        freq = normalized['freq']
        normalized['note'] = freq_to_midi(freq) if isinstance(freq, (int, float)) else freq
    if 'amp' not in normalized:
        freq = normalized.get('freq', 440.0)
        normalized['amp'] = single_voice_amplitude(freq) if isinstance(freq, (int, float)) else 0.5
    return normalized


def _resolve_event_synth(instrument, default_synth):
    if isinstance(instrument, str):
        return canonical_def_name(instrument)
    if isinstance(instrument, SynthDefInstrument):
        return canonical_def_name(instrument.defName) or default_synth
    if instrument is not None and hasattr(instrument, 'defName'):
        return canonical_def_name(instrument.defName) or default_synth
    return default_synth


def _resolve_instrument_controls(instrument, def_name, manifest):
    """Resolve the control set and gating for an event's instrument.

    Instrument objects carry their own pfields, which may deliberately
    drop controls (e.g. a sampler built with ``duration=None``). String
    and ``None`` instruments have no pfields, so their controls come from
    the manifest entry for the resolved defName (which includes
    runtime-registered Supriya defs).

    Returns ``(controls, has_gate, from_manifest)``. ``from_manifest``
    marks instruments that contribute no default pfields to the event, so
    any ``duration``/``dur`` already on the event is user-set and must
    win over injection. An unknown defName yields ``({}, True, False)``,
    preserving the legacy no-injection behavior.
    """
    pfields = getattr(instrument, 'pfields', None)
    if pfields is not None:
        return pfields, bool(getattr(instrument, 'has_gate', 'gate' in pfields)), False
    controls = manifest.get(def_name) if def_name else None
    if controls is None:
        return {}, True, False
    return controls, 'gate' in controls, True


def _duration_inject_key(controls, has_gate, from_manifest, event_pfields):
    """Pfield to fill with the event's real duration, or ``None``.

    A synth declaring a control named exactly ``duration`` always gets
    the event duration (e.g. one-shots that self-free via an
    ``Env.linen(0, duration, ...)`` envelope, so their internal envelope
    tracks the rhythmic value). A ``dur`` control gets it only on
    non-gated synths.

    Precedence, as shipped (WL-36, ruled 2026-08-28): the injected slot
    duration WINS over an explicitly authored ``duration`` pfield. The
    auto-fill is the behavior wanted almost all of the time, so authoring
    ``duration`` on a leaf does not override it -- the authored value is
    replaced without warning.

    Two caveats worth knowing before relying on this:

    - It holds for OBJECT instruments. When the instrument is a string,
      ``from_manifest`` is True and the guard below stands down, so an
      authored ``duration`` survives instead.
    - Precedence is NOT uniform across the three lowering paths. Measured
      2026-08-29, correcting an earlier note that grouped paths 2 and 3
      together: the simple-object path (``converters._inst_note``) also
      lets injection win, because ``duration``/``dur`` are reserved
      kwargs consumed as the note length and so never reach its guard;
      only the Score path lets an authored value win. The split is
      objects-inject / string-and-Score-defer, and
      ``docs/architecture/07_PLAYBACK.md`` carries the full table.
    - The escape hatch, if you need an authored value to survive today,
      is a control not named literally ``duration``/``dur``.

    The intended long-term answer is duration *scaling* expressed at the
    TemporalUnit/CompositionalUnit level rather than a precedence fight
    down here. Until then, treat this function as the single place that
    decides, and do not add a per-leaf warning: the canonical corpus
    idiom ``set_pfields(duration=lambda c: c.real_duration)`` authors a
    value equal to the slot duration on every leaf, so a naive
    conflict warning would fire on material that is entirely correct.
    """
    if 'duration' in controls:
        key = 'duration'
    elif (not has_gate) and 'dur' in controls:
        key = 'dur'
    else:
        return None
    if from_manifest and key in event_pfields:
        return None
    return key


# --- Tie lowering (07_TIES_CHARTER.md sect3-6) --------------------------
#
# The event surface (TemporalUnit/CompositionalUnit iteration) already
# yields one merged event per tie group, anchored at the head with the
# duration summed upstream of voice expansion -- so `dur`, the injected
# duration pfield, and the runtime gate-off all read the same number by
# construction. What lowering adds is the precondition (sect5), the
# divergence test (sect4), and the uniform failure doctrine (sect6): a
# group that cannot legally join is downgraded to per-leaf attacks with
# ONE warning naming why. Never silent, never a hard refusal.

# Keys excluded from the divergence comparison beyond envelope-covered
# ones: the literal duration mirrors. The canonical corpus idiom
# ``set_pfields(duration=lambda c: c.real_duration)`` authors each leaf's
# slot duration, which differs across group members by construction; the
# merge recomputes the slot and the head's value governs what ships
# (charter sect4: the head's effective values are the event's values).
_TIE_DIVERGENCE_EXEMPT = frozenset({'duration', 'dur'})


def _describe_tie_instrument(inst):
    if inst is None:
        return 'UNBOUND'
    if isinstance(inst, str):
        return repr(inst)
    if isinstance(inst, int):
        return f'synth id {inst}'
    name = getattr(inst, 'defName', None)
    return f'{type(inst).__name__}({name!r})' if name else type(inst).__name__


def _tie_instruments_join(a, b):
    """Whether two RESOLVED instruments count as the same instrument for a
    tie join (charter sect5): compared by kind -- None never joins a bound
    instrument (UNBOUND is its own kind, never silently the default
    synth); strings by canonical def name; int synth ids by value;
    Instrument/Kit instances by ``a is b``, else ``a == b`` AND equal
    ``defName`` (bare ``==`` is defName-blind -- measured)."""
    if a is b:
        return True
    if a is None or b is None:
        return False
    if isinstance(a, str) or isinstance(b, str):
        return (isinstance(a, str) and isinstance(b, str)
                and canonical_def_name(a) == canonical_def_name(b))
    if isinstance(a, int) or isinstance(b, int):
        return isinstance(a, int) and isinstance(b, int) and a == b
    try:
        equal = bool(a == b)
    except Exception:
        equal = False
    return equal and getattr(a, 'defName', None) == getattr(b, 'defName', None)


def _control_envelope_cover(obj):
    """``{leaf_id: set(pfield keys)}`` covered by control-envelope
    descriptors -- exempt from the divergence test (charter sect4: control
    envelopes ride through via the node map). Pure bake-mode envelopes
    leave no descriptor (one-shot writes), so their per-leaf values are
    indistinguishable from authorship and fall under the general
    divergence rule instead -- loudly, with the key named."""
    cover = {}
    resolver = getattr(obj, 'resolved_control_envelopes', None)
    if resolver is None:
        return cover
    for entry in resolver():
        for n in entry['target_nodes']:
            cover.setdefault(n, set()).update(entry['pfields'])
    return cover


def _tie_voice_count(pfields):
    return max((len(v) for v in pfields.values()
                if isinstance(v, tuple) and v), default=1)


def _tie_join_reason(obj, members, env_cover):
    """``None`` when the group may join as one event; else the reason it
    fails (charter sect4-5). ``members`` are per-leaf IR events, head
    first, built from the same effective context as the lowering."""
    head = members[0]
    head_inst = obj.get_instrument(head.node_id)
    if isinstance(head_inst, Effect):
        return ("the instrument is an Effect -- it emits sets on a "
                "persistent node; there is no attack to tie")
    head_group = head.get_mfield('group')
    head_speaker = head.get_mfield('speaker')
    head_pf = head.pfields
    head_voices = _tie_voice_count(head_pf)
    kit_selector = head_inst.selector if isinstance(head_inst, Kit) else None
    for m in members[1:]:
        inst = obj.get_instrument(m.node_id)
        if isinstance(inst, Effect):
            return ("a continuation's instrument is an Effect -- there is "
                    "no attack to tie")
        if not _tie_instruments_join(head_inst, inst):
            return (f"instrument mismatch "
                    f"({_describe_tie_instrument(head_inst)} vs "
                    f"{_describe_tie_instrument(inst)})")
        m_pf = m.pfields
        if kit_selector is not None:
            # concretized member key off the event IR, never the authored
            # selector -- a rotating family makes consecutive leaves
            # differ BY CONSTRUCTION, so the failure here is truthful
            if head_pf.get(kit_selector) != m_pf.get(kit_selector):
                return (f"kit voice mismatch "
                        f"({head_pf.get(kit_selector)!r} vs "
                        f"{m_pf.get(kit_selector)!r})")
        m_group = m.get_mfield('group')
        if m_group != head_group:
            # group is track routing: a cross-group tie would silently
            # move a note between tracks mid-sound
            return f"group mismatch ({head_group!r} vs {m_group!r})"
        m_speaker = m.get_mfield('speaker')
        if m_speaker != head_speaker:
            # speaker is lane routing, one level finer than group, and a
            # tie lowers to ONE synth: joining these would play the whole
            # tie out of the head's loudspeaker and say nothing about the
            # speaker the continuation asked for. Separate attacks are the
            # honest rendering -- the sound really does move, at the point
            # the composer wrote the move.
            return f"speaker mismatch ({head_speaker!r} vs {m_speaker!r})"
        m_voices = _tie_voice_count(m_pf)
        if m_voices != head_voices:
            return f"voice-count mismatch ({head_voices} vs {m_voices})"
        exempt = (_TIE_DIVERGENCE_EXEMPT
                  | env_cover.get(head.node_id, set())
                  | env_cover.get(m.node_id, set()))
        for key in set(head_pf) | set(m_pf):
            if key in exempt:
                continue
            if head_pf.get(key) != m_pf.get(key):
                return (f"effective-value divergence on '{key}' "
                        f"({head_pf.get(key)!r} vs {m_pf.get(key)!r})")
    return None


def _warn_tie_failure(group_nodes, reason):
    warnings.warn(
        f"tie group at leaves {tuple(group_nodes)} cannot join: {reason}; "
        f"rendering as separate attacks",
        UserWarning, stacklevel=3,
    )


def _warn_dangling_tie(head_node):
    warnings.warn(
        f"leading tie at leaf {head_node} has no predecessor here; "
        f"rendering as an attack",
        UserWarning, stacklevel=3,
    )


def _attach_poly_meta(event_record, voice_event):
    event_record["_polyGroupId"] = voice_event["poly_group_id"]
    event_record["_logicalStepId"] = voice_event["logical_step_id"]
    event_record["_polyVoiceIndex"] = voice_event["poly_voice_index"]
    event_record["_polyVoiceCount"] = voice_event["poly_voice_count"]
    event_record["_polyLeader"] = voice_event["poly_is_leader"]
    event_record["_animate"] = voice_event["animate"]
    if voice_event["step_index"] is not None:
        event_record["_stepIndex"] = voice_event["step_index"]
    return event_record


def _is_insert_instrument(instrument):
    return isinstance(instrument, Effect)


#: Pfields whose AUTHORSHIP a downstream rule needs to know.  The payload
#: cannot say it: an instrument's default and an authored value of the same
#: number are the same key in the same dict (the AUD-49 problem, one field
#: over).  So lowering, the only layer that knows, records it on request --
#: in a side table, never in the payload, which keeps every non-spatial
#: payload byte-identical.  ``pan`` is here for the point-source rule in
#: ``converters._apply_spatial_routing``.
_PROVENANCE_KEYS = frozenset({'pan'})


def lower_compositional_ir_to_sc_assembly(
    obj,
    extra_pfields=None,
    animation=False,
    use_absolute_time=False,
    default_synth='kl_tri',
    normalize_sc_pfields=True,
    sort_output=True,
    return_node_map=False,
    stamp_nodes=False,
    include_ungated_release=None,  # deprecated no-op; lifecycle-release emission moved to schedulers
    provenance=None,
):
    """Lower a UC's compositional IR to the SC assembly event list.

    ``provenance``, when a dict is given, is filled with
    ``id(event_dict) -> frozenset(keys)`` for every ``new``/``set`` event
    emitted from a leaf: the subset of :data:`_PROVENANCE_KEYS` present in
    that event's pfields that the composer AUTHORED on the node (an
    override at the node or an ancestor, an envelope bake, a Bind) rather
    than inherited from the instrument's defaults.  Keyed by identity
    because the dicts flow unchanged to the converter; nothing is added to
    the event itself.
    """
    events = []

    def _note_provenance(evdict, ir_event):
        if provenance is None:
            return
        pfields = evdict.get("pfields") or {}
        getter = getattr(ir_event, 'get_pfield', None)
        if getter is None:
            provenance[id(evdict)] = frozenset()
            return
        provenance[id(evdict)] = frozenset(
            k for k in pfields
            if k in _PROVENANCE_KEYS and getter(k) is not None)
    node_to_event_ids = {}
    uid_first_start: dict = {}
    last_event_index_by_uid: dict = {}
    leaf_nodes = obj._rt.leaf_nodes if animation else None
    node_to_step = ({nid: idx for idx, nid in enumerate(leaf_nodes)} if animation else None)
    events_iterable = tuple(obj)
    slur_end_events = {}
    sustain_param_cache = {}

    # Tie resolution (charter sect4-6): the surface merged every group
    # structurally; lowering is where the instrument facts live, so the
    # precondition and divergence test run here. A failing group is
    # downgraded to per-leaf attacks with one warning naming why; a
    # dangling leading tie (no predecessor in this unit) warns and
    # attacks. tie_continuations maps a surviving merged event (by
    # identity) to its continuation nodes for node-map registration and
    # animation step reservation.
    tie_continuations = {}
    # Hand-built IR (fakes, loose Events) has no tie_group attribute and
    # possibly no real rhythm tree behind obj._rt -- events without the
    # attribute are passed through untouched.
    _needs_tie_pass = False
    for ev in events_iterable:
        g = getattr(ev, 'tie_group', None)
        if g is None:
            continue
        if len(g) > 1 or (not ev.is_rest and obj._rt[g[0]].get('tied', False)):
            _needs_tie_pass = True
            break
    if _needs_tie_pass:
        ctx = obj._event_context()
        env_cover = _control_envelope_cover(obj)
        resolved = []
        for ev in events_iterable:
            group_nodes = getattr(ev, 'tie_group', None)
            if group_nodes is None:
                resolved.append(ev)
                continue
            if not ev.is_rest and obj._rt[group_nodes[0]].get('tied', False):
                _warn_dangling_tie(group_nodes[0])
            if len(group_nodes) < 2:
                resolved.append(ev)
                continue
            members = [obj._make_event(n, ctx) for n in group_nodes]
            reason = _tie_join_reason(obj, members, env_cover)
            if reason is None:
                resolved.append(ev)
                tie_continuations[id(ev)] = group_nodes[1:]
            else:
                _warn_tie_failure(group_nodes, reason)
                resolved.extend(members)
        events_iterable = tuple(resolved)

    if extra_pfields:
        extra_pfields = coerce_sc_pfield_values(extra_pfields)

    from klotho.thetos.instruments._shared import load_ss_manifest
    manifest = load_ss_manifest()

    def _record(node_id, uid, synth_start):
        if uid not in uid_first_start:
            uid_first_start[uid] = synth_start
        node_to_event_ids.setdefault(node_id, []).append((uid, uid_first_start[uid]))

    def _track_event(uid):
        last_event_index_by_uid[uid] = len(events) - 1

    def _mark_terminal(uid):
        # NEW-43: the old ``terminal_time`` branch rewrote ev["dur"]
        # without touching the injected duration pfield, so any caller
        # shipped a synth whose gate-off and internal envelope disagreed.
        # It was dead (the only call site passed None) and the ties
        # charter forbids resurrecting it (sect3) -- removed.
        idx = last_event_index_by_uid.get(uid)
        if idx is None:
            return
        events[idx]["releaseAfter"] = True

    # Slur pre-pass: index slur-end events and find each group's maximum
    # voice count (any tuple pfield makes an event multi-voice). Every
    # event in a slur group is expanded to that maximum — duplicating
    # voices where needed — so the voice count never changes mid-slur.
    slur_max_voices: dict = {}
    for event in events_iterable:
        if event.is_rest:
            continue
        slur_id = event.get_mfield('_slur_id')
        if slur_id is None:
            continue
        if event.get_mfield('_slur_end', 0):
            slur_end_events[slur_id] = event
        natural = max((len(v) for v in event.pfields.values()
                       if isinstance(v, tuple) and v), default=1)
        if natural > slur_max_voices.get(slur_id, 0):
            slur_max_voices[slur_id] = natural

    time_offset = 0.0
    if animation and not use_absolute_time:
        time_offset = min((ev.start for ev in events_iterable), default=0.0)

    slur_voice_uids: dict = {}
    # Group (track routing) of the synth each slur uid was created in. A
    # continuation "set" cannot move the synth, so it must carry the same
    # group as its head "new" — otherwise downstream stamping (e.g.
    # _lower_score_uc) defaults it and the scheduler re-points the out
    # bus off-track mid-slur.
    slur_uid_groups: dict = {}
    # Speaker (lane routing within the track's bus) of the synth each slur
    # uid was created in. Same reason as ``slur_uid_groups`` one line up,
    # one level finer: a continuation cannot move the synth, so it cannot
    # move which loudspeaker the synth is coming out of either, and it has
    # to carry the head's speaker so the stamping downstream agrees.
    #
    # The Score converter re-derives the same answer from its own head map,
    # so on THAT path this is belt and braces. It is not redundant for the
    # other consumers of this format -- animation, ``Score.write``, a native
    # SC scheduler -- which never run that pass, and for them this is the
    # only place a continuation's lane is stated at all. Pinned directly at
    # this layer by ``test_spatial_lowering``, because a payload-level test
    # cannot see the difference.
    slur_uid_speakers: dict = {}
    # The head's synth is the slur's ONLY synth: a continuation lowers to a
    # `set` on the head's node id and carries no `defName` at all. So an
    # instrument assigned to a mid-slur note is silently ignored and its
    # controls are pushed onto the head's synth instead. These two maps let
    # that be said out loud once per slur rather than never (NEW-41).
    slur_uid_defnames: dict = {}
    slur_instrument_warned: set = set()

    for event in events_iterable:
        step_idx = node_to_step.get(event.node_id, None) if animation else None
        if event.is_rest:
            if animation:
                rest = {
                    "type": "new",
                    "id": fast_id(),
                    "defName": "__rest__",
                    "start": event.start - time_offset,
                    "pfields": {},
                }
                if step_idx is not None:
                    rest["_stepIndex"] = step_idx
                events.append(rest)
            continue

        instrument = obj.get_instrument(event.node_id)

        if _is_insert_instrument(instrument):
            voice_events = lower_event_ir_to_voice_events(event, step_index=step_idx)
            for voice_event in voice_events:
                voice_start = voice_event["start"] - time_offset if animation else voice_event["start"]
                # No 'group' strip here any more: routing is an MFIELD and
                # pfields no longer share its storage, so a key named
                # 'group' in this dict is a synth control the composer
                # asked for. See ``mfield_storage_key``.
                voice_pfields = dict(voice_event["pfields"])
                voice_pfields = coerce_sc_pfield_values(voice_pfields)
                _warn_unknown_pfields(
                    getattr(instrument, 'defName', None), voice_pfields, manifest
                )
                if normalize_sc_pfields:
                    voice_pfields = _normalize_sc_pfields(voice_pfields)
                merged_pfields = _merge_pfields(voice_pfields, extra_pfields)
                set_event = {
                    "type": "set",
                    "id": instrument.uid,
                    "start": voice_start,
                    "pfields": merged_pfields,
                }
                events.append(_attach_poly_meta(set_event, voice_event))
                _note_provenance(set_event, event)
                _record(event.node_id, instrument.uid, 0.0)
            continue

        resolved_instrument = instrument
        kit_tuple_selector = False
        if isinstance(instrument, Kit):
            # Raw tree value (may still be a family name — the IR's
            # pfields carry the concretized member key instead), used
            # only for preliminary def/controls; per-voice resolution
            # below is authoritative. Peek so rotation state (owned by
            # the loose-Event path) is never stepped from here.
            selector_val = event.get_pfield(instrument.selector)
            kit_tuple_selector = isinstance(selector_val, tuple)
            resolved_instrument = instrument._resolve(selector_val, advance=False)

        def_name = _resolve_event_synth(resolved_instrument, default_synth)
        controls, has_gate, controls_from_manifest = _resolve_instrument_controls(
            resolved_instrument, def_name, manifest
        )
        group = event.get_mfield('group')
        # Routing, one level finer than ``group``: which loudspeaker LANE
        # of the track's bus this voice writes to. Stamped exactly the way
        # ``group`` is -- only when set, so a non-spatial score's payload
        # is byte-identical to what it was before this field existed. The
        # label is validated against the track's declared array later, in
        # the converter, which is the layer that knows what tracks exist.
        speaker = event.get_mfield('speaker')
        is_slur_start = event.get_mfield('_slur_start', 0)
        is_slur_end = event.get_mfield('_slur_end', 0)
        slur_id = event.get_mfield('_slur_id')
        voice_events = lower_event_ir_to_voice_events(
            event, step_index=step_idx,
            voice_count=slur_max_voices.get(slur_id) if slur_id is not None else None)

        if slur_id is not None and not is_slur_start:
            base_start = float(event.start)
            base_end = base_start + abs(float(event.duration))
            for ve in voice_events:
                ve["start"] = base_start
                ve["end"] = base_end

        _kit_selector = instrument.selector if isinstance(instrument, Kit) else None
        active_uids = slur_voice_uids.setdefault(slur_id, []) if slur_id is not None else None

        for voice_event in voice_events:
            voice_start = voice_event["start"] - time_offset if animation else voice_event["start"]
            voice_end = voice_event["end"] - time_offset if animation else voice_event["end"]
            voice_dur = max(0.0, voice_end - voice_start)
            voice_index = voice_event["poly_voice_index"]

            # A tuple selector expands per voice, so Kit members (and hence
            # defName/gating) must be re-resolved from the voice's own
            # selector value, not once per event.
            voice_resolved = resolved_instrument
            voice_def_name = def_name
            voice_controls = controls
            voice_has_gate = has_gate
            voice_from_manifest = controls_from_manifest
            if _kit_selector is not None:
                voice_sel = voice_event["pfields"].get(_kit_selector)
                if not isinstance(voice_sel, tuple):
                    voice_resolved = instrument._resolve(voice_sel)
                    voice_def_name = _resolve_event_synth(voice_resolved, default_synth)
                    voice_controls, voice_has_gate, voice_from_manifest = (
                        _resolve_instrument_controls(voice_resolved, voice_def_name, manifest)
                    )

            # The kit SELECTOR is dropped -- it chose the member, it is not
            # a control. 'group' used to be dropped beside it because the
            # routing mfield shared pfield storage and leaked in here; the
            # namespaces are separate now, so a 'group' key at this point
            # is a real synth control.
            voice_pfields = {
                k: v for k, v in voice_event["pfields"].items()
                if k != _kit_selector
            }

            # A tuple selector merges defaults across members whose key
            # sets may differ; keep only what THIS voice's member (or the
            # engine) understands so e.g. a gated member's `gate` never
            # leaks onto a one-shot sampler voice.
            if kit_tuple_selector and voice_resolved is not None:
                member_keys = set(voice_controls.keys())
                voice_pfields = {
                    k: v for k, v in voice_pfields.items()
                    if k in member_keys or k in ('note', 'out')
                }

            # AUD-49. Some pfields below are filled from the TIMELINE (a slur's
            # span, a tie's span, the note's own slot length) while sitting
            # under names that otherwise hold authored timbral constants. By
            # the time ``Score.write(time_scale=k)`` sees the payload the
            # provenance is gone -- one file can carry an injected
            # ``releaseTime`` of 3.0 on a slur head and an authored 0.3 on the
            # very next note of the same instrument. So lowering, which is the
            # only place that knows, records which keys it filled.
            injected_sustain_param = None

            if not voice_has_gate:
                instrument_id = id(voice_resolved) if voice_resolved is not None else None
                sustain_param = sustain_param_cache.get(instrument_id)
                if instrument_id is not None and instrument_id not in sustain_param_cache:
                    sustain_param = None
                    lower_to_key = {k.lower(): k for k in voice_controls.keys()}
                    for param in ('sustaintime', 'releasetime'):
                        if param in lower_to_key:
                            sustain_param = lower_to_key[param]
                            break
                    sustain_param_cache[instrument_id] = sustain_param
                if sustain_param and is_slur_start:
                    end_event = slur_end_events.get(slur_id)
                    if end_event is not None:
                        voice_pfields[sustain_param] = end_event.end - voice_event["start"]
                        injected_sustain_param = sustain_param
                elif sustain_param and slur_id is None and id(event) in tie_continuations:
                    # charter sect3: an ungated instrument's sustain control
                    # gets the summed tie span -- the tie extends the SLOT;
                    # a one-shot sample still sounds only as long as the
                    # sample sounds
                    voice_pfields[sustain_param] = voice_dur
                    injected_sustain_param = sustain_param

            voice_pfields = coerce_sc_pfield_values(voice_pfields)
            _warn_unknown_pfields(voice_def_name, voice_pfields, manifest)

            if normalize_sc_pfields:
                voice_pfields = _normalize_sc_pfields(voice_pfields)

            merged_pfields = _merge_pfields(voice_pfields, extra_pfields)

            inject_key = _duration_inject_key(
                voice_controls, voice_has_gate, voice_from_manifest, voice_pfields
            )
            if inject_key is not None:
                merged_pfields = dict(merged_pfields)
                merged_pfields[inject_key] = voice_dur

            # The completed tag for this voice. ``dict.fromkeys`` dedupes while
            # keeping order: a key named twice would be scaled twice.
            timeline_tag = None
            if injected_sustain_param is not None or inject_key is not None:
                timeline_tag = list(dict.fromkeys(
                    k for k in (injected_sustain_param, inject_key)
                    if k is not None
                ))

            if is_slur_start:
                slur_uid = fast_id()
                new_event = {
                    "type": "new",
                    "id": slur_uid,
                    "defName": voice_def_name,
                    "start": voice_start,
                    "dur": voice_dur,
                    "releaseAfter": False,
                    "pfields": merged_pfields,
                }
                if group is not None:
                    new_event["group"] = group
                    slur_uid_groups[slur_uid] = group
                if speaker is not None:
                    new_event["speaker"] = speaker
                    slur_uid_speakers[slur_uid] = speaker
                slur_uid_defnames[slur_uid] = voice_def_name
                if timeline_tag:
                    new_event["_timelinePfields"] = timeline_tag
                events.append(_attach_poly_meta(new_event, voice_event))
                _note_provenance(new_event, event)
                _track_event(slur_uid)
                while len(active_uids) <= voice_index:
                    active_uids.append(None)
                active_uids[voice_index] = slur_uid
                _record(event.node_id, slur_uid, voice_start)
                continue

            if slur_id is not None:
                if voice_index < len(active_uids) and active_uids[voice_index] is not None:
                    target_uid = active_uids[voice_index]
                    head_def_name = slur_uid_defnames.get(target_uid)
                    if (head_def_name is not None
                            and voice_def_name != head_def_name
                            and target_uid not in slur_instrument_warned):
                        slur_instrument_warned.add(target_uid)
                        warnings.warn(
                            f"Instrument change inside a slur is ignored: "
                            f"{voice_def_name!r} on a slurred note sounds as "
                            f"{head_def_name!r}, because a slur lowers to one "
                            f"synth held from its head. Its controls are set "
                            f"on that synth instead. Break the slur at the "
                            f"change, or set the instrument on the slur's "
                            f"first note.",
                            RuntimeWarning, stacklevel=3
                        )
                    set_event = {
                        "type": "set",
                        "id": target_uid,
                        "start": voice_start,
                        "dur": voice_dur,
                        "releaseAfter": False,
                        "pfields": merged_pfields,
                    }
                    head_group = slur_uid_groups.get(target_uid)
                    if head_group is not None:
                        set_event["group"] = head_group
                    head_speaker = slur_uid_speakers.get(target_uid)
                    if head_speaker is not None:
                        set_event["speaker"] = head_speaker
                    if timeline_tag:
                        set_event["_timelinePfields"] = timeline_tag
                    events.append(_attach_poly_meta(set_event, voice_event))
                    _note_provenance(set_event, event)
                    _track_event(target_uid)
                    _record(event.node_id, target_uid, voice_start)
                else:
                    # Defensive only: uniform expansion pins every slur
                    # event to the group's max voice count, so mid-slur
                    # voices cannot appear through normal lowering. Kept
                    # for hand-built IR that bypasses the pre-pass.
                    slur_uid = fast_id()
                    new_event = {
                        "type": "new",
                        "id": slur_uid,
                        "defName": voice_def_name,
                        "start": voice_start,
                        "dur": voice_dur,
                        "releaseAfter": False,
                        "pfields": merged_pfields,
                    }
                    if group is not None:
                        new_event["group"] = group
                        slur_uid_groups[slur_uid] = group
                    if timeline_tag:
                        new_event["_timelinePfields"] = timeline_tag
                    events.append(_attach_poly_meta(new_event, voice_event))
                    _note_provenance(new_event, event)
                    _track_event(slur_uid)
                    while len(active_uids) <= voice_index:
                        active_uids.append(None)
                    active_uids[voice_index] = slur_uid
                    _record(event.node_id, slur_uid, voice_start)
                continue

            # Non-slur leaf: terminal immediately.
            uid = fast_id()
            new_event = {
                "type": "new",
                "id": uid,
                "defName": voice_def_name,
                "start": voice_start,
                "dur": voice_dur,
                "releaseAfter": True,
                "pfields": merged_pfields,
            }
            if group is not None:
                new_event["group"] = group
            if speaker is not None:
                new_event["speaker"] = speaker
            if timeline_tag:
                new_event["_timelinePfields"] = timeline_tag
            events.append(_attach_poly_meta(new_event, voice_event))
            _note_provenance(new_event, event)
            _track_event(uid)
            _record(event.node_id, uid, voice_start)

        # Tied-group bookkeeping (charter sect3/sect11): every continuation
        # node registers in the node map against the head's uids at the
        # head's start -- exactly as slur continuations do -- or control
        # envelopes anchored on continuation nodes are dropped without
        # warning. Under animation, each continuation also reserves its
        # step index with a marker the way rests do, or every plot
        # downstream of a tie shifts by one.
        _conts = tie_continuations.get(id(event))
        if _conts:
            head_entries = list(node_to_event_ids.get(event.node_id, ()))
            for uid, _ in head_entries:
                for cn in _conts:
                    _record(cn, uid, uid_first_start[uid])
            if animation:
                for cn in _conts:
                    marker = {
                        "type": "new",
                        "id": fast_id(),
                        "defName": "__rest__",
                        "start": obj.nodes[cn].start - time_offset,
                        "pfields": {},
                    }
                    cstep = node_to_step.get(cn)
                    if cstep is not None:
                        marker["_stepIndex"] = cstep
                    events.append(marker)

        # End-of-slur: the most recent event for each still-active uid is the
        # terminal one. Mark releaseAfter=true; dur already reflects this leaf.
        if slur_id is not None and is_slur_end:
            for vi, uid in enumerate(active_uids or []):
                if uid is None:
                    continue
                _mark_terminal(uid)
            if slur_id in slur_voice_uids:
                del slur_voice_uids[slur_id]

    if stamp_nodes:
        # Done here rather than at each emission site: the node map is already
        # built, so one pass over it stamps every event the same way, whatever
        # path emitted it (plain leaf, slur voice, poly voice). First
        # registration wins (setdefault): heads register before their slur/tie
        # continuations, so a shared uid stamps the HEAD's node id (charter
        # sect11) -- the old last-write-wins dict comprehension stamped the
        # LAST continuation's node instead.
        node_of_event = {}
        for node, entries in node_to_event_ids.items():
            for event_id, _ in entries:
                node_of_event.setdefault(event_id, node)
        for event in events:
            node = node_of_event.get(event.get("id"))
            if node is None:
                continue
            event["_nodeId"] = node
            metric_onset = obj._rt[node].get("metric_onset")
            if metric_onset is not None:
                event["_metricOnset"] = [metric_onset.numerator,
                                         metric_onset.denominator]

    result = sort_sc_assembly_events(events) if sort_output else events
    if return_node_map:
        return result, node_to_event_ids
    return result


def node_event_map(obj, **kwargs):
    """Map each node of *obj* to the events it lowered into.

    Lowering has always built this map -- ``return_node_map=True`` -- but only
    as a second return value of a private function, so joining a rendered
    event back to the node that produced it meant reaching into an underscore
    module and re-deriving the call. This is the public verb.

    Parameters
    ----------
    obj : CompositionalUnit or TemporalUnit
        The object to lower. Nothing is played or scheduled; the lowering
        runs only to build the map.
    **kwargs
        Forwarded to the lowering (``animation``, ``use_absolute_time``,
        ``default_synth``, ...). Defaults match ordinary playback lowering.
        Pass ``stamp_nodes=True`` to the lowering instead when you want the
        ids written onto the events themselves rather than returned as a
        map -- see :func:`lower_compositional_ir_to_sc_assembly`.

    Returns
    -------
    dict
        ``{node_id: [(event_id, start_seconds, metric_onset), ...]}``. A node
        maps to more than one event when it expands to several voices (a
        chord) and to none when it is a rest. ``metric_onset`` is the node's
        exact onset as a ``Fraction`` of a whole note, or None if the node
        carries none -- the float ``start_seconds`` is a tempo-dependent
        rendering of it and is not exact.

    Notes
    -----
    Event ids are stable only within the lowering that produced them: they
    come from a process-local counter, so they are not a durable identity
    across runs or processes. Join through the node id, which is.

    Examples
    --------
    >>> mapping = node_event_map(uc)              # doctest: +SKIP
    >>> mapping[uc.leaves[0].id]                  # doctest: +SKIP
    [('a1b2c3d400000001', 0.0, Fraction(0, 1))]
    """
    kwargs.setdefault('normalize_sc_pfields', True)
    kwargs.setdefault('sort_output', True)
    _, node_to_event_ids = lower_compositional_ir_to_sc_assembly(
        obj, return_node_map=True, **kwargs
    )
    rt = obj._rt
    mapping = {}
    for node, entries in node_to_event_ids.items():
        metric_onset = rt[node].get('metric_onset') if node in rt else None
        mapping[node] = [(event_id, start, metric_onset)
                         for event_id, start in entries]
    return mapping
