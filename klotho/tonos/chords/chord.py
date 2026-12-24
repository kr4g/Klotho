from fractions import Fraction
from typing import Optional, Union, List, Sequence
from ..pitch import Pitch
from ..pitch.pitch_collections import (
    AbsolutePitchCollection,
    EquaveCyclicMixin,
    IntervalType,
    DegreeList,
    RelativePitchCollection,
    PitchCollectionBase,
    _resolve_equave,
    _convert_degree,
    _resolve_reference,
    _refuse_text_for_list,
)
from ..utils.interval_normalization import (
    equave_reduce,
    check_reduction_cost,
    _refuse_degenerate_equave,
    _refuse_degree_not_a_ratio,
)
import numpy as np


class Chord(EquaveCyclicMixin, RelativePitchCollection):
    """
    A musical chord with automatic sorting and deduplication.

    Chord represents a collection of pitch intervals that form a musical chord.
    It automatically sorts degrees, removes duplicates, and equave-reduces intervals,
    but unlike Scale, it does NOT enforce the presence of unison. Chords always use
    equave-cyclic indexing for accessing chord tones in different octaves.

    Parameters
    ----------
    degrees : list of str, float, int, or Fraction
        Intervals as ratios (e.g., ``"5/4"``), decimals, or numbers.
    interval_type : str, optional
        ``"ratios"`` or ``"cents"``. Default is ``"ratios"``.
    equave : float, Fraction, int, or str, optional
        Interval of equivalence. Defaults to the octave, spelled to match
        the mode: ``Fraction(2, 1)`` in ``"ratios"``, ``1200.0`` in
        ``"cents"``. **``interval_type`` decides how this is read; its
        Python type does not.** In ``"ratios"`` mode it is a ratio in every spelling, so
        ``3``, ``3.0``, ``Fraction(3, 1)`` and ``'3/1'`` all give the
        Bohlen-Pierce tritave. In ``"cents"`` mode it is a cents value, so
        the tritave is ``equave=1901.955``; a fraction written there is
        refused as a category error rather than guessed at.
    reference_pitch : Pitch, str, or None, optional
        The root pitch. ``None`` (default) resolves to C4.

    Examples
    --------
    >>> chord = Chord(["1/1", "5/4", "3/2"])
    >>> chord.degrees
    [Fraction(1, 1), Fraction(5, 4), Fraction(3, 2)]

    >>> chord[0]
    Pitch(C4, 261.63 Hz)

    >>> a_major = chord.root("A4")
    >>> a_major[0]
    Pitch(A4, 440.00 Hz)
    """
    
    def __init__(self, degrees: DegreeList = ["1/1", "5/4", "3/2"],
                 interval_type: str = "ratios",
                 equave: Union[float, Fraction, int, str, None] = None,
                 reference_pitch: Union[Pitch, str, None] = None):
        if interval_type not in ["ratios", "cents"]:
            raise ValueError("interval_type must be 'ratios' or 'cents'")

        # The default is spelled per mode rather than as one literal. It used
        # to be the string "2/1", which reads as the octave in ratios mode and
        # as a ratio-written-in-a-cents-field in cents mode -- so the class's
        # own default would have been refused by its own rule.
        if equave is None:
            equave = 1200.0 if interval_type == "cents" else Fraction(2, 1)

        # The declared interval_type decides how the equave reads, and it is
        # resolved once, up front; see Scale.__init__ for what guessing the
        # raw Python type at each use site cost.
        resolved_equave = _resolve_equave(equave, interval_type, 'Chord')
        processed_degrees = self._process_chord_degrees(
            degrees, interval_type, resolved_equave)

        self._equave = resolved_equave
        self._equave_cyclic = True
        self._degrees = processed_degrees
        self._interval_type_mode = interval_type
        self._reference_pitch = _resolve_reference(reference_pitch)
        self._intervals = self._compute_chord_intervals()

    def _process_chord_degrees(self, degrees: DegreeList, interval_type: str,
                                equave: Union[float, Fraction]) -> List[IntervalType]:
        """Sort, reduce and dedupe the degrees (no unison anchor, unlike Scale).

        *equave* arrives already resolved to the form this *interval_type*
        works in -- cents (float) for ``"cents"``, a ratio (Fraction) for
        ``"ratios"``. It is not the raw constructor argument; do not infer
        the caller's intent from its type here.
        """
        _refuse_text_for_list('Chord', degrees)
        if not degrees:
            return []

        converted = [_convert_degree(d) for d in degrees]
        # Price the reduction before any of it runs; see the same call in
        # Scale._process_scale_degrees for why the loops below need it.
        check_reduction_cost('Chord', equave, converted, interval_type)

        if interval_type == "cents":
            converted = [float(d) if isinstance(d, Fraction) else d for d in converted]
            equave_val = float(equave)

            reduced = []
            for d in converted:
                while d >= equave_val:
                    d -= equave_val
                while d < 0:
                    d += equave_val
                reduced.append(d)
            
            unique = []
            for d in reduced:
                if not any(abs(d - existing) < 1e-6 for existing in unique):
                    unique.append(d)
            unique.sort()
        else:
            converted = [d if isinstance(d, Fraction) else Fraction(d) if isinstance(d, int) else d for d in converted]
            for d in converted:
                if not 0 < d < float('inf'):
                    raise _refuse_degree_not_a_ratio('Chord', d)
            has_float = any(isinstance(d, float) for d in converted)
            if has_float:
                equave_val = float(equave)
                # This branch carries its own copy of the equave_reduce loop,
                # so it needs the same guard. It is unreachable from the
                # constructor, where _resolve_equave refuses first; it stays
                # because this method is callable on its own and the loop
                # below is unbounded without it.
                if equave_val <= 1:
                    raise _refuse_degenerate_equave('Chord', equave_val)
                reduced = []
                for d in converted:
                    val = float(d)
                    while val < 1:
                        val *= equave_val
                    while val >= equave_val:
                        val /= equave_val
                    reduced.append(val)
                unique = []
                for d in reduced:
                    if not any(abs(d - existing) < 1e-9 for existing in unique):
                        unique.append(d)
                unique.sort()
            else:
                equave_val = Fraction(equave)
                reduced = [equave_reduce(d, equave_val) for d in converted]
                unique = sorted(list(set(reduced)))

        return unique
    
    def _compute_chord_intervals(self) -> List[IntervalType]:
        if not self._degrees or len(self._degrees) <= 1:
            return []
        
        result = []
        if self._interval_type_mode == "cents":
            for i in range(1, len(self._degrees)):
                result.append(self._degrees[i] - self._degrees[i-1])
        else:
            for i in range(1, len(self._degrees)):
                prev = self._degrees[i-1]
                if prev == 0 or (isinstance(prev, Fraction) and prev.numerator == 0):
                    result.append(Fraction(0, 1))
                else:
                    result.append(self._degrees[i] / prev)
        
        return result
    
    @property
    def intervals(self) -> List[IntervalType]:
        """list : Successive intervals between adjacent chord tones."""
        return self._intervals

    @property
    def freq(self) -> tuple:
        """tuple of float : Frequencies of the chord's pitches.

        A tuple, so ``freq=chord.freq`` assigns the whole chord as one
        simultaneity when used as the ``freq`` pfield (alias of
        :attr:`freqs`).
        """
        return self.freqs

    def root(self, pitch: Union[Pitch, str]) -> 'Chord':
        """
        Return a copy of this chord rooted at the given pitch.

        Parameters
        ----------
        pitch : Pitch or str
            The reference pitch.

        Returns
        -------
        Chord
        """
        return Chord(
            list(self._degrees),
            self._interval_type_mode,
            self._equave,
            pitch
        )

    def transpose(self, interval) -> 'Chord':
        """
        Return a copy transposed by *interval*, carried in the reference pitch.

        Chord degrees are equave-reduced by construction, so the
        reference pitch carries the shift; note that a later
        :meth:`root` replaces the reference and therefore discards it.

        Parameters
        ----------
        interval : Fraction, int, str, Ratio, or Cent
            The transposition interval, as in :meth:`Pitch.transpose`.

        Returns
        -------
        Chord
        """
        return self.root(self._reference_pitch.transpose(interval))

    def normalized(self) -> 'Chord':
        """
        Transpose the chord so the lowest degree is the unison (1/1 or 0 cents).

        Returns
        -------
        Chord
        """
        if not self._degrees:
            return Chord([], self._interval_type_mode, self._equave, self._reference_pitch)
        
        lowest = self._degrees[0]
        
        if self._interval_type_mode == "cents":
            normalized_degrees = [d - lowest for d in self._degrees]
        else:
            normalized_degrees = [d / lowest for d in self._degrees]
        
        return Chord(normalized_degrees, self._interval_type_mode, self._equave, self._reference_pitch)
    
    def voicing(self, index: Union[int, slice, Sequence[int], np.ndarray]) -> 'Voicing':
        """
        Extract a Voicing from this chord by selecting tones with cyclic indexing.

        Unlike slicing (which returns a ``RelativePitchCollection``), this
        preserves multi-octave spread by using cyclic degree lookup without
        equave reduction.

        Parameters
        ----------
        index : int, slice, or sequence of int
            Indices into the chord (cyclic).

        Returns
        -------
        Voicing
            One voice per requested index, in ascending order. Repeating
            an index doubles that chord tone rather than collapsing it —
            see the note below.

        Notes
        -----
        The returned Voicing is built with ``dedupe=False``, so it has
        exactly as many voices as *index* asked for, and keeps them
        through later moves. Cyclic lookup is injective on the index, so
        the only way two selected degrees can be equal is the caller
        repeating an index — which is a request for a doubling, not
        something to silently discard. ``chord[[0, 0, 2]]`` already
        returned three degrees; this makes ``chord.voicing([0, 0, 2])``
        agree with it.
        """
        if isinstance(index, slice):
            size = len(self._degrees)
            if size == 0:
                return Voicing([], self._interval_type_mode, self._equave,
                               self._reference_pitch, dedupe=False)

            start, stop, step = index.indices(size)
            use_cyclic = index.stop is not None and abs(index.stop) > size

            if use_cyclic:
                indices = list(range(index.start or 0, index.stop, step))
                selected = [self._get_degree_cyclic(i) for i in indices]
            else:
                selected = [self._degrees[i] for i in range(start, stop, step)]

            return Voicing(selected, self._interval_type_mode, self._equave,
                           self._reference_pitch, dedupe=False)

        if hasattr(index, '__iter__') and not isinstance(index, str):
            selected = [self._get_degree_cyclic(int(i) if not isinstance(i, int) else i) for i in index]
            return Voicing(selected, self._interval_type_mode, self._equave,
                           self._reference_pitch, dedupe=False)

        if not isinstance(index, int):
            raise TypeError("Index must be an integer, slice, or sequence of integers")

        degree = self._get_degree_cyclic(index)
        return Voicing([degree], self._interval_type_mode, self._equave,
                       self._reference_pitch, dedupe=False)
    
    def _get_degree_cyclic(self, index: int) -> IntervalType:
        equave_shift, wrapped_index = self._get_cyclic_index(index)
        return self._calculate_degree_with_shift(equave_shift, wrapped_index)
    
    def __invert__(self) -> 'Chord':
        if len(self._degrees) <= 1:
            return Chord(list(self._degrees), self._interval_type_mode, self._equave, self._reference_pitch)
        
        if self._interval_type_mode == "cents":
            new_degrees = [self._degrees[0]]
            for i in range(len(self._degrees) - 1, 0, -1):
                interval_diff = self._degrees[i] - self._degrees[i-1]
                new_degrees.append(new_degrees[-1] + interval_diff)
        else:
            new_degrees = [self._degrees[0]]
            for i in range(len(self._degrees) - 1, 0, -1):
                interval_ratio = self._degrees[i] / self._degrees[i-1]
                new_degrees.append(new_degrees[-1] * interval_ratio)
        
        return Chord(new_degrees, self._interval_type_mode, self._equave, self._reference_pitch)
    
    def __neg__(self) -> 'Chord':
        return self.__invert__()
    
    def __getitem__(self, index: Union[int, slice, Sequence[int], np.ndarray]) -> Union[Pitch, IntervalType, PitchCollectionBase]:
        if isinstance(index, slice):
            return self._getitem_slice_chord(index)
        
        if hasattr(index, '__iter__') and not isinstance(index, str):
            flat_indices = self._flatten_indices(index)
            return self._getitem_sequence_chord(flat_indices)
        
        if not isinstance(index, int):
            raise TypeError("Index must be an integer, slice, or sequence of integers")
        
        return self._getitem_single_chord(index)
    
    def _getitem_single_chord(self, index: int) -> Pitch:
        return self._calculate_pitch(index)
    
    def _getitem_slice_chord(self, index: slice) -> PitchCollectionBase:
        size = len(self._degrees)
        if size == 0:
            relative = RelativePitchCollection([], self._interval_type_mode, self._equave, self._reference_pitch)
            relative._equave_cyclic = False
            return relative
        
        start, stop, step = index.indices(size)
        use_cyclic = index.stop is not None and abs(index.stop) > size
        
        if use_cyclic:
            indices = list(range(index.start or 0, index.stop, step))
            selected_degrees = [self._get_degree_cyclic(i) for i in indices]
        else:
            selected_degrees = [self._degrees[i] for i in range(start, stop, step)]

        subset = RelativePitchCollection(selected_degrees, self._interval_type_mode, self._equave, self._reference_pitch)
        subset._equave_cyclic = False
        return subset

    def _getitem_sequence_chord(self, indices: Sequence[int]) -> PitchCollectionBase:
        selected_degrees = [self._get_degree_cyclic(int(i) if not isinstance(i, int) else i) for i in indices]
        subset = RelativePitchCollection(selected_degrees, self._interval_type_mode, self._equave, self._reference_pitch)
        subset._equave_cyclic = False
        return subset
    
    @classmethod
    def from_collection(cls, collection: PitchCollectionBase, equave: Union[float, Fraction, int, str, None] = None) -> 'Chord':
        """
        Construct a Chord from an existing relative pitch collection.

        Parameters
        ----------
        collection : PitchCollectionBase
            A relative pitch collection to convert.
        equave : float, Fraction, int, str, or None, optional
            Override equave. Defaults to the collection's equave.

        Returns
        -------
        Chord

        Raises
        ------
        ValueError
            If the collection is absolute (not relative).
        """
        if not collection.is_relative:
            raise ValueError("Cannot create Chord from absolute collection")
        # The fallback has to match the collection's own mode: an octave is
        # Fraction(2, 1) in ratio mode and 1200.0 in cents mode, and a ratio
        # handed to a cents-mode constructor is refused outright.
        default_equave = 1200.0 if collection._interval_type_mode == "cents" else Fraction(2, 1)
        target_equave = equave if equave is not None else (
            collection.equave if collection.equave is not None else default_equave)
        return cls(
            list(collection._degrees),
            collection._interval_type_mode,
            target_equave,
            collection._reference_pitch
        )


class Voicing(RelativePitchCollection):
    """
    A musical voicing with no equave reduction, removing only exact duplicates.

    Voicing represents a "frozen" set of intervals that preserves exact pitch
    relationships without equave cycling. Unlike Chord, it does not reduce
    intervals to within an equave, allowing voicings that span multiple octaves.
    Exact duplicates are removed, but the same pitch-class in different octaves
    is allowed.

    Parameters
    ----------
    degrees : list of str, float, int, or Fraction
        Intervals as ratios, decimals, or numbers.
    interval_type : str, optional
        ``"ratios"`` or ``"cents"``. Default is ``"ratios"``.
    equave : float, Fraction, int, or str, optional
        Interval of equivalence. Defaults to the octave, spelled to match
        the mode: ``Fraction(2, 1)`` in ``"ratios"``, ``1200.0`` in
        ``"cents"``. **``interval_type`` decides how this is read; its
        Python type does not.** In ``"ratios"`` mode it is a ratio in every spelling -- ``3``,
        ``3.0``, ``Fraction(3, 1)`` and ``'3/1'`` are all the tritave. In
        ``"cents"`` mode it is a cents value (the tritave is ``1901.955``),
        and a fraction written there is refused.
    reference_pitch : Pitch, str, or None, optional
        The root pitch. ``None`` (default) resolves to C4.
    dedupe : bool, optional
        Keyword-only. When ``True`` (default), exact duplicate degrees
        are removed. ``dedupe=False`` preserves duplicates (sorted), so
        unison doublings survive — used by
        :func:`~klotho.tonos.chords.voice_leading.voice_lead` with a
        fixed ``voices=`` count.

        The policy is stored on the instance and carried by every rebuild
        — ``root()``, ``transpose()``, ``equave_shift()``,
        ``as_voicing()`` and ``Voicing.from_collection()`` — so a locked
        voice count survives being moved around. Before that it did not,
        and a four-voice texture came back as three with no exception and
        no warning. A forward slice ``v[a:b]`` is a Voicing too and keeps
        the policy (see Notes).

        Two more doors produce a Voicing but do NOT read a source policy,
        because they *set* their own: ``fold()`` and ``Chord.voicing()``
        always build with ``dedupe=False``. Both are one-out-per-one-in
        (one folded degree per degree; one voice per requested index) and
        both are able to CREATE duplicates — folding an octave pair into
        a narrow window makes a unison; repeating an index doubles a
        chord tone — so deduping there would discard exactly what the
        caller asked for. This list is enumerated on purpose and is
        pinned by ``tests/test_af1_voicing_doublings.py``: an enumeration
        that has drifted is worse than none.

    Notes
    -----
    Indexing (ruling ON-4, provisional):

    * ``v[i]`` is a :class:`Pitch`.
    * A forward slice -- ``v[a:b]``, or ``v[a:b:k]`` with ``k > 0`` -- is
      a ``Voicing`` with this voicing's ``dedupe`` policy, ``equave``,
      ``interval_type`` and reference pitch. An empty slice is an empty
      ``Voicing``.
    * A negative-step slice raises ``ValueError``. The degrees are always
      stored low to high, so a Voicing has no written voice order to
      reverse. Use ``v.degrees[::-1]`` for the degrees high to low, or
      ``play(v, arp=True, dir='d')`` to hear the voices top-down.
    * A sequence index -- ``v[[2, 0, 1]]``, ``v[Contour(...)]``, a numpy
      array -- is a ``RelativePitchCollection`` in the order written,
      because a Voicing would sort that order away. It has no ``dedupe``
      policy, so its ``as_voicing()`` removes duplicates.

    Examples
    --------
    >>> voicing = Voicing(["1/2", "1/1", "3/2", "5/2"])
    >>> voicing.degrees
    [Fraction(1, 2), Fraction(1, 1), Fraction(3, 2), Fraction(5, 2)]

    >>> voicing = Voicing(["1/1", "1/1", "3/2"])
    >>> voicing.degrees
    [Fraction(1, 1), Fraction(3, 2)]

    >>> doubled = Voicing(["1/1", "1/1", "3/2"], dedupe=False)
    >>> doubled[0:2].as_voicing().degrees
    [Fraction(1, 1), Fraction(1, 1)]
    """
    
    def __init__(self, degrees: DegreeList = ["1/1", "5/4", "3/2"],
                 interval_type: str = "ratios",
                 equave: Union[float, Fraction, int, str, None] = None,
                 reference_pitch: Union[Pitch, str, None] = None,
                 *, dedupe: bool = True):
        if interval_type not in ["ratios", "cents"]:
            raise ValueError("interval_type must be 'ratios' or 'cents'")

        # The default is spelled per mode rather than as one literal. It used
        # to be the string "2/1", which reads as the octave in ratios mode and
        # as a ratio-written-in-a-cents-field in cents mode -- so the class's
        # own default would have been refused by its own rule.
        if equave is None:
            equave = 1200.0 if interval_type == "cents" else Fraction(2, 1)

        # A Voicing does not equave-reduce, but it still has to STORE the
        # equave in the form its mode reads back -- cents in cents mode, a
        # ratio in ratio mode -- or a Chord built from the same argument
        # disagrees with it. Same single resolution as Chord, for that reason.
        resolved_equave = _resolve_equave(equave, interval_type, 'Voicing')
        processed_degrees = self._process_sonority_degrees(
            degrees, interval_type, resolved_equave, dedupe=dedupe)

        self._equave = resolved_equave
        self._equave_cyclic = False
        self._degrees = processed_degrees
        self._interval_type_mode = interval_type
        self._reference_pitch = _resolve_reference(reference_pitch)
        # The construction policy is part of the object, not a one-shot
        # argument: a voicing whose doublings were deliberately kept must
        # still have them after root/transpose/equave_shift/fold.
        self._dedupe = bool(dedupe)
        self._intervals = self._compute_sonority_intervals()

    def _process_sonority_degrees(self, degrees: DegreeList, interval_type: str,
                                   equave: Union[float, Fraction],
                                   dedupe: bool = True) -> List[IntervalType]:
        _refuse_text_for_list('Voicing', degrees)
        if not degrees:
            return []

        converted = [_convert_degree(d) for d in degrees]

        if interval_type == "cents":
            converted = [float(d) if isinstance(d, Fraction) else d for d in converted]
            if not dedupe:
                return sorted(converted)

            unique = []
            for d in converted:
                if not any(abs(d - existing) < 1e-6 for existing in unique):
                    unique.append(d)
            unique.sort()
        else:
            converted = [d if isinstance(d, Fraction) else Fraction(d) if isinstance(d, int) else d for d in converted]
            has_float = any(isinstance(d, float) for d in converted)
            if has_float:
                converted = [float(d) for d in converted]
                if not dedupe:
                    return sorted(converted)
                unique = []
                for d in converted:
                    if not any(abs(d - existing) < 1e-9 for existing in unique):
                        unique.append(d)
                unique.sort()
            else:
                if not dedupe:
                    return sorted(converted)
                unique = sorted(list(set(converted)))

        return unique
    
    def _compute_sonority_intervals(self) -> List[IntervalType]:
        if not self._degrees or len(self._degrees) <= 1:
            return []
        
        result = []
        if self._interval_type_mode == "cents":
            for i in range(1, len(self._degrees)):
                result.append(self._degrees[i] - self._degrees[i-1])
        else:
            for i in range(1, len(self._degrees)):
                prev = self._degrees[i-1]
                if prev == 0 or (isinstance(prev, Fraction) and prev.numerator == 0):
                    result.append(Fraction(0, 1))
                else:
                    result.append(self._degrees[i] / prev)
        
        return result
    
    @property
    def intervals(self) -> List[IntervalType]:
        """list : Successive intervals between adjacent voicing tones."""
        return self._intervals

    @property
    def freq(self) -> tuple:
        """tuple of float : Frequencies of the voicing's pitches.

        A tuple, so ``freq=voicing.freq`` assigns the whole voicing as one
        simultaneity when used as the ``freq`` pfield (alias of
        :attr:`freqs`).
        """
        return self.freqs

    def root(self, pitch: Union[Pitch, str]) -> 'Voicing':
        """
        Return a copy rooted at the given pitch.

        Only the reference pitch changes; the degrees — including any
        unison doublings kept by ``dedupe=False`` — come through
        unchanged.

        Parameters
        ----------
        pitch : Pitch or str
            The reference pitch.

        Returns
        -------
        Voicing
        """
        return Voicing(
            list(self._degrees),
            self._interval_type_mode,
            self._equave,
            pitch,
            dedupe=self._dedupe,
        )

    def transpose(self, interval) -> 'Voicing':
        """
        Return a copy transposed by *interval*, carried in the degrees.

        Semantics are :meth:`RelativePitchCollection.transpose`'s — the
        reference pitch is unchanged and every degree is multiplied by
        the interval (ratios mode) or offset by it (cents mode) — with
        this voicing's ``dedupe`` policy carried across, so a texture
        built with ``dedupe=False`` keeps its unison doublings.

        Parameters
        ----------
        interval : Fraction, int, str, Ratio, or Cent
            The transposition interval, as in :meth:`Pitch.transpose`.

        Returns
        -------
        Voicing
        """
        # The inherited implementation rebuilds through ``type(self)(...)``,
        # which cannot see this instance's dedupe policy, so it silently
        # collapsed doubled voices. Run the base arithmetic on a plain
        # relative collection (which neither sorts nor dedupes) and then
        # rebuild under our own policy: the shift maths is not duplicated
        # here, so it cannot drift away from the base implementation.
        # equave_shift() delegates to transpose(), so it is covered too.
        proxy = RelativePitchCollection(
            list(self._degrees),
            self._interval_type_mode,
            self._equave,
            self._reference_pitch,
        )
        shifted = proxy.transpose(interval)
        return Voicing(
            list(shifted._degrees),
            self._interval_type_mode,
            self._equave,
            self._reference_pitch,
            dedupe=self._dedupe,
        )

    def __getitem__(self, index: Union[int, slice, Sequence[int], np.ndarray]) -> Union[Pitch, IntervalType, PitchCollectionBase]:
        if isinstance(index, slice):
            return self._getitem_slice_sonority(index)
        
        if hasattr(index, '__iter__') and not isinstance(index, str):
            flat_indices = self._flatten_indices(index)
            return self._getitem_sequence_sonority(flat_indices)
        
        if not isinstance(index, int):
            raise TypeError("Index must be an integer, slice, or sequence of integers")
        
        return self._getitem_single_sonority(index)
    
    def _getitem_single_sonority(self, index: int) -> Pitch:
        return self._calculate_pitch(index)

    def _getitem_slice_sonority(self, index: slice) -> 'Voicing':
        # Ruling ON-4 (PROVISIONAL): some of a voicing's voices are a
        # voicing. It used to come back as a bare RelativePitchCollection,
        # which has no slot for the dedupe policy, so a dedupe=False
        # doubling survived the slice and died on the next as_voicing()
        # (AF1-14). indices() validates the step first: zero and
        # non-integer steps keep Python's own errors.
        _, _, step = index.indices(len(self._degrees))
        if step < 0:
            # dir=, not direction=: the playback kwargs read only dir= today
            # (AUD-71), so direction='d' would play upward without a word.
            raise ValueError(
                "A Voicing has no written voice order: its degrees are "
                "always stored low to high, so a reversed slice cannot be a "
                "Voicing and stay reversed. For the degrees high to low use "
                "v.degrees[::-1]; to hear the voices top-down use "
                "play(v, arp=True, dir='d')."
            )
        # A forward slice of sorted degrees is already sorted, and a
        # deduped source has nothing left to dedupe, so the constructor
        # hands back exactly these degrees in this order.
        return Voicing(
            list(self._degrees[index]),
            self._interval_type_mode,
            self._equave,
            self._reference_pitch,
            dedupe=self._dedupe,
        )

    def _getitem_sequence_sonority(self, indices: Sequence[int]) -> PitchCollectionBase:
        # Deliberately NOT a Voicing (ruling ON-4 part 3): the caller wrote
        # this order -- an arpeggio cell, a Contour -- and a Voicing would
        # sort it away. AF1-14 stays open here: as_voicing() on this result
        # still applies the default dedupe (to be decided with AF1-15).
        selected_degrees = [self._degrees[int(i) if not isinstance(i, int) else i] for i in indices]
        subset = RelativePitchCollection(selected_degrees, self._interval_type_mode, self._equave, self._reference_pitch)
        subset._equave_cyclic = False
        return subset
    
    @classmethod
    def from_collection(cls, collection: PitchCollectionBase, equave: Union[float, Fraction, int, str, None] = None) -> 'Voicing':
        """
        Construct a Voicing from an existing relative pitch collection.

        Parameters
        ----------
        collection : PitchCollectionBase
            A relative pitch collection to convert.
        equave : float, Fraction, int, str, or None, optional
            Override equave. Defaults to the collection's equave.

        Returns
        -------
        Voicing
            Carries *collection*'s ``dedupe`` policy when it has one, so
            round-tripping a ``dedupe=False`` texture does not quietly
            drop a doubled voice. A source with no policy of its own (a
            ``Chord``, a plain relative collection) gets the default.

        Raises
        ------
        ValueError
            If the collection is absolute (not relative).
        """
        if not collection.is_relative:
            raise ValueError("Cannot create Voicing from absolute collection")
        # The fallback has to match the collection's own mode: an octave is
        # Fraction(2, 1) in ratio mode and 1200.0 in cents mode, and a ratio
        # handed to a cents-mode constructor is refused outright.
        default_equave = 1200.0 if collection._interval_type_mode == "cents" else Fraction(2, 1)
        target_equave = equave if equave is not None else (
            collection.equave if collection.equave is not None else default_equave)
        return cls(
            list(collection._degrees),
            collection._interval_type_mode,
            target_equave,
            collection._reference_pitch,
            dedupe=getattr(collection, '_dedupe', True),
        )


class ChordSequence:
    """
    An ordered sequence of Chord or Voicing objects.

    Provides a container for chord progressions or harmonic sequences.

    Parameters
    ----------
    chords : list of Chord or Voicing, optional
        The chord objects in the sequence.

    Examples
    --------
    >>> chord1 = Chord(["1/1", "5/4", "3/2"])
    >>> chord2 = Chord(["1/1", "6/5", "3/2"])
    >>> sequence = ChordSequence([chord1, chord2])
    >>> len(sequence)
    2

    Sequences concatenate and repeat like lists:

    >>> len(sequence + sequence)
    4
    >>> len(sequence * 3)
    6
    """

    def __init__(self, chords: List[Union[Chord, Voicing]] = None):
        chords = list(chords) if chords is not None else []
        for ch in chords:
            if not isinstance(ch, RelativePitchCollection):
                raise TypeError(
                    f"ChordSequence members must be relative pitch collections "
                    f"(Chord, Voicing, ...); got {type(ch).__name__}"
                )
        self._chords = chords

    @property
    def chords(self) -> List[Union[Chord, Voicing]]:
        """list : A copy of the chord objects in this sequence."""
        return self._chords.copy()
    
    def __len__(self) -> int:
        return len(self._chords)
    
    def __getitem__(self, index: Union[int, slice, Sequence[int], np.ndarray]) -> Union[Chord, Voicing, 'ChordSequence']:
        if isinstance(index, slice):
            return ChordSequence(self._chords[index])
        if hasattr(index, '__iter__') and not isinstance(index, str):
            flat = self._flatten_indices(index)
            return ChordSequence([self._chords[i] for i in flat])
        return self._chords[index]

    @staticmethod
    def _flatten_indices(index) -> List[int]:
        result: List[int] = []
        for item in index:
            if hasattr(item, '__iter__') and not isinstance(item, (str, int)):
                result.extend(ChordSequence._flatten_indices(item))
            else:
                result.append(int(item))
        return result
    
    def __iter__(self):
        return iter(self._chords)

    def __add__(self, other) -> 'ChordSequence':
        if isinstance(other, ChordSequence):
            return ChordSequence(self._chords + other._chords)
        if isinstance(other, (list, tuple)):
            return ChordSequence(self._chords + list(other))
        return NotImplemented

    def __radd__(self, other) -> 'ChordSequence':
        if isinstance(other, (list, tuple)):
            return ChordSequence(list(other) + self._chords)
        return NotImplemented

    def __mul__(self, n) -> 'ChordSequence':
        if isinstance(n, int):
            return ChordSequence(self._chords * n)
        return NotImplemented

    __rmul__ = __mul__

    def voicing(self, index: Union[int, slice, Sequence[int], np.ndarray]) -> 'ChordSequence':
        """
        Return a new sequence with the same voicing applied to every chord.

        Elements that are already :class:`Voicing` are first reduced to
        their underlying :class:`Chord` form, so the passed voicing
        *replaces* any existing one.

        Parameters
        ----------
        index : int, slice, or sequence of int
            Voicing indices, as in :meth:`Chord.voicing` (cyclic indices
            reach other equaves).

        Returns
        -------
        ChordSequence
            Every element has one voice per requested index. Because the
            passed voicing *replaces* the old one, the voice count comes
            from *index* rather than from the source element's ``dedupe``
            policy — which the reduction to Chord form has already
            discarded along with its doublings.
        """
        voiced = []
        for ch in self._chords:
            base = ch if isinstance(ch, Chord) else Chord.from_collection(ch)
            voiced.append(base.voicing(index))
        return ChordSequence(voiced)

    def root(self, pitch: Union[Pitch, str]) -> 'ChordSequence':
        """
        Return a new sequence with every chord rooted at the given pitch.

        Parameters
        ----------
        pitch : Pitch or str
            The reference pitch.

        Returns
        -------
        ChordSequence
        """
        return ChordSequence([ch.root(pitch) for ch in self._chords])

    def transpose(self, interval) -> 'ChordSequence':
        """
        Return a new sequence with every chord transposed by *interval*.

        Each element keeps its own carrier semantics: Chords move their
        reference pitch, Voicings shift their degrees.

        Parameters
        ----------
        interval : Fraction, int, str, Ratio, or Cent
            The transposition interval, as in :meth:`Pitch.transpose`.

        Returns
        -------
        ChordSequence
        """
        return ChordSequence([ch.transpose(interval) for ch in self._chords])

    def equave_shift(self, n: int) -> 'ChordSequence':
        """
        Return a new sequence with every chord shifted by *n* equaves.

        Parameters
        ----------
        n : int
            Number of equaves to shift (negative shifts down).

        Returns
        -------
        ChordSequence
        """
        return ChordSequence([ch.equave_shift(n) for ch in self._chords])

    def folded(self, lo=None, hi=None) -> 'ChordSequence':
        """
        Return a new sequence with each chord folded into ``[lo, hi]``.

        Parameters
        ----------
        lo, hi : optional
            Register bounds, as in :func:`~klotho.tonos.chords.voice_leading.fold`.

        Returns
        -------
        ChordSequence
        """
        from .voice_leading import fold
        return ChordSequence([fold(chord, lo, hi) for chord in self._chords])

    def voice_led(self, lo=None, hi=None, *, voices=None, anchor=None,
                  doubling='harmonic') -> 'ChordSequence':
        """
        Return a new sequence voice-led with assignment-based minimal motion.

        Each transition solves an optimal assignment between the previous
        sounded voicing and the incoming chord's candidate placements
        inside ``[lo, hi]``, holding common tones and minimizing total
        log-frequency motion.

        Parameters
        ----------
        lo, hi : optional
            Register bounds, as in :func:`~klotho.tonos.chords.voice_leading.voice_lead`.
        voices : int or None, optional
            Lock the texture to a fixed voice count, completing smaller
            chords through doublings.
        anchor : int or iterable of int, optional
            Chords that pass through verbatim (exempt from bounds); the
            rest voice-lead smoothly to and from them.
        doubling : {'harmonic', 'nearest'} or int or iterable of int, optional
            Doubling policy for ``voices=``; see
            :func:`~klotho.tonos.chords.voice_leading.voice_lead`.

        Returns
        -------
        ChordSequence
        """
        from .voice_leading import voice_lead
        return ChordSequence(voice_lead(self._chords, lo, hi, voices=voices,
                                        anchor=anchor, doubling=doubling))

    def __repr__(self) -> str:
        return f"ChordSequence({len(self._chords)} chords)"
    
    def __str__(self) -> str:
        return f"ChordSequence({len(self._chords)} chords)"
