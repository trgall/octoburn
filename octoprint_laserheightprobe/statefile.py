# coding=utf-8
"""Writing a state file so that a reader finds the old file or the new one, never a part of one.

The plugin keeps its results as JSON files in its data folder: the height map, the print mesh
copy that must be put back, the rotary measurement, the obstacles, the calibrations. They used
to be opened for writing in place, so a power cut in the middle (routine at a head swap) left a
truncated file, which then read as "no such result".

write_json() writes the whole text to a temporary file beside the target, flushes it to the
disk and renames it over the target, which the file system does in one step. It raises when
any of that fails: whether a failure may be passed over is the caller's decision, never this
module's. Plain Python, no OctoPrint.
"""
from __future__ import absolute_import

import json
import os

TEMP_SUFFIX = ".part"


def write_json(path, data, indent=1, sync=True):
    """Replace the file at path with data as JSON, whole or not at all. Raises ValueError when
    data cannot be written as JSON (nothing is touched), OSError when the disk refuses.

    sync=False leaves out the flush to the disk (a reader still never sees part of a file; after
    a power cut the file may be the old one). For a file rewritten every few seconds from a
    thread that must not wait on a slow card."""
    try:
        text = json.dumps(data, indent=indent)       # before the file is touched: a failure here leaves all as it was
    except (TypeError, ValueError) as exception:
        raise ValueError("it cannot be written as JSON (%s)" % exception)
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    temp = path + TEMP_SUFFIX
    try:
        with open(temp, "w") as handle:
            handle.write(text)
            handle.flush()
            if sync:
                os.fsync(handle.fileno())            # on the disk before it takes the old file's place
        os.replace(temp, path)
    except Exception:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise
