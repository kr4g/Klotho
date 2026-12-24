"""Validate SC/SuperSonic event lists before they reach the browser scheduler.

Raises ``AssemblyValidationError`` on the first structural violation.
Call ``validate_sc_events`` on any event list destined for the SuperSonic
engine (audio-only or animation).  Call ``validate_sc_meta`` on Score meta
dicts.
"""


class AssemblyValidationError(Exception):
    pass


_VALID_EVENT_TYPES = frozenset({'new', 'set', 'release'})
# Engine meta-fields that must never appear as synth controls. ``group``
# was here until pfields and mfields were given separate storage: it could
# only reach a pfields dict by leaking out of the shared node-data dict,
# which is no longer possible. It is now a legal control name -- one a
# composer may deliberately declare on a SynthDef -- so refusing it would
# reject legitimate audio instead of catching a leak.
_FORBIDDEN_PFIELD_KEYS = frozenset({'_slur_id', '_slur_start', '_slur_end'})


def _is_buf_key(key):
    """``buf`` / ``buf2`` / ``bufnum`` etc. -- pfields that may carry a
    symbolic sample name (resolved to a numeric bufnum in the browser
    scheduler)."""
    return key.startswith('buf')


def _err(idx, msg):
    raise AssemblyValidationError(f"SC event [{idx}]: {msg}")


def _check_pfields(idx, pfields, label="pfields"):
    if not isinstance(pfields, dict):
        _err(idx, f"{label} must be a dict, got {type(pfields).__name__}")
    for k, v in pfields.items():
        if not isinstance(k, str):
            _err(idx, f"{label} key must be str, got {type(k).__name__}")
        if k in _FORBIDDEN_PFIELD_KEYS:
            _err(idx, f"forbidden key '{k}' leaked into {label}")
        if isinstance(v, str) and _is_buf_key(k):
            if not v:
                _err(idx, f"{label}['{k}'] sample name must be non-empty")
            continue
        if not isinstance(v, (int, float)):
            hint = ""
            if isinstance(v, list):
                hint = (
                    " (a list is not a valid pfield value: use a tuple for a "
                    "chord/poly value, or Pattern([...]) to cycle values "
                    "across nodes)"
                )
            _err(idx, f"{label}['{k}'] must be numeric, got {type(v).__name__}={v!r}{hint}")


def _check_optional_dur_release_after(idx, ev):
    if 'dur' in ev:
        dur = ev['dur']
        if dur is None:
            pass
        elif not isinstance(dur, (int, float)):
            _err(idx, f"'dur' must be numeric or null, got {type(dur).__name__}")
        elif dur < 0:
            _err(idx, f"'dur' must be >= 0, got {dur}")
    if 'releaseAfter' in ev:
        ra = ev['releaseAfter']
        if not isinstance(ra, bool):
            _err(idx, f"'releaseAfter' must be a bool, got {type(ra).__name__}")


def validate_sc_events(events, animation=False):
    """Validate a list of SC assembly events.

    Parameters
    ----------
    events : list[dict]
        The event list to validate.
    animation : bool
        If True, ``_stepIndex`` is expected on every non-rest ``new`` event.

    Raises
    ------
    AssemblyValidationError
        On the first invalid event.
    """
    if not isinstance(events, list):
        raise AssemblyValidationError(f"Expected list of events, got {type(events).__name__}")

    new_ids = set()
    for i, ev in enumerate(events):
        if not isinstance(ev, dict):
            _err(i, f"expected dict, got {type(ev).__name__}")

        etype = ev.get('type')
        if etype not in _VALID_EVENT_TYPES:
            _err(i, f"unknown type '{etype}'")

        eid = ev.get('id')
        if not isinstance(eid, str) or not eid:
            _err(i, f"'id' must be a non-empty str, got {eid!r}")

        start = ev.get('start')
        if not isinstance(start, (int, float)):
            _err(i, f"'start' must be numeric, got {type(start).__name__}")
        if start < 0:
            _err(i, f"'start' must be >= 0, got {start}")

        if etype == 'new':
            defName = ev.get('defName')
            if not isinstance(defName, str) or not defName:
                _err(i, f"'defName' must be a non-empty str, got {defName!r}")
            if 'pfields' not in ev:
                _err(i, "'new' event missing 'pfields'")
            if defName != '__rest__':
                _check_pfields(i, ev['pfields'])
                if 'dur' not in ev:
                    _err(i, "'new' event missing 'dur'")
            _check_optional_dur_release_after(i, ev)
            new_ids.add(eid)
            if animation and defName != '__rest__':
                if '_stepIndex' not in ev and ev.get('_stepIndex') is None:
                    pass

        elif etype == 'set':
            if 'pfields' not in ev:
                _err(i, "'set' event missing 'pfields'")
            _check_optional_dur_release_after(i, ev)

        elif etype == 'release':
            if eid not in new_ids:
                _err(i, f"release for id '{eid[:16]}...' with no preceding 'new'")


def validate_sc_meta(meta):
    """Validate a Score meta dict.

    Parameters
    ----------
    meta : dict
        The meta dict from ``Score._build_meta()``.

    Raises
    ------
    AssemblyValidationError
        On the first invalid field.
    """
    if not isinstance(meta, dict):
        raise AssemblyValidationError(f"meta must be a dict, got {type(meta).__name__}")

    groups = meta.get('groups')
    if groups is not None:
        if not isinstance(groups, list):
            raise AssemblyValidationError(f"meta.groups must be a list, got {type(groups).__name__}")
        for g in groups:
            if not isinstance(g, str):
                raise AssemblyValidationError(f"meta.groups entry must be str, got {type(g).__name__}")

    inserts = meta.get('inserts')
    if inserts is not None:
        if not isinstance(inserts, dict):
            raise AssemblyValidationError(f"meta.inserts must be a dict, got {type(inserts).__name__}")
        for track_name, chain in inserts.items():
            if not isinstance(chain, list):
                raise AssemblyValidationError(f"meta.inserts['{track_name}'] must be a list")
            _check_chain(chain, f"meta.inserts['{track_name}']")


def _check_chain(chain, where):
    for j, spec in enumerate(chain):
        at = f"{where}[{j}]"
        if not isinstance(spec, dict):
            raise AssemblyValidationError(f"{at} must be a dict")
        if 'parallel' in spec:
            branches = spec.get('branches')
            if not isinstance(branches, list) or not branches:
                raise AssemblyValidationError(f"{at} has no branches")
            for k, branch in enumerate(branches):
                _check_chain(branch.get('chain') or (), f"{at}.branches[{k}]")
            continue
        for required in ('uid', 'defName', 'args'):
            if required not in spec:
                raise AssemblyValidationError(f"{at} missing '{required}'")


# Once-per-process dedupe, mirroring converters._event_fyi. Playback always
# continues -- a misrouted score still plays, it just plays on the wrong chain.
_WARNED_UNKNOWN_TRACKS: set = set()


def warn_unknown_event_groups(events, meta):
    """Print a note for any event whose ``group`` names no configured track.

    The scheduler resolves a track as ``trackMap[group] -> default -> main``,
    so a typo in a group name lands its events on the main chain and plays --
    with none of the inserts the caller asked for, and no error anywhere. The
    scheduler is JavaScript and nothing bridges its ``console.warn`` back to
    Python, so a notebook user would never see a browser-side warning.

    Parameters
    ----------
    events : list of dict
        Lowered SC events.
    meta : dict
        The Score meta dict; its ``groups`` list names the configured tracks.
    """
    if not isinstance(meta, dict):
        return
    known = set(meta.get('groups') or ()) | {'main', 'default'}
    for event in events:
        group = event.get('group') if isinstance(event, dict) else None
        if not group or group in known:
            continue
        tag = ('unknown-track', group)
        if tag in _WARNED_UNKNOWN_TRACKS:
            continue
        _WARNED_UNKNOWN_TRACKS.add(tag)
        print(
            f"Klotho FYI: no track named {group!r}, so its events play on the "
            f"main chain with none of that track's inserts. "
            f"Known tracks: {sorted(known)}"
        )
