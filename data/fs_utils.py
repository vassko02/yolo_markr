"""Crash-safe file writing helpers.

Every write goes to a temporary file in the destination folder first and is then moved into
place with os.replace, so an interrupted write can never leave a half-written (or emptied)
label file behind.
"""

import contextlib
import os
import shutil
import tempfile

_TEMP_SUFFIX = ".tmp"
_NEW_FILE_MODE = 0o644


def _make_temp_path(dest_path):
    """Creates an empty temp file next to dest_path and returns its path."""
    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    fd, temp_path = tempfile.mkstemp(dir=dest_dir, prefix=".", suffix=_TEMP_SUFFIX)
    os.close(fd)
    return temp_path


def _copy_permissions(dest_path, temp_path):
    """mkstemp creates private files; keep the permissions of the file being replaced."""
    if os.path.exists(dest_path):
        shutil.copymode(dest_path, temp_path)
    else:
        os.chmod(temp_path, _NEW_FILE_MODE)


def atomic_write_with(dest_path, write_temp):
    """Runs write_temp(temp_path), then atomically moves the result over dest_path.

    The temp file has a ".tmp" suffix, so writers that guess a format from the name must be told it.
    """
    temp_path = _make_temp_path(dest_path)
    try:
        write_temp(temp_path)
        _copy_permissions(dest_path, temp_path)
        os.replace(temp_path, dest_path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp_path)
        raise


def atomic_write_text(path, text):
    """Writes text (UTF-8, surrogateescape so undecodable bytes round-trip) atomically."""
    def write_temp(temp_path):
        with open(temp_path, "w", encoding="utf-8", errors="surrogateescape") as handle:
            handle.write(text)

    atomic_write_with(path, write_temp)


def atomic_copy(src_path, dest_path):
    """Copies a file (with metadata) to dest_path atomically."""
    atomic_write_with(dest_path, lambda temp_path: shutil.copy2(src_path, temp_path))
