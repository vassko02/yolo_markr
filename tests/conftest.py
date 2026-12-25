"""Shared fixtures for the characterization tests."""

import os
import sys
import tkinter as tk

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from data.storage_manager import StorageManager  # noqa: E402


@pytest.fixture
def workspace(tmp_path):
    """A StorageManager bound to an empty temp image directory."""
    sm = StorageManager()
    sm.setup_directories(str(tmp_path))
    return sm


@pytest.fixture
def make_image():
    """Factory creating a small RGB image with a bright block at a known place."""

    def _make(path, size=(40, 20)):
        img = Image.new("RGB", size, (10, 10, 10))
        img.putpixel((0, 0), (255, 0, 0))  # asymmetric marker, top-left
        img.save(path)
        return str(path)

    return _make


@pytest.fixture(scope="session")
def tk_root():
    """One hidden Tk root for all GUI tests (repeatedly creating interpreters is flaky on Windows)."""
    error = None
    for _ in range(3):  # the first Tk() after another interpreter was destroyed can fail spuriously
        try:
            root = tk.Tk()
            break
        except tk.TclError as exc:
            error = exc
    else:
        pytest.skip(f"Tk root cannot be created in this environment: {error}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def clean_tk_root(tk_root):
    """The shared root with everything a previous test built on it removed."""
    yield tk_root
    for job in tk_root.tk.splitlist(tk_root.tk.call("after", "info")):
        tk_root.after_cancel(job)
    for child in tk_root.winfo_children():
        child.destroy()
    for sequence in tk_root.bind():
        tk_root.unbind(sequence)
    tk_root.protocol("WM_DELETE_WINDOW", "")
