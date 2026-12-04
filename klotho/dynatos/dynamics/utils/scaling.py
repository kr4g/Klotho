"""
Psychoacoustic frequency-amplitude scaling utilities.

This module provides functions for scaling amplitude based on frequency
and loudness according to psychoacoustic principles, accounting for
human perception of sound at different frequencies and levels.
"""

import math

import numpy as np
from klotho.utils.lazy import LazyModule
from .amplitude import dbamp

interpolate = LazyModule('scipy.interpolate')

__all__ = [
    'freq_amp_scale',
]

def freq_amp_scale(freq: float, db_level: float, min_db: float = -60) -> float:
    """
    Scale amplitude based on frequency and loudness according to psychoacoustic principles.
    
    Parameters
    ----------
    freq : float
        The frequency in Hz. Must be finite and non-negative.
    db_level : float
        The input level in dB. ``-inf`` is silence and scales to ``0.0``;
        NaN and ``+inf`` are refused.
    min_db : float, optional
        The minimum dB level in the dynamic range (default is -60). Must be
        finite and strictly negative: it is the FLOOR of a range whose ceiling
        is unity gain (0 dB).

    Returns
    -------
    float
        The perceptually scaled amplitude (linear scale).

    Raises
    ------
    ValueError
        If ``min_db`` is not a finite, strictly negative number. Zero divided
        by zero when the range width was computed; a positive floor was worse,
        because it inverted the range and the phon estimate built from it and
        returned a perfectly plausible number with no error anywhere.
        If ``freq`` is NaN, infinite or negative, or ``db_level`` is NaN or
        ``+inf``. A NaN or negative frequency used to come back as the 0.01
        floor of the scaling curve -- ``max(0.01, nan)`` is 0.01 -- a quiet,
        plausible amplitude 40 dB under the right one.
    """
    # `not (finite and < 0)` rather than `>= 0`: `nan >= 0` is False, so a
    # NaN floor used to pass this guard (RETRO-112).
    if not (math.isfinite(min_db) and min_db < 0):
        raise ValueError(
            f"min_db must be a finite, strictly negative number -- it is the "
            f"floor of a range whose ceiling is 0 dB; got {min_db}"
        )
    # A frequency's sign is a phase direction, not a pitch, the same way
    # ampdb refuses a negative amplitude; 0 Hz is finite and stays allowed.
    if not (math.isfinite(freq) and freq >= 0):
        raise ValueError(
            f"freq must be a finite, non-negative frequency in Hz; got {freq}"
        )
    # -inf dB is silence in this package (dbamp(-inf) == 0.0) and must keep
    # scaling to 0.0: an amplitude of 0 reaches here as ampdb(0) == -inf.
    if math.isnan(db_level) or db_level == math.inf:
        raise ValueError(
            f"db_level must be a real number below +inf (-inf, silence, is "
            f"allowed); got {db_level}"
        )

    range_db = abs(min_db)
    phon_level = 40 + ((db_level - min_db) / range_db) * 60
    
    frequencies = np.array([20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000], dtype=float)
    
    if phon_level <= 40:
        scaling_curve = np.array([0.2, 0.3, 0.5, 0.7, 0.9, 1.0, 1.0, 0.9, 0.7, 0.4], dtype=float)
    elif phon_level <= 70:
        scaling_curve = np.array([0.3, 0.45, 0.6, 0.8, 0.95, 1.0, 1.0, 0.95, 0.8, 0.5], dtype=float)
    else:
        scaling_curve = np.array([0.5, 0.6, 0.7, 0.85, 0.95, 1.0, 1.0, 0.95, 0.85, 0.6], dtype=float)
    
    spline = interpolate.CubicSpline(frequencies, scaling_curve, extrapolate=True)
    scaling_factor = max(0.01, float(spline(freq)))
    
    raw_amp = dbamp(db_level)
    return raw_amp * scaling_factor 