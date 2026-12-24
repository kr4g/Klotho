"""
Thetos: A specialized module for working with musical parameters and instruments.

From the Greek "θέτος" (thetos) meaning "placed" or "set," this module
deals with the placement and configuration of musical parameters and instruments.
"""

from . import instruments
from . import parameters
from . import composition
from . import spatial

from .parameters import ParameterTree, ParameterField, Bind
from .instruments import Instrument, Effect, SynthDefInstrument, SynthDefFX, Kit, SynthDefKit, Ensemble
from .composition import CompositionalUnit, Parametron, Score, ScoreItem, Event, EventItem
from .composition import Parallel, dry, pre, over
from .spatial import SpeakerArray, BinauralCoefficients
from klotho.types import frequency, cent, midicent, midi, amplitude, decibel, real_onset, real_duration, metric_onset, metric_duration

__all__ = [
    'instruments',
    'parameters',
    'composition',
    'spatial',
    'ParameterTree',
    'ParameterField',
    'Bind',
    'Instrument',
    'Effect',
    'SynthDefFX',
    'Kit',
    'SynthDefKit',
    'Ensemble',
    'CompositionalUnit',
    'Parametron',
    'Score',
    'ScoreItem',
    'Event',
    'EventItem',
    'Parallel',
    'dry',
    'pre',
    'over',
    'SpeakerArray',
    'BinauralCoefficients',
    'frequency', 
    'cent', 
    'midicent', 
    'midi',
    'amplitude', 
    'decibel', 
    'real_onset', 
    'real_duration',
    'metric_onset',
    'metric_duration',
] 