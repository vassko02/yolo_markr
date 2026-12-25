"""Characterization tests for the annotation actions of the app (ui/app.py).

The app object is built with object.__new__ (no Tk root, no __init__), and the
Tk-dependent collaborators are replaced by stubs.
"""

from types import SimpleNamespace

import pytest

import main
from config.config import DRAW_MODE_RECT
from data.history import UndoRedoStack


@pytest.fixture
def app():
    a = object.__new__(main.YoloAnnotatorApp)
    a.annotations = []
    a.skipped_lines = []
    a.history = UndoRedoStack()
    a.copied_annotation = None
    a.selected_ann_idx = None
    a.orig_image = SimpleNamespace(size=(1000, 1000))  # pasting is clamped to the image size
    a.saved = 0
    a.commit_change = lambda: setattr(a, "saved", a.saved + 1)
    return a


def test_history_push_clears_redo_and_deep_copies(app):
    app.annotations = [{"type": "rectangle", "class_idx": 0, "points": [1, 2, 3, 4]}]
    app.history.redo_stack.append(["x"])
    app.save_history_state()
    app.annotations[0]["points"][0] = 99
    assert app.history.undo_stack[0][0][0]["points"][0] == 1
    assert app.history.redo_stack == []


def test_history_limited_to_50(app):
    for i in range(60):
        app.annotations = [i]
        app.save_history_state()
    assert len(app.history.undo_stack) == 50
    assert app.history.undo_stack[0][0] == [10] and app.history.undo_stack[-1][0] == [59]


def test_copy_without_selection_does_nothing(app):
    app.copy_selected_annotation()
    assert app.copied_annotation is None


def test_copy_is_deep(app):
    app.annotations = [{"type": "rectangle", "class_idx": 0, "points": [0, 0, 10, 10]}]
    app.selected_ann_idx = 0
    app.copy_selected_annotation()
    app.annotations[0]["points"][0] = 5
    assert app.copied_annotation["points"][0] == 0


def test_paste_rectangle_shifts_by_ten_percent_of_size(app):
    app.copied_annotation = {"type": DRAW_MODE_RECT, "class_idx": 1, "points": [10, 20, 30, 60]}
    app.paste_selected_annotation()
    assert app.annotations[-1]["points"] == pytest.approx([12, 24, 32, 64])
    assert app.selected_ann_idx == 0
    assert app.saved == 1 and len(app.history.undo_stack) == 1


def test_paste_polygon_shifts_five_pixels(app):
    app.copied_annotation = {"type": "polygon", "class_idx": 1, "points": [0, 0, 10, 0, 5, 10]}
    app.paste_selected_annotation()
    assert app.annotations[-1]["points"] == [5, 5, 15, 5, 10, 15]


def test_paste_without_buffer_or_image_is_noop(app):
    app.paste_selected_annotation()
    assert app.annotations == [] and app.saved == 0
    app.copied_annotation = {"type": DRAW_MODE_RECT, "class_idx": 0, "points": [0, 0, 1, 1]}
    app.orig_image = None
    app.paste_selected_annotation()
    assert app.annotations == []


def test_tk_root_smoke():
    """Tk-dependent: the module-level app can be instantiated only with a display."""
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk root cannot be created in this environment")
    root.withdraw()
    try:
        app = main.YoloAnnotatorApp(root)
        assert app.annotations == []
    finally:
        root.destroy()
