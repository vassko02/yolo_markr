"""Pure annotation geometry and editing operations (no Tk, no disk access).

An annotation is a dict {"type": "rectangle"|"polygon", "class_idx": int, "points": [...]}.
Rectangle points are [x1, y1, x2, y2]; polygon points are a flat [x1, y1, x2, y2, ...] list.
All coordinates are in original image pixels.
"""

import copy
import math

from config.config import DRAW_MODE_POLY, DRAW_MODE_RECT, MIN_POLYGON_POINTS, PASTE_SHIFT_PX, PASTE_SHIFT_RATIO

_EDGE_EPSILON = 1e-9

# For each rectangle corner, the (x, y) indices into [x1, y1, x2, y2] of the opposite corner.
_OPPOSITE_CORNER = {
    "nw": (2, 3),
    "ne": (0, 3),
    "se": (0, 1),
    "sw": (2, 1),
}


def clamp(value, low, high):
    return max(low, min(value, high))


def clamp_point(x, y, img_w, img_h):
    """Limits a point to the image rectangle [0, img_w] x [0, img_h]."""
    return clamp(x, 0.0, img_w), clamp(y, 0.0, img_h)


def clamp_points(points, img_w, img_h):
    """Limits every coordinate of a flat [x, y, x, y, ...] list to the image rectangle."""
    return [clamp(v, 0.0, img_w if i % 2 == 0 else img_h) for i, v in enumerate(points)]


def points_bounds(points):
    """Bounding box (min_x, min_y, max_x, max_y) of a flat coordinate list, or None if empty."""
    xs, ys = points[0::2], points[1::2]
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _axis_shift(delta, low, high, limit):
    """Largest shift <= delta that keeps [low, high] inside [0, limit] without worsening an existing overflow."""
    return clamp(delta, min(-low, 0.0), max(limit - high, 0.0))


def move_points(points, dx, dy, img_w, img_h):
    """Translates a shape, stopping at the image border so its size is preserved.

    Returns (new_points, applied_dx, applied_dy); the applied shift may be smaller than requested.
    """
    bounds = points_bounds(points)
    if bounds is None:
        return list(points), 0.0, 0.0
    min_x, min_y, max_x, max_y = bounds
    applied_dx = _axis_shift(dx, min_x, max_x, img_w)
    applied_dy = _axis_shift(dy, min_y, max_y, img_h)
    moved = [v + (applied_dx if i % 2 == 0 else applied_dy) for i, v in enumerate(points)]
    return moved, applied_dx, applied_dy


def paste_annotation(annotation, img_w, img_h):
    """Returns a copy of the annotation shifted slightly and clamped to the image."""
    pasted = copy.deepcopy(annotation)
    if pasted["type"] == DRAW_MODE_RECT:
        x1, y1, x2, y2 = pasted["points"]
        shift_x = (x2 - x1) * PASTE_SHIFT_RATIO
        shift_y = (y2 - y1) * PASTE_SHIFT_RATIO
        shifted = [x1 + shift_x, y1 + shift_y, x2 + shift_x, y2 + shift_y]
    else:
        shifted = [v + PASTE_SHIFT_PX for v in pasted["points"]]
    pasted["points"] = clamp_points(shifted, img_w, img_h)
    return pasted


def opposite_corner(rect_points, handle):
    """Image coordinates of the corner facing `handle` ("nw", "ne", "se" or "sw")."""
    ix, iy = _OPPOSITE_CORNER[handle]
    return rect_points[ix], rect_points[iy]


def rect_from_corners(anchor, pointer, img_w, img_h):
    """Rectangle spanned by a fixed corner and the (clamped) pointer; flips over cleanly."""
    px, py = clamp_point(pointer[0], pointer[1], img_w, img_h)
    ax, ay = anchor
    return [min(ax, px), min(ay, py), max(ax, px), max(ay, py)]


def annotation_center(annotation):
    """Center of a rectangle or vertex centroid of a polygon; None for an empty shape."""
    points = annotation["points"]
    if annotation["type"] == DRAW_MODE_RECT:
        return (points[0] + points[2]) / 2, (points[1] + points[3]) / 2
    xs, ys = points[0::2], points[1::2]
    if not xs:
        return None
    return sum(xs) / len(xs), sum(ys) / len(ys)


def remove_in_box(annotations, box):
    """Returns the annotations whose center lies outside box=(min_x, min_y, max_x, max_y)."""
    min_x, min_y, max_x, max_y = box
    remaining = []
    for annotation in annotations:
        center = annotation_center(annotation)
        inside = center is not None and min_x <= center[0] <= max_x and min_y <= center[1] <= max_y
        if not inside:
            remaining.append(annotation)
    return remaining


def _on_segment(px, py, ax, ay, bx, by):
    cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    if abs(cross) > _EDGE_EPSILON:
        return False
    return (min(ax, bx) - _EDGE_EPSILON <= px <= max(ax, bx) + _EDGE_EPSILON
            and min(ay, by) - _EDGE_EPSILON <= py <= max(ay, by) + _EDGE_EPSILON)


def point_in_polygon(x, y, points):
    """Ray casting test on a flat point list; points on the outline count as inside."""
    count = len(points) // 2
    if count < MIN_POLYGON_POINTS:
        return False
    inside = False
    j = count - 1
    for i in range(count):
        xi, yi = points[2 * i], points[2 * i + 1]
        xj, yj = points[2 * j], points[2 * j + 1]
        if _on_segment(x, y, xi, yi, xj, yj):
            return True
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _hits(annotation, x, y):
    points = annotation["points"]
    if annotation["type"] == DRAW_MODE_RECT:
        x1, y1, x2, y2 = points
        return min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2)
    if annotation["type"] == DRAW_MODE_POLY:
        if len(points) // 2 >= MIN_POLYGON_POINTS:
            return point_in_polygon(x, y, points)
        bounds = points_bounds(points)  # degenerate polygon: fall back to its bounding box
        return bounds is not None and bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3]
    return False


def find_annotation_at(annotations, x, y):
    """Index of the topmost annotation under the image point, or None."""
    for idx in reversed(range(len(annotations))):
        if _hits(annotations[idx], x, y):
            return idx
    return None


def finalize_polygon(vertices, min_distance):
    """Flat point list of a finished polygon, or None while fewer than 3 distinct vertices exist.

    Consecutive vertices closer than min_distance (a double click re-adds the last one) and a
    closing vertex that repeats the first one are dropped.
    """
    distinct = []
    for x, y in vertices:
        if not distinct or math.dist(distinct[-1], (x, y)) >= min_distance:
            distinct.append((x, y))
    if len(distinct) > 1 and math.dist(distinct[0], distinct[-1]) < min_distance:
        distinct.pop()
    if len(distinct) < MIN_POLYGON_POINTS:
        return None
    return [coord for vertex in distinct for coord in vertex]
