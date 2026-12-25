"""Modal-style tool dialogs: data augmentation and dataset split / export."""

import logging
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from config.config import AUG_MULTIPLIER_MAX, AUG_MULTIPLIER_MIN
from data.augmenter import DataAugmenter
from data.dataset_generator import DatasetGenerator
from ui import theme
from ui.window_utils import center_window

log = logging.getLogger(__name__)

_CAPTION_FONT = ("Segoe UI", 9, "bold")
_STEP_DELAY_MS = 1  # gives the event loop a turn between two images


def rebalance_ratios(active, values):
    """Keeps train/val/test percentages at a sum of 100 after the `active` slider moved.

    The other two keep their mutual proportion (split evenly if both are 0); the second of them
    absorbs the rounding remainder. `values` maps "train"/"val"/"test" to integer percentages.
    """
    keys = ("train", "val", "test")
    remainder = 100 - values[active]
    first, second = [key for key in keys if key != active]
    result = dict(values)
    others_sum = values[first] + values[second]
    if remainder == 0:
        result[first] = result[second] = 0
    else:
        result[first] = round(remainder * (values[first] / others_sum)) if others_sum > 0 else round(remainder / 2)
        result[second] = remainder - result[first]
    return result


class _Dialog:
    """Shared window set-up: themed Toplevel, close handling and small widget factories."""

    def __init__(self, root, title, size, colors):
        self.root = root
        self.colors = colors
        self.closed = False
        self.win = tk.Toplevel(root)
        self.win.title(title)
        center_window(self.win, *size)
        self.win.resizable(False, False)
        self.win.configure(bg=colors["bg_panel"])
        self.win.protocol("WM_DELETE_WINDOW", self.close)

    def close(self):
        """Closing is safe at any time: scheduled steps check `closed` before touching widgets."""
        if not self.closed:
            self.closed = True
            self.win.destroy()

    def header(self, text):
        tk.Label(self.win, text=text, font=("Segoe UI", 12, "bold"), bg=self.colors["bg_panel"],
                 fg=self.colors["fg_label"]).pack(pady=10)

    def caption(self, text):
        tk.Label(self.win, text=text, bg=self.colors["bg_panel"], fg=self.colors["fg_sub"],
                 font=_CAPTION_FONT).pack(anchor=tk.W, padx=30, pady=(10, 0))

    def scale(self, **options):
        widget = tk.Scale(self.win, orient=tk.HORIZONTAL, bg=self.colors["bg_panel"], fg=self.colors["fg_label"],
                          highlightthickness=0, **options)
        widget.pack(fill=tk.X, padx=30, pady=5)
        return widget

    def action_button(self, text, command, accent, pady):
        button = tk.Button(self.win, text=text, command=command, bg=self.colors[accent], fg="white",
                           font=("Segoe UI", 10, "bold"), bd=0, pady=10, cursor="hand2")
        button.pack(fill=tk.X, padx=30, pady=pady)
        return button


class AugmentationDialog(_Dialog):
    """Options window plus a progress loop that augments one image per event-loop turn."""

    def __init__(self, root, storage, style, colors):
        super().__init__(root, "Dataset Augmentation Options", (450, 650), colors)
        self.storage = storage
        self._files = []
        self._position = 0
        self._generated = 0
        self._failures = []
        self._options = {}
        self._build(style)

    def _build(self, style):
        self.header("Data Augmentation Settings")
        theme.configure_dialog_styles(style, self.colors)
        self._build_checkboxes()
        self._build_variance_scales()
        self._build_multiplier()
        self._build_progress()

    def _build_checkboxes(self):
        self.var_labels_too = tk.BooleanVar(value=True)
        self.var_flip_h = tk.BooleanVar(value=False)
        self.var_flip_v = tk.BooleanVar(value=False)
        self.var_rotate = tk.BooleanVar(value=False)
        self._geometry_checks = []
        for text, variable, is_geometry in (
                ("Augment Labels together with Images", self.var_labels_too, False),
                ("Horizontal Flip (Left-Right)", self.var_flip_h, True),
                ("Vertical Flip (Top-Bottom)", self.var_flip_v, True),
                ("Orthogonal Rotation (Random 90°, 180°, 270°)", self.var_rotate, True)):
            check = ttk.Checkbutton(self.win, text=text, variable=variable, style="Aug.TCheckbutton",
                                    command=self._sync_geometry_state)
            check.pack(anchor=tk.W, padx=30, pady=5)
            if is_geometry:
                self._geometry_checks.append(check)

    def _build_variance_scales(self):
        self.caption("Max Brightness Variance (e.g. 0.3 means 0.7x - 1.3x):")
        self.scale_bright = self.scale(from_=0.0, to=1.0, resolution=0.1)
        self.scale_bright.set(0.2)
        self.caption("Max Contrast Variance (e.g. 0.3 means 0.7x - 1.3x):")
        self.scale_contrast = self.scale(from_=0.0, to=1.0, resolution=0.1)
        self.scale_contrast.set(0.2)

    def _build_multiplier(self):
        self.caption("Augmentation Count per Image (Multiplier):")
        self.spin_count = tk.Spinbox(self.win, from_=AUG_MULTIPLIER_MIN, to=AUG_MULTIPLIER_MAX, width=5,
                                     font=("Segoe UI", 10))
        self.spin_count.pack(anchor=tk.W, padx=30, pady=5)

    def _build_progress(self):
        self.lbl_status = tk.Label(self.win, text="", bg=self.colors["bg_panel"], fg=self.colors["fg_label"],
                                   font=("Segoe UI", 9, "italic"), justify=tk.LEFT, wraplength=380)
        self.lbl_status.pack(fill=tk.X, padx=30, pady=(15, 5))
        self.progress = ttk.Progressbar(self.win, orient=tk.HORIZONTAL, length=300, mode="determinate",
                                        style="Modern.Horizontal.TProgressbar")
        self.progress.pack(fill=tk.X, padx=30, pady=(0, 10))
        self.btn_generate = self.action_button("🚀 Generate Augmented Dataset", self._start, "accent_green", 15)

    def _sync_geometry_state(self):
        """Flips and rotations need transformed labels, so they are off while labels are not augmented."""
        if self.var_labels_too.get():
            for check in self._geometry_checks:
                check.state(["!disabled"])
            return
        for variable in (self.var_flip_h, self.var_flip_v, self.var_rotate):
            variable.set(False)
        for check in self._geometry_checks:
            check.state(["disabled"])

    def _read_multiplier(self):
        """Validated multiplier, or None after telling the user what is wrong."""
        text = self.spin_count.get().strip()
        if text.isdecimal() and AUG_MULTIPLIER_MIN <= int(text) <= AUG_MULTIPLIER_MAX:
            return int(text)
        messagebox.showerror("Invalid multiplier",
                             f"The multiplier must be a whole number between {AUG_MULTIPLIER_MIN} and {AUG_MULTIPLIER_MAX}.",
                             parent=self.win)
        return None

    def _start(self):
        multiplier = self._read_multiplier()
        if multiplier is None:
            return
        if not self.storage.image_files:
            messagebox.showinfo("Augmentation", "The working folder contains no images.", parent=self.win)
            return
        self._options = {
            "labels_too": self.var_labels_too.get(),
            "flip_horizontal": self.var_flip_h.get(),
            "flip_vertical": self.var_flip_v.get(),
            "rotate_orthogonal": self.var_rotate.get(),
            "bright_var": self.scale_bright.get(),
            "contrast_var": self.scale_contrast.get(),
            "multiplier": multiplier,
        }
        self._files = list(self.storage.image_files)
        self._position = self._generated = 0
        self._failures = []
        self.progress["maximum"] = len(self._files)
        self.btn_generate.config(state=tk.DISABLED)
        self.win.after(_STEP_DELAY_MS, self._step)

    def _step(self):
        if self.closed:
            return
        if self._position >= len(self._files):
            self._finish()
            return
        name = self._files[self._position]
        self._position += 1
        self.lbl_status.config(text=f"Processing:\n{name}\n({self._position} / {len(self._files)})")
        self.progress["value"] = self._position
        self.win.update_idletasks()
        try:
            self._generated += DataAugmenter.augment_dataset(
                image_path=self.storage.image_path(name),
                label_path=self.storage.label_path(name),
                output_dir=self.storage.image_dir,
                options=self._options)
        except Exception as error:  # one bad image must not stop the whole run
            log.exception("Augmentation failed for %s", name)
            self._failures.append((name, error))
        self.win.after(_STEP_DELAY_MS, self._step)

    def _finish(self):
        if self._failures:
            name, error = self._failures[0]
            messagebox.showwarning(
                "Augmentation finished with errors",
                f"{self._generated} augmented image(s) written, {len(self._failures)} image(s) failed.\n"
                f"First failure: {name}: {error}", parent=self.win)
            self.lbl_status.config(text="Finished with errors.")
            self.btn_generate.config(state=tk.NORMAL)
            return
        messagebox.showinfo("Augmentation complete", f"{self._generated} augmented image(s) written to the "
                            f"'{os.path.join(os.path.basename(self.storage.image_dir), 'augmented_images')}' folder.",
                            parent=self.win)
        self.close()


class SplitDialog(_Dialog):
    """Train / val / test split sliders and the export action."""

    def __init__(self, root, storage, classes, colors):
        super().__init__(root, "Dataset Split Configuration", (460, 520), colors)
        self.storage = storage
        self.classes = list(classes)
        self._leftovers = []
        self._updating = True  # initial slider values must not trigger rebalancing
        self._build()
        self._updating = False

    def _build(self):
        self.header("Dataset Split & YAML Generator")
        self.sliders = {}
        for key, caption, initial in (("train", "Train Dataset Ratio (%):", 70),
                                      ("val", "Validation Dataset Ratio (%):", 15),
                                      ("test", "Test Dataset Ratio (%):", 15)):
            self.caption(caption)
            slider = self.scale(from_=0, to=100, command=lambda _value, k=key: self._on_slider(k))
            slider.set(initial)
            self.sliders[key] = slider
        self.lbl_status = tk.Label(self.win, text="Ready to split repository images.", bg=self.colors["bg_panel"],
                                   fg=self.colors["fg_label"], font=("Segoe UI", 9, "italic"))
        self.lbl_status.pack(fill=tk.X, padx=30, pady=15)
        self.btn_execute = self.action_button("🚀 Run Split & Export YAML", self._run, "accent_orange", 10)

    def _on_slider(self, active):
        if self._updating:
            return
        self._updating = True
        try:
            values = {key: slider.get() for key, slider in self.sliders.items()}
            for key, value in rebalance_ratios(active, values).items():
                if key != active:
                    self.sliders[key].set(value)
        finally:
            self._updating = False

    def _confirm_overwrite(self, output_root):
        if not DatasetGenerator.dataset_exists(output_root):
            return True
        return messagebox.askyesno(
            "Dataset already exists",
            "The selected folder already contains a 'dataset' folder.\n\n"
            "Its train, val and test folders will be deleted and replaced by the new export.\n\nContinue?",
            icon=messagebox.WARNING, default=messagebox.NO, parent=self.win)

    def _leftover_note(self):
        """Warning text for temporary folders that could not be removed (empty if there are none)."""
        if not self._leftovers:
            return ""
        return ("\n\nThe temporary folder could not be removed completely; you can delete it manually:\n"
                + "\n".join(self._leftovers))

    def _export_failed(self, title, message):
        messagebox.showerror(title, message + self._leftover_note(), parent=self.win)
        self.btn_execute.config(state=tk.NORMAL)
        self.lbl_status.config(text="Error occurred.")

    def _run(self):
        output_root = filedialog.askdirectory(title="Select Output Target Directory for Dataset Split", parent=self.win)
        if not output_root or not self._confirm_overwrite(output_root):
            return
        ratios = {key: slider.get() / 100.0 for key, slider in self.sliders.items()}
        self._leftovers = []
        self.btn_execute.config(state=tk.DISABLED)
        self.lbl_status.config(text="Processing and exporting file matrix...")
        self.win.update_idletasks()
        try:
            exported = DatasetGenerator.generate_yolo_dataset(
                image_files=self.storage.image_files, image_dir=self.storage.image_dir,
                labels_dir=self.storage.labels_dir, output_root=output_root, classes=self.classes,
                train_ratio=ratios["train"], val_ratio=ratios["val"], test_ratio=ratios["test"], overwrite=True,
                on_leftover=self._leftovers.append)
        except ValueError as error:  # refused up front (e.g. the source lies inside the export); nothing was touched
            log.warning("Dataset export refused: %s", error)
            self._export_failed("Cannot export", str(error))
            return
        except Exception as error:  # report any failure to the user and keep the dialog usable
            log.exception("Dataset export failed")
            self._export_failed("Export failed", f"An error occurred during the export: {error}")
            return
        if exported > 0:
            note = self._leftover_note()
            show = messagebox.showwarning if note else messagebox.showinfo
            show("Export complete", f"{exported} image/label pair(s) exported." + note, parent=self.win)
            self.close()
        else:
            messagebox.showerror("Error", "No valid labeled image/TXT pairs discovered in workspace!", parent=self.win)
            self.btn_execute.config(state=tk.NORMAL)
            self.lbl_status.config(text="Ready to split repository images.")
