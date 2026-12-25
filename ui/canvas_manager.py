"""Zoomed / panned image view: coordinate mapping, cached rendering, hit testing and shape drawing."""

import math
import tkinter as tk
from collections import OrderedDict

from PIL import Image, ImageTk

from config.config import (ANNOTATION_OUTLINE, COLOR_PALETTE, DRAW_MODE_RECT, FALLBACK_CANVAS_SIZE,
                           HANDLE_DRAW_HALF_SIZE, HANDLE_RADIUS, IMAGE_FORMATS, THEMES)
from data import annotation_ops

_RENDER_CACHE_SIZE = 8
_REDUCING_GAP = 2.0  # lets Pillow pre-shrink huge sources by an integer factor before the quality resample
_LABEL_FONT = ("Segoe UI", 9, "bold")
_MIN_CANVAS_SIDE = 2  # winfo_width/height report 1 before the first layout pass


def _to_displayable(image):
    """Converts to a mode Tk can show; only this in-memory display copy changes, never the file."""
    mode = image.mode
    if mode in ("L", "RGB", "RGBA"):
        return image
    if mode.startswith("I"):  # 16 / 32-bit grayscale: squeeze to 8 bit instead of clipping
        return image.point(lambda value: value * (1 / 256)).convert("L")
    if mode in ("LA", "PA") or (mode == "P" and "transparency" in image.info):
        return image.convert("RGBA")
    return image.convert("RGB")


def load_display_image(path):
    """Fully reads an image and releases the file handle (a lock on Windows); EXIF is left alone."""
    with Image.open(path, formats=IMAGE_FORMATS) as image:
        image.load()
        return _to_displayable(image)


class CanvasManager:
    """Owns the view transform (fit scale, zoom, pan) of the displayed image."""

    def __init__(self, canvas, theme=None):
        self.canvas = canvas
        self.theme = theme or THEMES["dark"]
        self.scale_x = 1.0
        self.scale_y = 1.0
        self.offset_x = 0
        self.offset_y = 0
        self.zoom_level = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.img_w = 0
        self.img_h = 0
        self._canvas_w = 0
        self._canvas_h = 0
        self._fit_size = (0, 0)
        self._image = None
        self._image_token = 0
        self._render_cache = OrderedDict()
        self._shown_photo = None

    def set_theme(self, theme):
        self.theme = theme

    # --- view transform -----------------------------------------------------------------

    def canvas_size(self):
        """Current canvas size, with a fallback until the widget has been laid out."""
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < _MIN_CANVAS_SIDE or height < _MIN_CANVAS_SIDE:
            return FALLBACK_CANVAS_SIZE
        return width, height

    def update_scales(self, cw, ch, iw, ih):
        """Fits the image into the canvas (zoom 1); returns the fitted size. Ignores degenerate sizes."""
        if min(cw, ch, iw, ih) <= 0:
            return self._fit_size
        ratio = min(cw / iw, ch / ih)
        nw, nh = max(1, int(iw * ratio)), max(1, int(ih * ratio))
        self.scale_x, self.scale_y = nw / iw, nh / ih
        self.img_w, self.img_h = iw, ih
        self._canvas_w, self._canvas_h = cw, ch
        self._fit_size = (nw, nh)
        self._recenter()
        return nw, nh

    def _recenter(self):
        nw, nh = self._fit_size
        self.offset_x = (self._canvas_w - nw * self.zoom_level) // 2
        self.offset_y = (self._canvas_h - nh * self.zoom_level) // 2

    def set_zoom(self, zoom):
        self.zoom_level = zoom
        self._recenter()

    def reset_view(self):
        self.zoom_level = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._recenter()

    def get_orig_coords(self, cx, cy):
        """Maps view screen coordinates into actual original image space using zoom factor matrices."""
        x_unzoom = (cx - self.offset_x - self.pan_x) / self.zoom_level
        y_unzoom = (cy - self.offset_y - self.pan_y) / self.zoom_level
        return x_unzoom / self.scale_x, y_unzoom / self.scale_y

    def get_clamped_orig_coords(self, cx, cy):
        """Like get_orig_coords, but limited to the image rectangle."""
        x, y = self.get_orig_coords(cx, cy)
        return annotation_ops.clamp_point(x, y, self.img_w, self.img_h)

    def get_canvas_coords(self, ix, iy):
        """Maps source image coordinates back into local canvas space."""
        cx = (ix * self.scale_x) * self.zoom_level + self.offset_x + self.pan_x
        cy = (iy * self.scale_y) * self.zoom_level + self.offset_y + self.pan_y
        return cx, cy

    def image_distance_for_canvas_px(self, pixels):
        """Length in image pixels that covers `pixels` canvas pixels at the current zoom."""
        return pixels / (min(self.scale_x, self.scale_y) * self.zoom_level)

    # --- hit testing --------------------------------------------------------------------

    def find_annotation_at(self, img_x, img_y, annotations):
        return annotation_ops.find_annotation_at(annotations, img_x, img_y)

    def get_handle_at_pos(self, cx, cy, selected_ann):
        if not selected_ann or selected_ann["type"] != DRAW_MODE_RECT:
            return None
        x1, y1 = self.get_canvas_coords(selected_ann["points"][0], selected_ann["points"][1])
        x2, y2 = self.get_canvas_coords(selected_ann["points"][2], selected_ann["points"][3])
        handles = {"nw": (x1, y1), "ne": (x2, y1), "se": (x2, y2), "sw": (x1, y2)}
        for name, (hx, hy) in handles.items():
            if abs(cx - hx) <= HANDLE_RADIUS and abs(cy - hy) <= HANDLE_RADIUS:
                return name
        return None

    # --- image rendering ----------------------------------------------------------------

    def set_image(self, image):
        """Sets the (display-ready) PIL image; None clears the view."""
        self._image = image
        self._image_token += 1
        self._render_cache.clear()
        self._shown_photo = None

    def _visible_part(self):
        """(canvas_origin, source_box, out_size) of the image part inside the canvas, or None."""
        sx, sy = self.scale_x * self.zoom_level, self.scale_y * self.zoom_level
        left, top = self.offset_x + self.pan_x, self.offset_y + self.pan_y
        x0, y0 = max(0, math.floor(left)), max(0, math.floor(top))
        x1 = min(self._canvas_w, math.ceil(left + self.img_w * sx))
        y1 = min(self._canvas_h, math.ceil(top + self.img_h * sy))
        if x1 - x0 < 1 or y1 - y0 < 1:
            return None
        box = (annotation_ops.clamp((x0 - left) / sx, 0.0, self.img_w), annotation_ops.clamp((y0 - top) / sy, 0.0, self.img_h),
               annotation_ops.clamp((x1 - left) / sx, 0.0, self.img_w), annotation_ops.clamp((y1 - top) / sy, 0.0, self.img_h))
        if box[2] - box[0] <= 0 or box[3] - box[1] <= 0:
            return None
        return (x0, y0), box, (x1 - x0, y1 - y0)

    def _photo_for(self, box, out_size):
        """Resampled visible part of the image; at most canvas sized and cached per view."""
        key = (self._image_token, tuple(round(v, 3) for v in box), out_size)
        photo = self._render_cache.get(key)
        if photo is None:
            resized = self._image.resize(out_size, Image.Resampling.LANCZOS, box=box, reducing_gap=_REDUCING_GAP)
            photo = ImageTk.PhotoImage(resized, master=self.canvas)
            self._render_cache[key] = photo
            while len(self._render_cache) > _RENDER_CACHE_SIZE:
                self._render_cache.popitem(last=False)
        else:
            self._render_cache.move_to_end(key)
        return photo

    def render_image(self):
        """(Re)draws the visible part of the image for the current zoom and pan."""
        self.canvas.delete("img")
        self._shown_photo = None
        if self._image is None:
            return
        part = self._visible_part()
        if part is None:
            return
        origin, box, out_size = part
        self._shown_photo = self._photo_for(box, out_size)
        self.canvas.create_image(origin[0], origin[1], image=self._shown_photo, anchor=tk.NW, tags="img")
        self.canvas.tag_lower("img")

    def pan_by(self, dx, dy):
        """Pans without resampling: moves all items; call render_image() when the pan ends."""
        self.pan_x += dx
        self.pan_y += dy
        self.canvas.move("all", dx, dy)

    # --- shape drawing ------------------------------------------------------------------

    def draw_all(self, annotations, selected_idx, current_poly_points, current_class_idx,
                 mouse_pos=None, classes_list=None, rubber_band=None):
        self.draw_annotations(annotations, selected_idx, classes_list)
        self.draw_overlay(current_poly_points, current_class_idx, mouse_pos, rubber_band)

    def draw_annotations(self, annotations, selected_idx, classes_list=None):
        """Renders all confirmed shapes with handles for the selection and class captions."""
        self.canvas.delete("ann")
        classes = classes_list or []
        for idx, ann in enumerate(annotations):
            class_idx = ann["class_idx"]
            is_selected = idx == selected_idx
            outline = self.theme["accent_warning"] if is_selected else ANNOTATION_OUTLINE
            dash = (4, 4) if is_selected else None
            width = 3 if is_selected else 2
            tag_name = classes[class_idx] if class_idx < len(classes) else f"ID {class_idx}"
            caption = f"{class_idx}: {tag_name}"
            caption_color = COLOR_PALETTE[class_idx % len(COLOR_PALETTE)]
            if ann["type"] == DRAW_MODE_RECT:
                self._draw_rect(ann, outline, dash, width, caption, caption_color, is_selected)
            else:
                self._draw_polygon(ann, outline, dash, width, caption, caption_color)

    def _draw_rect(self, ann, outline, dash, width, caption, caption_color, is_selected):
        x1, y1 = self.get_canvas_coords(ann["points"][0], ann["points"][1])
        x2, y2 = self.get_canvas_coords(ann["points"][2], ann["points"][3])
        self.canvas.create_rectangle(x1, y1, x2, y2, outline=outline, dash=dash, width=width, tags="ann")
        self.canvas.create_text(x1, y1 - 10, text=caption, fill=caption_color, font=_LABEL_FONT, anchor=tk.W, tags="ann")
        if is_selected:
            half = HANDLE_DRAW_HALF_SIZE
            for hx, hy in [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]:
                self.canvas.create_rectangle(hx - half, hy - half, hx + half, hy + half, fill=self.theme["bg_panel"],
                                             outline=self.theme["fg_label"], tags="ann")

    def _draw_polygon(self, ann, outline, dash, width, caption, caption_color):
        points = ann["points"]
        canvas_pts = []
        for i in range(0, len(points) - 1, 2):
            canvas_pts.extend(self.get_canvas_coords(points[i], points[i + 1]))
        if len(canvas_pts) < 4:  # Tk cannot draw a polygon with fewer than two points
            return
        self.canvas.create_polygon(canvas_pts, outline=outline, fill="", dash=dash, width=width, tags="ann")
        self.canvas.create_text(canvas_pts[0], canvas_pts[1] - 10, text=caption, fill=caption_color, font=_LABEL_FONT,
                                anchor=tk.W, tags="ann")

    def draw_overlay(self, current_poly_points, current_class_idx, mouse_pos=None, rubber_band=None):
        """Draws the unfinished polygon and the rubber band; cheap enough to run on every mouse move."""
        self.canvas.delete("live")
        color = COLOR_PALETTE[current_class_idx % len(COLOR_PALETTE)]
        if rubber_band:
            x0, y0, x1, y1, band_color = rubber_band
            self.canvas.create_rectangle(x0, y0, x1, y1, outline=band_color, dash=(4, 4), width=2, tags="live")
        if not current_poly_points:
            return
        pts = [self.get_canvas_coords(px, py) for px, py in current_poly_points]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            self.canvas.create_line(ax, ay, bx, by, fill=color, width=2, tags="live")
        if mouse_pos:
            mx, my = mouse_pos
            self.canvas.create_line(pts[-1][0], pts[-1][1], mx, my, fill=color, width=1, dash=(2, 2), tags="live")
            self.canvas.create_line(mx, my, pts[0][0], pts[0][1], fill=color, width=1, dash=(2, 2), tags="live")
