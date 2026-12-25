"""Left panel list of image files: search, status filter, labeled markers, selection by name."""

import tkinter as tk
from bisect import bisect_left

from config.config import SEARCH_DEBOUNCE_MS

LABELED_PREFIX = "✔ "
UNLABELED_PREFIX = "  "
FILTER_LABELED = "Labeled (✔)"
FILTER_UNLABELED = "Unlabeled"


class FilePanel:
    """Shows the filtered image list and keeps it in sync with the storage's labeled cache."""

    def __init__(self, root, storage, widgets, colors, on_select, current_name):
        self.root = root
        self.storage = storage
        self.listbox, self.search_entry, self.filter_combo, self.count_label = widgets
        self.colors = colors
        self.on_select = on_select
        self.current_name = current_name  # callable returning the name of the loaded image
        self.filtered_files = []
        self._applied_query = ""
        self._search_job = None

        self.listbox.bind("<<ListboxSelect>>", self._on_listbox_select)
        self.search_entry.bind("<KeyRelease>", self._schedule_refresh)
        self.filter_combo.bind("<<ComboboxSelected>>", lambda event: self.refresh(self.current_name()))

    def set_colors(self, colors):
        self.colors = colors

    # --- filtering ----------------------------------------------------------------------

    def _query(self):
        return self.search_entry.get().lower().strip()

    def _is_visible(self, name, labeled, query, status):
        if status == FILTER_LABELED and not labeled:
            return False
        if status == FILTER_UNLABELED and labeled:
            return False
        return not query or query in name.lower()

    def _row_text(self, name):
        return (LABELED_PREFIX if self.storage.is_labeled(name) else UNLABELED_PREFIX) + name

    def refresh(self, selected_name=None):
        """Rebuilds the list from the storage; the selection is restored by file name."""
        query, status = self._query(), self.filter_combo.get()
        self._applied_query = query
        is_labeled = self.storage.is_labeled
        self.filtered_files = [name for name in self.storage.image_files
                               if self._is_visible(name, is_labeled(name), query, status)]

        self.listbox.delete(0, tk.END)
        if self.filtered_files:
            self.listbox.insert(tk.END, *[self._row_text(name) for name in self.filtered_files])
        for idx, name in enumerate(self.filtered_files):
            if is_labeled(name):
                self.listbox.itemconfig(idx, fg=self.colors["accent_green"])

        self.count_label.config(text=f"Filtered: {len(self.filtered_files)} / Total: {len(self.storage.image_files)}")
        self.select_name(selected_name)

    def _schedule_refresh(self, event=None):
        """Debounced search; key presses that do not change the query (arrows, modifiers) are ignored."""
        if self._query() == self._applied_query:
            return
        if self._search_job is not None:
            self.root.after_cancel(self._search_job)
        self._search_job = self.root.after(SEARCH_DEBOUNCE_MS, self._run_scheduled_refresh)

    def _run_scheduled_refresh(self):
        self._search_job = None
        self.refresh(self.current_name())

    # --- single rows --------------------------------------------------------------------

    def _index_of(self, name):
        idx = bisect_left(self.filtered_files, name)
        if idx < len(self.filtered_files) and self.filtered_files[idx] == name:
            return idx
        return None

    def update_entry(self, name):
        """Refreshes one image after a save: only that row changes, unless the filter membership does."""
        idx = self._index_of(name)
        should_show = self._is_visible(name, self.storage.is_labeled(name), self._applied_query, self.filter_combo.get())
        if should_show != (idx is not None):
            self.refresh(name)
            return
        if idx is None:
            return
        text = self._row_text(name)
        if self.listbox.get(idx) == text:
            return
        was_selected = self.listbox.selection_includes(idx)
        self.listbox.delete(idx)
        self.listbox.insert(idx, text)
        if self.storage.is_labeled(name):
            self.listbox.itemconfig(idx, fg=self.colors["accent_green"])
        if was_selected:
            self.listbox.selection_set(idx)

    # --- selection ----------------------------------------------------------------------

    def selected_name(self):
        selection = self.listbox.curselection()
        return self.filtered_files[selection[0]] if selection else None

    def select_name(self, name, see=False):
        """Highlights the image with this name (if it is listed); clears the highlight otherwise."""
        self.listbox.selection_clear(0, tk.END)
        idx = self._index_of(name) if name is not None else None
        if idx is not None:
            self.listbox.selection_set(idx)
            if see:
                self.listbox.see(idx)

    def neighbor(self, name, step):
        """Name of the listed image before (-1) or after (+1) `name`, even if `name` is filtered out."""
        files = self.filtered_files
        if name is None:
            return files[0] if step > 0 and files else None
        idx = bisect_left(files, name)
        present = idx < len(files) and files[idx] == name
        target = idx + step if present else (idx if step > 0 else idx - 1)
        return files[target] if 0 <= target < len(files) else None

    def _on_listbox_select(self, event):
        name = self.selected_name()
        if name is not None:
            self.on_select(name)
