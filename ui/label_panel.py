"""Right panel class list: add / edit / remove class names and keep the current class."""

import logging
import tkinter as tk
from tkinter import messagebox, simpledialog

from config.config import COLOR_PALETTE, DEFAULT_CLASSES

log = logging.getLogger(__name__)


class LabelPanel:
    """Owns the class names and the current class; persists changes to classes.txt."""

    def __init__(self, storage, listbox, on_class_picked, on_classes_changed):
        self.storage = storage
        self.listbox = listbox
        self.on_class_picked = on_class_picked
        self.on_classes_changed = on_classes_changed
        self.classes = list(DEFAULT_CLASSES)
        self.current_idx = 0
        self.listbox.bind("<<ListboxSelect>>", self._on_listbox_select)
        self.refresh_listbox()

    # --- state --------------------------------------------------------------------------

    def set_classes(self, classes):
        """Replaces the class list (e.g. after a folder change) and resets the current class."""
        self.classes = list(classes)
        self.current_idx = 0
        self.refresh_listbox()

    def select(self, idx):
        """Makes `idx` the current class and highlights it."""
        self.current_idx = idx
        self.listbox.selection_clear(0, tk.END)
        if idx < len(self.classes):  # an annotation may carry an id that has no class name
            self.listbox.selection_set(idx)

    def refresh_listbox(self):
        """Syncs the class names into the list with one color per class id."""
        self.listbox.delete(0, tk.END)
        for i, name in enumerate(self.classes):
            self.listbox.insert(tk.END, f" {i:2} : {name}")
            self.listbox.itemconfig(i, fg=COLOR_PALETTE[i % len(COLOR_PALETTE)])
        if self.current_idx < len(self.classes):
            self.listbox.selection_set(self.current_idx)

    def _on_listbox_select(self, event):
        selection = self.listbox.curselection()
        if selection:
            self.on_class_picked(selection[0])

    # --- editing ------------------------------------------------------------------------

    def _save(self):
        """Writes classes.txt; a failure is reported but the in-memory list stays usable."""
        try:
            self.storage.save_classes(self.classes)
        except OSError as error:
            log.exception("Could not save classes.txt")
            messagebox.showerror("Save failed", f"classes.txt could not be saved:\n{error.strerror or error}")

    def _ask_name(self, title, prompt, initial=""):
        """Asks for a class name; returns None if cancelled or empty (with a hint for empty input)."""
        name = simpledialog.askstring(title, prompt, initialvalue=initial)
        if name is None:
            return None
        name = name.strip()
        if not name:
            messagebox.showwarning("Invalid name", "The label name must not be empty.")
            return None
        return name

    def add_label(self):
        name = self._ask_name("New Label", "Label name:")
        if name:
            self.classes.append(name)
            self.refresh_listbox()
            self._save()

    def _current_is_listed(self):
        return 0 <= self.current_idx < len(self.classes)

    def edit_label(self):
        if not self._current_is_listed():
            return
        idx = self.current_idx
        name = self._ask_name("Edit Label", "New name:", self.classes[idx])
        if name:
            self.classes[idx] = name
            self.refresh_listbox()
            self._save()

    def remove_label(self):
        if len(self.classes) <= 1 or not self._current_is_listed() or not self._confirm_removal(self.current_idx):
            return
        self.classes.pop(self.current_idx)
        self.current_idx = 0
        self.refresh_listbox()
        self._save()
        self.on_classes_changed()

    def _confirm_removal(self, idx):
        """Asks before removing a class that existing label files may still refer to."""
        try:
            in_use = self.storage.count_files_using_class_from(idx) if self.storage.labels_dir else 0
        except OSError as error:
            log.exception("Could not scan the label files")
            return messagebox.askyesno("Remove label", f"The label files could not be checked ({error.strerror or error}).\n\nRemove the label anyway?",
                                       icon=messagebox.WARNING, default=messagebox.NO)
        if not in_use:
            return True
        return messagebox.askyesno(
            "Remove label",
            f"{in_use} label file(s) in this folder use class ID {idx} or a higher ID.\n\n"
            f"Removing '{self.classes[idx]}' shifts the IDs of the following classes in classes.txt, "
            "but the existing label files are NOT modified, so their IDs will point to different names afterwards.\n\n"
            "Remove the label anyway?",
            icon=messagebox.WARNING, default=messagebox.NO)
