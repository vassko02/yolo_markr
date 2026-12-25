"""Configuration constants for the YOLO Annotation Tool."""

DRAW_MODE_RECT = "rectangle"
DRAW_MODE_POLY = "polygon"
MODE_BATCH_DEL = "batch_delete"

DEFAULT_CLASSES = ("person", "car", "chair", "dog", "bottle")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp")
# Pillow decoders allowed to run; a renamed EPS / PSD / other exotic file must not be opened.
# Keep in sync with IMAGE_EXTS.
IMAGE_FORMATS = ("JPEG", "PNG", "BMP")

UNDO_LIMIT = 50

# Canvas interaction
HANDLE_RADIUS = 8          # hit-test radius (canvas px) of a rectangle corner handle
HANDLE_DRAW_HALF_SIZE = 4  # half side (canvas px) of the drawn handle square
ZOOM_MIN = 0.2
ZOOM_MAX = 15.0
ZOOM_IN_FACTOR = 1.15
ZOOM_OUT_FACTOR = 0.85
FALLBACK_CANVAS_SIZE = (800, 600)  # used before the canvas has been laid out

# Annotation editing
PASTE_SHIFT_RATIO = 0.1  # pasted rectangles are shifted by this fraction of their size
PASTE_SHIFT_PX = 5.0     # pasted polygons are shifted by this many image pixels
MIN_RECT_SIDE_PX = 2     # smaller drags are ignored (image pixels)
MIN_BATCH_DELETE_SIDE_PX = 5
MIN_POLYGON_POINTS = 3
POLYGON_DEDUPE_DISTANCE_PX = 3  # canvas px; closer consecutive vertices count as duplicates

# Debounce delays (ms)
SEARCH_DEBOUNCE_MS = 200
TXT_SAVE_DEBOUNCE_MS = 500
RESIZE_DEBOUNCE_MS = 100

# Augmentation / dataset export
JPEG_QUALITY = 95
AUG_MULTIPLIER_MIN = 1
AUG_MULTIPLIER_MAX = 20

ANNOTATION_OUTLINE = "#FFC107"  # outline of unselected shapes in every theme

COLOR_PALETTE = [
    "#FF0000", "#00FF00", "#0000FF", "#FFFF00", 
    "#FF00FF", "#00FFFF", "#FFA500", "#800080"
]

THEMES = {
    "dark": {
        "bg_main": "#1f2430",
        "bg_panel": "#24283b",
        "bg_canvas": "#1b1f2a",
        "bg_text": "#1f2430",
        "fg_text": "#e6edf7",
        "fg_label": "#f8fafc",
        "fg_sub": "#8da0bb",
        "border": "#3d4757",
        "btn_nav": "#2d3445",
        "btn_nav_active": "#39455a",
        "accent_blue": "#4f8cff",
        "accent_blue_dark": "#3478f6",
        "accent_green": "#34d399",
        "accent_green_dark": "#10b981",
        "accent_purple": "#8b5cf6",
        "accent_purple_dark": "#7c3aed",
        "accent_orange": "#f59e0b",
        "accent_orange_dark": "#d97706",
        "accent_red": "#f87171",
        "accent_red_dark": "#ef4444",
        "accent_warning": "#fbbf24",
        "hint_text": "#fbbf24",
        "selection_bg": "#4f8cff",
        "selection_fg": "#ffffff"
    },
    "light": {
        "bg_main": "#f5f7fb",
        "bg_panel": "#ffffff",
        "bg_canvas": "#eef2f7",
        "bg_text": "#ffffff",
        "fg_text": "#1f2937",
        "fg_label": "#111827",
        "fg_sub": "#64748b",
        "border": "#d7e0ea",
        "btn_nav": "#eef2f7",
        "btn_nav_active": "#dde5ef",
        "accent_blue": "#2563eb",
        "accent_blue_dark": "#1d4ed8",
        "accent_green": "#16a34a",
        "accent_green_dark": "#15803d",
        "accent_purple": "#7c3aed",
        "accent_purple_dark": "#6d28d9",
        "accent_orange": "#ea580c",
        "accent_orange_dark": "#c2410c",
        "accent_red": "#dc2626",
        "accent_red_dark": "#b91c1c",
        "accent_warning": "#d97706",
        "hint_text": "#b45309",
        "selection_bg": "#2563eb",
        "selection_fg": "#ffffff"
    }
}