"""Display-only smoothing helpers for VLFscope SID history."""
import math
from collections import defaultdict
import numpy as np


def smooth_sid_samples(rows, window_minutes):
    """Return time-binned median values with a 3-bin median smoother.

    `rows` is an iterable of (unix_timestamp, amplitude_dbfs) pairs.
    The original SQLite samples are never changed. Empty time bins remain gaps
    so the graph does not draw across missing recording periods.
    """
    width = max(1, int(window_minutes)) * 60.0
    bins = defaultdict(list)
    for timestamp, amplitude in rows:
        timestamp = float(timestamp)
        amplitude = float(amplitude)
        if math.isfinite(timestamp) and math.isfinite(amplitude):
            bins[int(timestamp // width)].append(amplitude)

    if not bins:
        return [], []

    keys = sorted(bins)
    medians = {key: float(np.median(bins[key])) for key in keys}
    x_values, y_values = [], []
    for index, key in enumerate(keys):
        neighbors = [medians[k] for k in (key - 1, key, key + 1) if k in medians]
        value = float(np.median(neighbors))
        # Plot at the center of the time bin.
        x_values.append((key + 0.5) * width)
        y_values.append(value)
        # Insert a NaN break when there is a gap larger than one bin.
        if index + 1 < len(keys) and keys[index + 1] > key + 1:
            x_values.append(float("nan"))
            y_values.append(float("nan"))
    return x_values, y_values
