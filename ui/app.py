"""The main window: wires storage, panels, canvas and input handling together."""

import copy
import logging
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from config.config import (COLOR_PALETTE, DEFAULT_CLASSES, DRAW_MODE_RECT, RESIZE_DEBOUNCE_MS, THEMES)
from data import annotation_ops
from data.history import UndoRedoStack
from data.storage_manager import StorageManager
from ui import theme
from ui.canvas_manager import CanvasManager, load_display_image
from ui.dialogs import AugmentationDialog, SplitDialog
from ui.file_panel import FilePanel
from ui.input_controller import InputController
from ui.label_panel import LabelPanel
from ui.layout_manager import LayoutManager
from ui.txt_editor import TxtEditor
from ui.window_utils import center_window

log = logging.getLogger(__name__)

WINDOW_TITLE = "YOLO Real-time Unified Annotator - yolo-markr"
WINDOW_SIZE = (1420, 900)


class YoloAnnotatorApp:
    """Holds the annotation state of the loaded image and coordinates the UI parts."""

    def __init__(self, root):
        self.root = root
        self.root.title(WINDOW_TITLE)
        center_window(self.root, *WINDOW_SIZE)

        self.current_theme = "dark"
        self.root.configure(bg=self.colors["bg_main"])
        self.style = ttk.Style()
        theme.init_ttk_theme(self.style)
        theme.configure_radiobutton(self.style, self.colors)

        self.storage = StorageManager()
        self.history = UndoRedoStack()
        self.draw_mode = DRAW_MODE_RECT
        self.mode_var = tk.StringVar(master=root, value=DRAW_MODE_RECT)

        # State of the loaded image
        self.current_img_name = None  # saves always target this image, never a list position
        self.orig_image = None
        self.annotations = []
        self.skipped_lines = []  # unparsable label lines with their positions (see StorageManager.load_label_state)
        self.selected_ann_idx = None
        self.copied_annotation = None
        self._warned_unparsable = set()
        self._resize_job = None

        self._build_ui()
        self.input = InputController(self)
        self.input.bind()
        self.canvas.bind("<Configure>", self._schedule_resize)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        commands = {
            "toggle_theme": self.toggle_theme, "select_directory": self.select_directory,
            "open_augmentation_dialog": self.open_augmentation_dialog, "open_split_dialog": self.open_split_dialog,
            "change_mode": self.change_mode, "prev_image": self.prev_image, "next_image": self.next_image,
            "add_label": lambda: self.label_panel.add_label(), "edit_label": lambda: self.label_panel.edit_label(),
            "remove_label": lambda: self.label_panel.remove_label(),
        }
        self.layout = LayoutManager(self.root, commands, self.mode_var, self.colors)
        self.layout.build_ui()
        self.canvas = self.layout.canvas
        self.file_listbox = self.layout.file_listbox
        self.class_listbox = self.layout.class_listbox

        self.canvas_mgr = CanvasManager(self.canvas, self.colors)
        self.file_panel = FilePanel(
            self.root, self.storage,
            (self.file_listbox, self.layout.ent_search, self.layout.cmb_filter, self.layout.lbl_file_count),
            self.colors, on_select=self.load_image, current_name=lambda: self.current_img_name)
        self.label_panel = LabelPanel(self.storage, self.class_listbox, self.choose_class, self.redraw)
        self.txt_editor = TxtEditor(self.root, self.layout.txt_display, self.storage, self._on_txt_applied)

    @property
    def colors(self):
        return THEMES[self.current_theme]

    @property
    def current_class_idx(self):
        return self.label_panel.current_idx

    def class_color(self):
        return COLOR_PALETTE[self.current_class_idx % len(COLOR_PALETTE)]

    # --- theme and mode -----------------------------------------------------------------

    def toggle_theme(self):
        self.current_theme = "light" if self.current_theme == "dark" else "dark"
        self.root.configure(bg=self.colors["bg_main"])
        theme.configure_radiobutton(self.style, self.colors)
        self.layout.refresh_theme(self.colors)
        self.canvas_mgr.set_theme(self.colors)
        self.file_panel.set_colors(self.colors)
        self.file_panel.refresh(self.current_img_name)
        self.redraw()

    def change_mode(self):
        self.draw_mode = self.mode_var.get()
        self.input.reset()
        self.redraw()

    # --- drawing ------------------------------------------------------------------------

    def draw_annotations(self):
        self.canvas_mgr.draw_annotations(self.annotations, self.selected_ann_idx, self.label_panel.classes)

    def redraw(self, mouse_pos=None):
        """Repaints shapes and the unfinished polygon (the image itself is left alone)."""
        self.canvas_mgr.draw_all(self.annotations, self.selected_ann_idx, self.input.poly_points,
                                 self.current_class_idx, mouse_pos, self.label_panel.classes)

    def render_canvas_image(self):
        """Redraws the visible image part for the current zoom / pan, then the shapes."""
        if self.orig_image is None:
            return
        self.canvas_mgr.render_image()
        self.redraw()

    def _fit_view(self):
        cw, ch = self.canvas_mgr.canvas_size()
        iw, ih = self.orig_image.size
        self.canvas_mgr.update_scales(cw, ch, iw, ih)

    def _schedule_resize(self, event=None):
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(RESIZE_DEBOUNCE_MS, self._on_resized)

    def _on_resized(self):
        self._resize_job = None
        if self.orig_image is not None:
            self._fit_view()
            self.render_canvas_image()

    # --- folder and image loading -------------------------------------------------------

    def select_directory(self):
        selected = filedialog.askdirectory()
        if not selected:
            return
        self.sync_editor()
        try:
            self.storage.setup_directories(selected)  # leaves the previous folder active if it fails
        except OSError as error:
            log.exception("Could not open folder")
            messagebox.showerror("Cannot open folder", f"The folder could not be opened:\n{error.strerror or error}")
            return
        self._clear_image_state()
        # Without a classes.txt the defaults apply; classes of the previous folder must not leak over.
        self.label_panel.set_classes(self._read_classes() or DEFAULT_CLASSES)
        self.file_panel.refresh()
        if self.file_panel.filtered_files:
            self.load_image(self.file_panel.filtered_files[0])

    def _read_classes(self):
        try:
            return self.storage.load_classes()
        except OSError as error:
            log.exception("Could not read classes.txt")
            messagebox.showerror("Cannot read classes", f"classes.txt could not be read:\n{error.strerror or error}")
            return None

    def _clear_image_state(self):
        self.current_img_name = None
        self.orig_image = None
        self.annotations = []
        self.skipped_lines = []
        self.selected_ann_idx = None
        self.history.clear()
        self.input.reset()
        self.txt_editor.clear()
        self.canvas_mgr.set_image(None)
        self.canvas.delete("all")

    def load_image(self, name):
        """Loads an image and its labels; on failure the previous image stays active."""
        self.sync_editor()
        try:
            image = load_display_image(self.storage.image_path(name))
            annotations, skipped = self.storage.load_label_state(name, *image.size)
        except Exception as error:  # a broken file must never take the app down
            log.exception("Could not load %s", name)
            messagebox.showerror("Cannot open image", f"'{name}' could not be loaded:\n{error}")
            self.file_panel.select_name(self.current_img_name)
            return False

        self.current_img_name = name
        self.orig_image = image
        self.annotations = annotations
        self.skipped_lines = skipped
        self.selected_ann_idx = None
        self.history.clear()
        self.input.reset()
        self.canvas_mgr.set_image(image)
        self.canvas_mgr.reset_view()
        self._fit_view()
        self.render_canvas_image()
        self.txt_editor.show(name)
        self.file_panel.select_name(name)
        self._warn_unparsable_once(name, len(skipped))
        return True

    def _warn_unparsable_once(self, name, count):
        key = self.storage.label_path(name)  # names repeat across folders, paths do not
        if count and key not in self._warned_unparsable:
            self._warned_unparsable.add(key)
            messagebox.showwarning(
                "Unreadable label lines",
                f"{count} line(s) in the label file of '{name}' could not be interpreted.\n"
                "They are kept unchanged in the file when you save, and stay visible in the text editor.")

    def next_image(self):
        self._step_image(+1)

    def prev_image(self):
        self._step_image(-1)

    def _step_image(self, step):
        name = self.file_panel.neighbor(self.current_img_name, step)
        if name is not None and self.load_image(name):
            self.file_panel.select_name(name, see=True)

    # --- saving -------------------------------------------------------------------------

    def sync_editor(self):
        """Applies a text edit that is still waiting for its debounce timer."""
        self.txt_editor.flush()

    def commit_change(self):
        """Saves the annotations of the loaded image and brings preview, list and canvas up to date."""
        name = self.current_img_name
        if name is None or self.orig_image is None:
            return
        try:
            self.skipped_lines = self.storage.save_labels(
                name, self.annotations, *self.orig_image.size, skipped=self.skipped_lines)
        except OSError as error:
            log.exception("Could not save labels of %s", name)
            messagebox.showerror("Save failed", f"The labels of '{name}' could not be saved:\n{error.strerror or error}")
        self.txt_editor.show(name)
        self.file_panel.update_entry(name)
        self.redraw()

    def _on_txt_applied(self, name):
        """The editor text was written to disk: re-read the annotations from it."""
        self.file_panel.update_entry(name)
        if name != self.current_img_name or self.orig_image is None:
            return
        try:
            edited, skipped = self.storage.load_label_state(name, *self.orig_image.size)
        except OSError as error:
            log.exception("Could not re-read labels of %s", name)
            messagebox.showerror("Read failed", f"The labels of '{name}' could not be read:\n{error.strerror or error}")
            return
        if edited != self.annotations or skipped != self.skipped_lines:
            # Without this snapshot, undo would jump to a state from before the typed edit and overwrite it.
            self.save_history_state()
            self.annotations = edited
            self.skipped_lines = skipped
        if self.selected_ann_idx is not None and self.selected_ann_idx >= len(self.annotations):
            self.selected_ann_idx = None
        self.redraw()

    # --- annotation editing -------------------------------------------------------------

    def save_history_state(self):
        """Snapshots the annotations and unparsable lines before a modification (enables undo)."""
        self.history.push(self._current_state())

    def _current_state(self):
        return self.annotations, self.skipped_lines

    def add_annotation(self, annotation):
        self.save_history_state()
        self.annotations.append(annotation)
        self.commit_change()

    def delete_in_box(self, box):
        """Batch delete: removes every annotation whose center lies inside the box."""
        self.save_history_state()
        self.annotations = annotation_ops.remove_in_box(self.annotations, box)
        self.selected_ann_idx = None
        self.commit_change()

    def select_annotation(self, idx):
        self.selected_ann_idx = idx
        self.label_panel.select(self.annotations[idx]["class_idx"])
        self.draw_annotations()

    def choose_class(self, idx):
        """Makes `idx` the current class; a selected annotation takes the new class too."""
        self.label_panel.select(idx)
        selected = self.selected_ann_idx
        if selected is not None and self.annotations[selected]["class_idx"] != idx:
            self.save_history_state()
            self.annotations[selected]["class_idx"] = idx
            self.commit_change()
        else:
            self.redraw()

    def choose_class_by_key(self, idx):
        if idx < len(self.label_panel.classes):
            self.choose_class(idx)

    def _restore_snapshot(self, snapshot):
        if snapshot is None:
            return
        self.annotations, self.skipped_lines = snapshot
        self.selected_ann_idx = None
        self.input.reset()
        self.commit_change()

    def undo(self, event=None):
        self._restore_snapshot(self.history.undo(self._current_state()))

    def redo(self, event=None):
        self._restore_snapshot(self.history.redo(self._current_state()))

    def copy_selected_annotation(self, event=None):
        """Remembers the selected shape for pasting."""
        if self.selected_ann_idx is not None and self.selected_ann_idx < len(self.annotations):
            self.copied_annotation = copy.deepcopy(self.annotations[self.selected_ann_idx])

    def paste_selected_annotation(self, event=None):
        """Adds a slightly shifted copy of the remembered shape, kept inside the image."""
        if self.copied_annotation and self.orig_image is not None:
            self.save_history_state()
            self.annotations.append(annotation_ops.paste_annotation(self.copied_annotation, *self.orig_image.size))
            self.selected_ann_idx = len(self.annotations) - 1
            self.commit_change()

    def delete_selected_annotation(self, event=None):
        if self.selected_ann_idx is None or self.selected_ann_idx >= len(self.annotations):
            return
        self.save_history_state()
        self.annotations.pop(self.selected_ann_idx)
        self.selected_ann_idx = None
        self.commit_change()

    # --- dialogs ------------------------------------------------------------------------

    def _has_folder(self):
        if not self.storage.image_dir:
            messagebox.showwarning("Warning", "Please select a working directory first!")
            return False
        return True

    def open_augmentation_dialog(self):
        if self._has_folder():
            AugmentationDialog(self.root, self.storage, self.style, self.colors)

    def open_split_dialog(self):
        if self._has_folder():
            SplitDialog(self.root, self.storage, self.label_panel.classes, self.colors)

    def on_close(self):
        self.sync_editor()
        self.root.destroy()
