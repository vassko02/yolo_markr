"""Mouse and keyboard handling of the annotation canvas.

Holds the state of the interaction in progress (rubber band, unfinished polygon, drag) and
turns events into calls on the app (history, commit, redraw).
"""

import tkinter as tk
from tkinter import ttk

from config.config import (DRAW_MODE_POLY, DRAW_MODE_RECT, MIN_BATCH_DELETE_SIDE_PX, MIN_RECT_SIDE_PX,
                           MODE_BATCH_DEL, POLYGON_DEDUPE_DISTANCE_PX, ZOOM_IN_FACTOR, ZOOM_MAX, ZOOM_MIN,
                           ZOOM_OUT_FACTOR)
from data import annotation_ops

TEXT_INPUT_WIDGETS = (tk.Entry, tk.Text, tk.Spinbox, ttk.Entry, ttk.Combobox)


def is_text_input(widget):
    """True for widgets where typing must not trigger annotation shortcuts."""
    return isinstance(widget, TEXT_INPUT_WIDGETS)


class InputController:
    """Binds events of the main window and reacts to them."""

    def __init__(self, app):
        self.app = app
        self.poly_points = []        # unfinished polygon, image coordinates
        self._reset_gesture()
        self._pan_last = (0, 0)

    def _reset_gesture(self):
        self.band_start = None       # image-space start of a rectangle / batch-delete drag
        self.is_dragging = False     # moving or resizing the selected annotation
        self.active_handle = None
        self.resize_anchor = None    # fixed corner while resizing by a handle
        self.drag_last_img = (0.0, 0.0)
        self.drag_history_pushed = False

    def reset(self):
        """Drops any half-finished interaction (image or folder change, mode switch)."""
        self.poly_points = []
        self._reset_gesture()

    # --- binding ------------------------------------------------------------------------

    def bind(self):
        app, root, canvas = self.app, self.app.root, self.app.canvas
        root.bind("<Key>", self.on_key_press)
        root.bind("<Delete>", self._guarded(app.delete_selected_annotation))
        for key, handler in (("c", app.copy_selected_annotation), ("v", app.paste_selected_annotation),
                             ("z", app.undo), ("y", app.redo)):
            root.bind(f"<Control-{key}>", self._guarded(handler))
            root.bind(f"<Control-{key.upper()}>", self._guarded(handler))
        root.bind("<Up>", lambda event: self.on_arrow(app.prev_image))
        root.bind("<Down>", lambda event: self.on_arrow(app.next_image))
        # The lists would also move their own selection on arrow keys; the app handles those keys once.
        for listbox in (app.file_listbox, app.class_listbox):
            listbox.bind("<Up>", lambda event: self.on_arrow(app.prev_image) or "break")
            listbox.bind("<Down>", lambda event: self.on_arrow(app.next_image) or "break")

        canvas.bind("<Motion>", self.on_mouse_move)
        canvas.bind("<ButtonPress-1>", self.on_mouse_click)
        canvas.bind("<B1-Motion>", self.on_mouse_drag)
        canvas.bind("<ButtonRelease-1>", self.on_mouse_release)
        canvas.bind("<Double-Button-1>", self.finish_polygon)
        canvas.bind("<Control-MouseWheel>", self.on_zoom)  # Windows
        canvas.bind("<Control-Button-4>", self.on_zoom)    # Linux scroll up
        canvas.bind("<Control-Button-5>", self.on_zoom)    # Linux scroll down
        canvas.bind("<ButtonPress-2>", self.on_pan_start)
        canvas.bind("<B2-Motion>", self.on_pan_drag)
        canvas.bind("<ButtonRelease-2>", self.on_pan_end)

    def _text_input_focused(self):
        try:
            return is_text_input(self.app.root.focus_get())
        except KeyError:  # focus_get() raises for Tk-internal popup windows (combobox drop-down)
            return True

    def _guarded(self, action):
        """Wraps a shortcut so it is ignored while the user is typing in a text widget."""
        def handler(event=None):
            if not self._text_input_focused():
                action()
        return handler

    # --- keyboard -----------------------------------------------------------------------

    def on_arrow(self, navigate):
        if not self._text_input_focused():
            navigate()

    def on_key_press(self, event):
        if self._text_input_focused() or not event.char.isdecimal():
            return
        self.app.choose_class_by_key(int(event.char))

    # --- helpers ------------------------------------------------------------------------

    def _to_canvas(self, img_point):
        return self.app.canvas_mgr.get_canvas_coords(*img_point)

    def _band(self, event, color):
        """Rubber band (canvas coordinates) from the drag start to the clamped pointer."""
        x0, y0 = self._to_canvas(self.band_start)
        x1, y1 = self._to_canvas(self.app.canvas_mgr.get_clamped_orig_coords(event.x, event.y))
        return x0, y0, x1, y1, color

    def _band_color(self):
        app = self.app
        if app.draw_mode == MODE_BATCH_DEL:
            return app.canvas_mgr.theme["accent_red"]
        return app.class_color()

    def _draw_overlay(self, mouse_pos=None, rubber_band=None):
        app = self.app
        app.canvas_mgr.draw_overlay(self.poly_points, app.current_class_idx, mouse_pos, rubber_band)

    def _push_drag_history_once(self):
        if not self.drag_history_pushed:
            self.app.save_history_state()
            self.drag_history_pushed = True

    # --- mouse --------------------------------------------------------------------------

    def on_mouse_move(self, event):
        if self.poly_points:
            self._draw_overlay((event.x, event.y))

    def on_mouse_click(self, event):
        app = self.app
        if app.orig_image is None:
            return
        app.sync_editor()
        app.canvas.focus_set()
        mgr = app.canvas_mgr

        if app.draw_mode == MODE_BATCH_DEL:
            self.band_start = mgr.get_clamped_orig_coords(event.x, event.y)
            return
        if self.poly_points:  # a click while drawing a polygon always adds a vertex
            self.poly_points.append(mgr.get_clamped_orig_coords(event.x, event.y))
            self._draw_overlay((event.x, event.y))
            return
        if self._start_handle_drag(event):
            return

        img_x, img_y = mgr.get_orig_coords(event.x, event.y)
        clicked = mgr.find_annotation_at(img_x, img_y, app.annotations)
        if clicked is not None:
            self.is_dragging = True
            self.active_handle = None
            self.drag_history_pushed = False
            self.drag_last_img = (img_x, img_y)
            app.select_annotation(clicked)
            return

        app.selected_ann_idx = None
        if app.draw_mode == DRAW_MODE_RECT:
            self.band_start = mgr.get_clamped_orig_coords(event.x, event.y)
        elif app.draw_mode == DRAW_MODE_POLY:
            self.poly_points.append(mgr.get_clamped_orig_coords(event.x, event.y))
        app.redraw((event.x, event.y))

    def _start_handle_drag(self, event):
        """Starts resizing if a corner handle of the selected rectangle was hit."""
        app = self.app
        if app.selected_ann_idx is None:
            return False
        annotation = app.annotations[app.selected_ann_idx]
        handle = app.canvas_mgr.get_handle_at_pos(event.x, event.y, annotation)
        if not handle:
            return False
        self.active_handle = handle
        self.resize_anchor = annotation_ops.opposite_corner(annotation["points"], handle)
        self.is_dragging = True
        self.drag_history_pushed = False
        return True

    def on_mouse_drag(self, event):
        app = self.app
        if app.orig_image is None:
            return
        if self.is_dragging and app.selected_ann_idx is not None:
            self._drag_selected(event)
        elif self.band_start is not None and app.draw_mode in (DRAW_MODE_RECT, MODE_BATCH_DEL):
            self._draw_overlay((event.x, event.y), self._band(event, self._band_color()))

    def _drag_selected(self, event):
        app = self.app
        annotation = app.annotations[app.selected_ann_idx]
        iw, ih = app.orig_image.size
        if self.active_handle:
            pointer = app.canvas_mgr.get_orig_coords(event.x, event.y)
            new_points = annotation_ops.rect_from_corners(self.resize_anchor, pointer, iw, ih)
        else:
            img_x, img_y = app.canvas_mgr.get_orig_coords(event.x, event.y)
            dx, dy = img_x - self.drag_last_img[0], img_y - self.drag_last_img[1]
            new_points, applied_dx, applied_dy = annotation_ops.move_points(annotation["points"], dx, dy, iw, ih)
            # Advance only by what was applied, so the shape follows the pointer again once it returns.
            self.drag_last_img = (self.drag_last_img[0] + applied_dx, self.drag_last_img[1] + applied_dy)
        if new_points != annotation["points"]:
            self._push_drag_history_once()
            annotation["points"] = new_points
            app.draw_annotations()

    def on_mouse_release(self, event):
        app = self.app
        if app.orig_image is None:
            return
        if self.is_dragging:
            changed = self.drag_history_pushed
            self._reset_gesture()
            if changed:
                app.commit_change()
        elif self.band_start is not None:
            start, end = self.band_start, app.canvas_mgr.get_clamped_orig_coords(event.x, event.y)
            self.band_start = None
            if app.draw_mode == MODE_BATCH_DEL:
                self._finish_batch_delete(start, end)
            elif app.draw_mode == DRAW_MODE_RECT:
                self._finish_rectangle(start, end)
            self._draw_overlay()

    def _finish_rectangle(self, start, end):
        if abs(start[0] - end[0]) > MIN_RECT_SIDE_PX and abs(start[1] - end[1]) > MIN_RECT_SIDE_PX:
            self.app.add_annotation({"type": DRAW_MODE_RECT, "class_idx": self.app.current_class_idx,
                                     "points": [min(start[0], end[0]), min(start[1], end[1]),
                                                max(start[0], end[0]), max(start[1], end[1])]})

    def _finish_batch_delete(self, start, end):
        box = (min(start[0], end[0]), min(start[1], end[1]), max(start[0], end[0]), max(start[1], end[1]))
        if box[2] - box[0] > MIN_BATCH_DELETE_SIDE_PX and box[3] - box[1] > MIN_BATCH_DELETE_SIDE_PX:
            self.app.delete_in_box(box)

    def finish_polygon(self, event):
        """Double click: closes the polygon if at least three distinct vertices exist."""
        app = self.app
        if app.draw_mode != DRAW_MODE_POLY or not self.poly_points:
            return
        mgr = app.canvas_mgr
        vertices = self.poly_points + [mgr.get_clamped_orig_coords(event.x, event.y)]
        flat = annotation_ops.finalize_polygon(vertices, mgr.image_distance_for_canvas_px(POLYGON_DEDUPE_DISTANCE_PX))
        if flat is None:
            return
        self.poly_points = []
        app.add_annotation({"type": DRAW_MODE_POLY, "class_idx": app.current_class_idx, "points": flat})

    # --- zoom and pan -------------------------------------------------------------------

    def on_zoom(self, event):
        """Ctrl + wheel changes the zoom within its limits."""
        app = self.app
        if app.orig_image is None:
            return
        factor = ZOOM_IN_FACTOR if event.num == 4 or event.delta > 0 else ZOOM_OUT_FACTOR
        new_zoom = app.canvas_mgr.zoom_level * factor
        if ZOOM_MIN <= new_zoom <= ZOOM_MAX:
            app.canvas_mgr.set_zoom(new_zoom)
            app.render_canvas_image()

    def on_pan_start(self, event):
        self._pan_last = (event.x, event.y)

    def on_pan_drag(self, event):
        """Moves the existing canvas items; the image is resampled once when the pan ends."""
        if self.app.orig_image is None:
            return
        self.app.canvas_mgr.pan_by(event.x - self._pan_last[0], event.y - self._pan_last[1])
        self._pan_last = (event.x, event.y)

    def on_pan_end(self, event):
        if self.app.orig_image is not None:
            self.app.render_canvas_image()
