"""Small window helpers shared by the main window and the dialogs."""


def center_window(window, width, height):
    """Sizes the window and places it in the middle of the screen."""
    window.update_idletasks()
    x = (window.winfo_screenwidth() // 2) - (width // 2)
    y = (window.winfo_screenheight() // 2) - (height // 2)
    window.geometry(f"{width}x{height}+{x}+{y}")
