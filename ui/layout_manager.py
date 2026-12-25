"""Widget definitions and layout of the main window.

The widgets are exposed as attributes (file_listbox, canvas, txt_display, ...) for the panels
and controllers; the manager itself only builds, arranges and re-colors them.
"""

import tkinter as tk
from tkinter import ttk

from config.config import DRAW_MODE_POLY, DRAW_MODE_RECT, MODE_BATCH_DEL
from ui import theme

FILTER_VALUES = ["All", "Labeled (✔)", "Unlabeled"]


def _bg_panel(c):
    return {"bg": c["bg_panel"]}


def _bg_main(c):
    return {"bg": c["bg_main"]}


def _sub_label(c):
    return {"bg": c["bg_panel"], "fg": c["fg_sub"]}


def _title_label(c):
    return {"bg": c["bg_panel"], "fg": c["fg_label"]}


def _nav_button(c):
    return {"bg": c["btn_nav"], "fg": "white", "activebackground": c["btn_nav_active"], "activeforeground": "white"}


def _accent_button(accent, dark):
    return lambda c: {"bg": c[accent], "fg": "white", "activebackground": c[dark], "activeforeground": "white"}


def _mode_button(accent):
    return lambda c: {"bg": c["btn_nav"], "fg": c["fg_label"], "selectcolor": c[accent],
                      "activebackground": c[accent], "activeforeground": "white"}


class LayoutManager:
    """Creates and arranges all UI widgets for the application."""

    def __init__(self, root, commands, mode_var, colors):
        self.root = root
        self.commands = commands
        self.mode_var = mode_var
        self.colors = colors
        self.style = ttk.Style()
        self._themed_widgets = []

    def _themed(self, widget, style_fn):
        """Applies style_fn(colors) now and again whenever the theme changes."""
        self._themed_widgets.append((widget, style_fn))
        widget.configure(**style_fn(self.colors))
        return widget

    def build_ui(self):
        """Assembles the left, center, and right side panels."""
        self._build_left_panel()
        self._build_center_panel()
        self._build_right_panel()
        self._build_navigation()

    def _build_left_panel(self):
        self.left_panel = self._themed(tk.Frame(self.root, width=280, padx=10, pady=10), _bg_panel)
        self.left_panel.pack(side=tk.LEFT, fill=tk.Y)
        self.left_panel.pack_propagate(False)

        self.btn_theme = self._themed(
            tk.Button(self.left_panel, text="🌓 Switch Theme", command=self.commands["toggle_theme"],
                      font=("Segoe UI", 9, "bold"), bd=0, cursor="hand2", pady=4, relief=tk.FLAT),
            lambda c: {"bg": c["btn_nav"], "fg": c["fg_label"], "activebackground": c["btn_nav_active"],
                       "activeforeground": c["fg_label"]})
        self.btn_theme.pack(fill=tk.X, pady=(0, 15))

        for text, command, accent, dark in (
                ("📁 Select Folder", "select_directory", "accent_blue", "accent_blue_dark"),
                ("✨ Data Augmentation", "open_augmentation_dialog", "accent_purple", "accent_purple_dark"),
                ("📦 Generate Dataset", "open_split_dialog", "accent_orange", "accent_orange_dark")):
            button = self._themed(
                tk.Button(self.left_panel, text=text, command=self.commands[command], font=("Segoe UI", 10, "bold"),
                          bd=0, cursor="hand2", pady=8, relief=tk.FLAT), _accent_button(accent, dark))
            button.pack(fill=tk.X, pady=(0, 10))

        self._build_filter_frame()
        self.lbl_file_count = self._themed(
            tk.Label(self.left_panel, text="Images: 0/0", font=("Segoe UI", 9, "bold")),
            lambda c: {"bg": c["bg_panel"], "fg": c["fg_sub"]})
        self.lbl_file_count.pack(fill=tk.X, pady=2)

        self.file_listbox = self._themed(
            tk.Listbox(self.left_panel, height=20, bd=0, highlightthickness=1, font=("Segoe UI", 9),
                       activestyle="none", exportselection=False),
            lambda c: {"bg": c["bg_main"], "fg": c["fg_label"], "selectbackground": c["selection_bg"],
                       "selectforeground": c["selection_fg"], "highlightbackground": c["border"]})
        self.file_listbox.pack(fill=tk.BOTH, expand=True, pady=5)

    def _build_filter_frame(self):
        self.filter_frame = self._themed(
            tk.Frame(self.left_panel, highlightthickness=1, bd=0),
            lambda c: {"bg": c["bg_panel"], "highlightbackground": c["border"]})
        self.filter_frame.pack(fill=tk.X, pady=(0, 5))

        lbl_search = self._themed(tk.Label(self.filter_frame, text="Search:", font=("Segoe UI", 8, "bold")), _sub_label)
        lbl_search.grid(row=0, column=0, sticky=tk.W)
        self.ent_search = self._themed(
            tk.Entry(self.filter_frame, bd=0, highlightthickness=1, font=("Segoe UI", 9)),
            lambda c: {"bg": c["bg_main"], "fg": c["fg_label"], "highlightbackground": c["border"]})
        self.ent_search.grid(row=0, column=1, sticky=tk.EW, padx=(5, 0))

        lbl_status = self._themed(tk.Label(self.filter_frame, text="Status:", font=("Segoe UI", 8, "bold")), _sub_label)
        lbl_status.grid(row=1, column=0, sticky=tk.W, pady=5)
        theme.configure_filter_combobox(self.style, self.colors)
        self.cmb_filter = ttk.Combobox(self.filter_frame, values=FILTER_VALUES, state="readonly",
                                       font=("Segoe UI", 9), width=15, style="Filter.TCombobox")
        self.cmb_filter.current(0)
        self.cmb_filter.grid(row=1, column=1, sticky=tk.EW, padx=(5, 0), pady=5)
        self.filter_frame.columnconfigure(1, weight=1)

    def _build_center_panel(self):
        self.center_panel = self._themed(tk.Frame(self.root, padx=10, pady=10), _bg_main)
        self.center_panel.pack(side=tk.LEFT, expand=True, fill=tk.BOTH)

        self.mode_frame = self._themed(tk.Frame(self.center_panel, pady=5), _bg_main)
        self.mode_frame.pack(fill=tk.X)

        toggle_style = {"variable": self.mode_var, "command": self.commands["change_mode"], "indicatoron": False,
                        "bd": 0, "padx": 12, "pady": 6, "font": ("Segoe UI", 9, "bold"), "cursor": "hand2",
                        "relief": tk.FLAT, "overrelief": tk.FLAT}
        for text, value, accent in (("Rectangle Mode", DRAW_MODE_RECT, "accent_blue"),
                                    ("Polygon Mode", DRAW_MODE_POLY, "accent_green"),
                                    ("Batch Delete", MODE_BATCH_DEL, "accent_red")):
            button = self._themed(tk.Radiobutton(self.mode_frame, text=text, value=value, **toggle_style),
                                  _mode_button(accent))
            button.pack(side=tk.LEFT, padx=3)

        self.lbl_hint = self._themed(
            tk.Label(self.mode_frame, text="| Ctrl+Scroll: Zoom | Middle Mouse: Pan | Ctrl+C/V: Copy/Paste",
                     font=("Segoe UI", 9, "italic")),
            lambda c: {"bg": c["bg_main"], "fg": c["hint_text"]})
        self.lbl_hint.pack(side=tk.LEFT, padx=10)

        self.canvas = self._themed(
            tk.Canvas(self.center_panel, highlightthickness=1),
            lambda c: {"bg": c["bg_canvas"], "highlightbackground": c["border"]})
        self.canvas.pack(fill=tk.BOTH, expand=True, pady=5)

    def _build_right_panel(self):
        self.right_panel = self._themed(tk.Frame(self.root, width=320, padx=10, pady=10), _bg_panel)
        self.right_panel.pack(side=tk.RIGHT, fill=tk.Y)
        self.right_panel.pack_propagate(False)

        self._themed(tk.Label(self.right_panel, text="Labels (ID: Name)", font=("Segoe UI", 10, "bold")),
                     _title_label).pack(anchor=tk.W, pady=(0, 5))

        self.class_listbox = self._themed(
            tk.Listbox(self.right_panel, height=10, bd=0, highlightthickness=1, font=("Consolas", 10),
                       activestyle="none", exportselection=False),
            lambda c: {"bg": c["bg_main"], "fg": c["fg_label"], "selectbackground": c["accent_green"],
                       "selectforeground": c["selection_fg"], "highlightbackground": c["border"]})
        self.class_listbox.pack(fill=tk.X, pady=5)

        btn_frame = self._themed(tk.Frame(self.right_panel), _bg_panel)
        btn_frame.pack(fill=tk.X, pady=5)
        button_style = {"font": ("Segoe UI", 8, "bold"), "bd": 0, "cursor": "hand2", "pady": 4}
        for text, command, accent, dark in (("➕ Add", "add_label", "accent_green", "accent_green_dark"),
                                            ("✏️ Edit", "edit_label", "accent_warning", "accent_orange_dark"),
                                            ("❌ Remove", "remove_label", "accent_red", "accent_red_dark")):
            button = self._themed(tk.Button(btn_frame, text=text, command=self.commands[command], **button_style),
                                  _accent_button(accent, dark))
            button.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)

        self._themed(tk.Label(self.right_panel, text="Editable YOLO TXT Content", font=("Segoe UI", 10, "bold")),
                     _title_label).pack(anchor=tk.W, pady=(15, 5))
        self.txt_display = self._themed(
            tk.Text(self.right_panel, height=22, font=("Consolas", 9), bd=0, highlightthickness=1, padx=5, pady=5),
            lambda c: {"bg": c["bg_text"], "fg": c["fg_text"], "insertbackground": c["fg_label"],
                       "highlightbackground": c["border"]})
        self.txt_display.pack(fill=tk.BOTH, expand=True, pady=5)

    def _build_navigation(self):
        nav_frame = self._themed(tk.Frame(self.left_panel), _bg_panel)
        nav_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))
        nav_style = {"font": ("Segoe UI", 10, "bold"), "bd": 0, "cursor": "hand2", "pady": 6}
        self._themed(tk.Button(nav_frame, text="◀ Previous", command=self.commands["prev_image"], **nav_style),
                     _nav_button).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 2))
        self._themed(tk.Button(nav_frame, text="Next ▶", command=self.commands["next_image"], **nav_style),
                     _nav_button).pack(side=tk.RIGHT, expand=True, fill=tk.X, padx=(2, 0))

    def refresh_theme(self, colors):
        """Re-colors every themed widget after a theme switch."""
        self.colors = colors
        for widget, style_fn in self._themed_widgets:
            widget.configure(**style_fn(colors))
        theme.configure_filter_combobox(self.style, colors)
        self.cmb_filter.configure(style="Filter.TCombobox")
