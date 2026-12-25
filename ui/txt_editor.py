"""The editable YOLO text view: debounced, focus-aware saving of what the user types."""

import logging
import tkinter as tk
from tkinter import messagebox

from config.config import TXT_SAVE_DEBOUNCE_MS

log = logging.getLogger(__name__)


class TxtEditor:
    """Writes edits to the label file after a short pause or when the editor loses focus.

    The text is stored exactly as typed (including lines this tool cannot parse), so the editor
    can never drop data; `on_applied(name)` lets the app re-read the annotations afterwards.
    """

    def __init__(self, root, widget, storage, on_applied):
        self.root = root
        self.widget = widget
        self.storage = storage
        self.on_applied = on_applied
        self._shown_name = None    # image whose label file the editor currently displays
        self._pending_name = None  # image with an edit that is not yet on disk
        self._timer = None
        widget.bind("<<Modified>>", self._on_modified)
        widget.bind("<FocusOut>", lambda event: self.flush())

    def show(self, name):
        """Displays the label file of `name`; this does not count as a user edit."""
        self._cancel_timer()
        self._pending_name = None
        self._shown_name = name
        self._set_text(self.storage.get_txt_content(name) if name else "")

    def clear(self):
        self._cancel_timer()
        self._pending_name = None
        self._shown_name = None
        self._set_text("")

    def _set_text(self, text):
        self.widget.delete("1.0", tk.END)
        self.widget.insert(tk.END, text)
        self.widget.edit_modified(False)

    def _on_modified(self, event):
        if not self.widget.edit_modified():
            return
        self.widget.edit_modified(False)
        if self._shown_name is None:
            return
        self._pending_name = self._shown_name
        self._cancel_timer()
        self._timer = self.root.after(TXT_SAVE_DEBOUNCE_MS, self.flush)

    def _cancel_timer(self):
        if self._timer is not None:
            self.root.after_cancel(self._timer)
            self._timer = None

    def flush(self):
        """Saves a pending edit right now (also called before the image or folder changes)."""
        self._cancel_timer()
        name, self._pending_name = self._pending_name, None
        if name is None:
            return
        text = self.widget.get("1.0", "end-1c")
        try:
            self.storage.save_raw_text(name, text)
        except OSError as error:
            log.exception("Could not save label text for %s", name)
            messagebox.showerror("Save failed", f"The label file of '{name}' could not be saved:\n{error.strerror or error}")
            return
        self.on_applied(name)
