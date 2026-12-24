"""
Composition: A specialized module for working with compositional structures.

This module provides tools for creating and manipulating composite musical structures
that span multiple domains (temporal, tonal, parametric, etc.).
"""

from .compositional import CompositionalUnit, Parametron, DistributionContext, PFieldContext
from .events import Event
from .score import Score, ScoreItem, EventItem
from .mixer import Parallel, dry, pre, over

__all__ = [
    'CompositionalUnit',
    'Parametron',
    'DistributionContext',
    'PFieldContext',
    'Score',
    'ScoreItem',
    'Event',
    'EventItem',
    'Parallel',
    'dry',
    'pre',
    'over',
]