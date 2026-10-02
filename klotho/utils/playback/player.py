from ._session_boot import boot_supersonic

boot_supersonic()


def play(obj, **kwargs):
    """
    Play a musical object in a Jupyter notebook.

    Converts the given object to audio events and renders an
    interactive playback widget via the SuperSonic engine (browser
    scsynth via WebAssembly).

    If *obj* is a :class:`KlothoPlot` (returned by :func:`plot`),
    delegates to its ``.play()`` method to display an animated figure
    with audio.

    If *obj* is a :class:`Score`, the universal dispatcher lowers its
    items via
    :func:`klotho.utils.playback.supersonic.converters.convert_score_to_sc_events`
    and renders a SuperSonic widget with track / FX metadata and
    control-envelope buses.

    Parameters
    ----------
    obj : object
        A Klotho musical object (e.g. ``Pitch``, ``Chord``, ``Scale``,
        ``RhythmTree``, ``TemporalUnit``, ``CompositionalUnit``),
        a ``Score``, or a ``KlothoPlot`` returned by :func:`plot`.
    **kwargs
        Forwarded to the converter (e.g. ``dur``, ``arp``,
        ``strum``, ``mode``).  For :class:`Score`, ``ring_time`` is
        supported.

        ``loop`` sets the widget's initial loop policy, exactly as in
        ``plot(obj).play(loop=...)``: ``False`` (default) leaves the
        loop button off, ``True`` starts with infinite looping, and an
        int > 1 loops that many cycles.

        ``record=True`` adds a record button to the widget: pressing it
        plays exactly like play while capturing the audio, then offers a
        24-bit ``.wav`` download after playback (piece + ring time). For
        a ``Score`` with registered tracks, a "stems" checkbox renders
        every track as a separate time-aligned stem (plus the full mix)
        delivered as one ZIP.

        ``binaural=True`` (a ``Score`` whose tracks declare a
        ``SpeakerArray``, with ``record=True``) pre-checks the widget's
        "binaural" box: the stems are then decoded through the same
        headphone fold as the mix -- one ``__spatialDecodeN`` per track
        reading the array's geometry -- so each stem is a stereo file of
        the whole track as the listener hears it, and the stems sum to the
        mix.  The box is offered for any score with geometry; without it
        a spatial track's stem carries its first two speakers only.

        ``travel`` (``0..1`` or ``'full'`` / ``'compact'`` / ``'close'``)
        and ``shadow_ild_db`` (``<= 0``) are the decoder's options,
        applied at lowering; see
        :meth:`~klotho.thetos.spatial.SpeakerArray.binaural_coefficients`.

        ``inst`` selects the instrument for pitch-like objects
        (``Pitch``, ``PitchCollection``, ``Scale``, ``Chord``,
        ``Spectrum``): pass a SynthDef name string (exact match,
        including Supriya defs registered via
        :func:`~klotho.utils.playback.supersonic.registry.register_synthdef`)
        or a ``SynthDefInstrument`` instance. Ignored (like ``dur``)
        for time-structured objects (``RhythmTree``, ``TemporalUnit``,
        ``TemporalUnitSequence``, ``TemporalBlock``,
        ``CompositionalUnit``, ``Score``), whose instruments come from
        their own structure.

    Returns
    -------
    IPython.display.DisplayHandle or KlothoPlot
        The displayed HTML widget handle, or the KlothoPlot after
        triggering its animation.
    """
    from klotho.thetos.composition.score import Score
    if isinstance(obj, Score):
        from klotho.utils.playback.supersonic import SuperSonicEngine
        from klotho.utils.playback.supersonic.converters import (
            convert_score_to_sc_events,
        )
        boot_supersonic()
        ring_time = kwargs.pop('ring_time', 5)
        loop = kwargs.pop('loop', False)
        record = kwargs.pop('record', False)
        binaural = kwargs.pop('binaural', False)
        payload = convert_score_to_sc_events(obj, **kwargs)
        engine_obj = SuperSonicEngine(
            payload["events"],
            meta=payload.get("meta"),
            control_data=payload.get("control_data"),
            ring_time=ring_time,
            loop=loop,
            record=record,
            binaural=binaural,
        )
        return engine_obj.display()

    from klotho.semeios.visualization._dispatch import KlothoPlot
    if isinstance(obj, KlothoPlot):
        return obj.play(**kwargs)

    boot_supersonic()

    from .supersonic import SuperSonicEngine, convert_to_sc_events
    ring_time = kwargs.pop('ring_time', 5)
    loop = kwargs.pop('loop', False)
    record = kwargs.pop('record', False)
    if kwargs.pop('binaural', False):
        raise ValueError(
            "binaural=True is a Score recording option: the headphone fold "
            "needs a speaker array, which only a Score track declares "
            "(score.track(name, speakers=SpeakerArray...)). This object has "
            f"no tracks ({type(obj).__name__}); put it in a Score, or drop "
            "binaural=.")

    from klotho.chronos.temporal_units.temporal import (
        TemporalBlock, TemporalUnitSequence,
    )
    from klotho.thetos.composition.compositional import CompositionalUnit
    if isinstance(obj, (CompositionalUnit, TemporalUnitSequence, TemporalBlock)):
        from .supersonic.converters import convert_to_sc_payload
        payload = convert_to_sc_payload(obj, **kwargs)
        return SuperSonicEngine(
            payload["events"],
            control_data=payload["control_data"],
            ring_time=ring_time,
            loop=loop,
            record=record,
        ).display()

    events = convert_to_sc_events(obj, **kwargs)
    return SuperSonicEngine(events, ring_time=ring_time, loop=loop,
                            record=record).display()
