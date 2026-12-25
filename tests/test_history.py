"""Unit tests for data/history.py."""

from data.history import UndoRedoStack


def ann(x):
    return [{"type": "rectangle", "class_idx": 0, "points": [x, 0, x + 1, 1]}]


def test_undo_without_history_returns_none():
    assert UndoRedoStack().undo(ann(0)) is None
    assert UndoRedoStack().redo(ann(0)) is None


def test_undo_redo_roundtrip():
    h = UndoRedoStack()
    h.push(ann(1))  # state before the edit
    current = ann(2)
    previous = h.undo(current)
    assert previous == ann(1)
    assert h.redo(previous) == ann(2)


def test_push_deep_copies_and_clears_redo():
    h = UndoRedoStack()
    state = ann(1)
    h.push(state)
    state[0]["points"][0] = 99
    assert h.undo_stack[0][0]["points"][0] == 1
    h.redo_stack.append("stale")
    h.push(ann(3))
    assert h.redo_stack == []


def test_limit_drops_oldest():
    h = UndoRedoStack(limit=3)
    for i in range(5):
        h.push(ann(i))
    assert [s[0]["points"][0] for s in h.undo_stack] == [2, 3, 4]


def test_default_limit_is_50():
    h = UndoRedoStack()
    for i in range(60):
        h.push(ann(i))
    assert len(h.undo_stack) == 50


def test_undo_stores_snapshot_not_reference_for_redo():
    h = UndoRedoStack()
    h.push(ann(1))
    current = ann(2)
    h.undo(current)
    current[0]["points"][0] = 77
    assert h.redo_stack[0][0]["points"][0] == 2


def test_clear():
    h = UndoRedoStack()
    h.push(ann(1))
    h.undo(ann(2))
    h.clear()
    assert h.undo_stack == [] and h.redo_stack == []
