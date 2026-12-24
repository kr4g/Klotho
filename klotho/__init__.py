"""
Klotho: A comprehensive toolkit for computational music.

From the Greek "Κλωθώ" (Klotho), one of the three Fates who spins the thread of life.
This library weaves together various aspects of musical computation.

Submodules:
- topos:   Abstract mathematical and structural foundations
- chronos: Temporal and rhythm structures
- tonos:   Tonal systems, pitches, scales, and harmony
- dynatos: Expression, dynamics, and envelopes
- thetos:  Compositional parameters and instrumentation
- semeios: Visualization, notation, and representation
- utils:   General utilities and helper functions
"""
from . import topos
from . import chronos
from . import tonos
from . import dynatos
from . import thetos
from . import semeios
from . import utils

from .topos.graphs import GraphCore, Graph, Tree, Lattice, Group

from .semeios.visualization import plot

from .utils.playback.player import play
from .utils.playback.supersonic.offline import render
from .utils.playback._config import set_audio_engine, get_audio_engine
from .utils.playback.supersonic import register_synthdef, register_compiled_file
from .utils.playback.supersonic.samples import register_sample
from .utils.fetch import fetch_samples, upload_samples

__all__ = [
    'topos', 'chronos', 'tonos', 'dynatos', 'thetos', 'semeios', 'utils',
    'plot', 'play', 'render', 'set_audio_engine', 'get_audio_engine',
    'register_synthdef', 'register_compiled_file', 'register_sample', 'fetch_samples', 'upload_samples',
    'GraphCore', 'Graph', 'Tree', 'Lattice', 'Group',
]

__version__ = '11.0.0'