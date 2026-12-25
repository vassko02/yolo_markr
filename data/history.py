"""Bounded undo / redo history of editing states (no Tk dependency)."""

import copy

from config.config import UNDO_LIMIT


class UndoRedoStack:
    """Snapshot based history; every snapshot is a deep copy of the state passed in
    (the app uses an (annotations, unparsable lines) pair)."""

    def __init__(self, limit=UNDO_LIMIT):
        self.limit = limit
        self.undo_stack = []
        self.redo_stack = []

    def push(self, annotations):
        """Records the state before a modification; a new edit invalidates the redo branch."""
        self._append_undo(copy.deepcopy(annotations))
        self.redo_stack.clear()

    def undo(self, current):
        """Returns the previous snapshot (or None) and keeps `current` for redo."""
        if not self.undo_stack:
            return None
        self.redo_stack.append(copy.deepcopy(current))
        return self.undo_stack.pop()

    def redo(self, current):
        """Returns the snapshot that was undone (or None) and keeps `current` for undo."""
        if not self.redo_stack:
            return None
        self._append_undo(copy.deepcopy(current))
        return self.redo_stack.pop()

    def clear(self):
        self.undo_stack.clear()
        self.redo_stack.clear()

    def _append_undo(self, snapshot):
        if len(self.undo_stack) >= self.limit:
            self.undo_stack.pop(0)
        self.undo_stack.append(snapshot)
