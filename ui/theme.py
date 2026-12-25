"""ttk style setup shared by the main window and the dialogs."""

FONT_FAMILY = "Segoe UI"


def init_ttk_theme(style):
    """Selects the ttk base theme once at startup (it is the only one that honors custom colors)."""
    style.theme_use("clam")


def configure_radiobutton(style, colors):
    style.configure("TRadiobutton", background=colors["bg_main"], foreground=colors["fg_label"],
                    font=(FONT_FAMILY, 10, "bold"), padding=6)
    style.map("TRadiobutton",
              background=[("selected", colors["btn_nav_active"]), ("active", colors["btn_nav_active"])],
              foreground=[("selected", colors["accent_blue"]), ("active", colors["fg_label"])])


def configure_filter_combobox(style, colors):
    style.configure("Filter.TCombobox", fieldbackground=colors["bg_main"], background=colors["bg_main"],
                    foreground=colors["fg_label"], lightcolor=colors["bg_main"], darkcolor=colors["bg_main"],
                    bordercolor=colors["border"], arrowcolor=colors["fg_label"], padding=4)


def configure_dialog_styles(style, colors):
    """Checkbutton and progress bar styles of the augmentation dialog."""
    style.configure("Aug.TCheckbutton", background=colors["bg_panel"], foreground=colors["fg_label"],
                    font=(FONT_FAMILY, 9))
    style.map("Aug.TCheckbutton",
              background=[("active", colors["bg_panel"]), ("hover", colors["bg_panel"])],
              foreground=[("active", colors["fg_label"]), ("hover", colors["fg_label"])])
    style.configure("Modern.Horizontal.TProgressbar", thickness=12, bordercolor=colors["bg_panel"],
                    troughcolor=colors["bg_main"], background=colors["accent_green"],
                    darkcolor=colors["accent_green"], lightcolor=colors["accent_green"])
