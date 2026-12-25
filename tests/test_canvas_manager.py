"""Characterization tests for ui/canvas_manager.py (pure math, no Tk needed)."""

import pytest

from ui.canvas_manager import CanvasManager


@pytest.fixture
def cm():
    return CanvasManager(canvas=None)


class TestUpdateScales:
    def test_letterbox_wide_canvas(self, cm):
        nw, nh = cm.update_scales(800, 600, 400, 400)
        assert (nw, nh) == (600, 600)
        assert (cm.scale_x, cm.scale_y) == (1.5, 1.5)
        assert (cm.offset_x, cm.offset_y) == (100, 0)

    def test_fits_width(self, cm):
        nw, nh = cm.update_scales(800, 600, 1600, 400)
        assert (nw, nh) == (800, 200)
        assert (cm.offset_x, cm.offset_y) == (0, 200)

    def test_int_truncation_of_scale(self, cm):
        nw, nh = cm.update_scales(100, 100, 30, 70)
        assert (nw, nh) == (42, 100)
        assert cm.scale_x == pytest.approx(42 / 30)


class TestCoordinateMapping:
    def test_identity(self, cm):
        assert cm.get_canvas_coords(10, 20) == (10, 20)
        assert cm.get_orig_coords(10, 20) == (10, 20)

    def test_scale_offset(self, cm):
        cm.update_scales(800, 600, 400, 400)
        assert cm.get_canvas_coords(0, 0) == (100, 0)
        assert cm.get_canvas_coords(400, 400) == (700, 600)
        assert cm.get_orig_coords(100, 0) == pytest.approx((0, 0))
        assert cm.get_orig_coords(400, 300) == pytest.approx((200, 200))

    def test_zoom_and_pan_formula(self, cm):
        cm.scale_x = cm.scale_y = 2.0
        cm.offset_x, cm.offset_y = 10, 20
        cm.zoom_level = 3.0
        cm.pan_x, cm.pan_y = 5.0, -5.0
        # cx = ix*scale*zoom + offset + pan
        assert cm.get_canvas_coords(1, 1) == (6 + 10 + 5, 6 + 20 - 5)

    @pytest.mark.parametrize("zoom,pan", [(1.0, (0, 0)), (2.5, (13.0, -7.0)), (0.5, (-40.0, 22.0))])
    def test_roundtrip(self, cm, zoom, pan):
        cm.update_scales(800, 600, 640, 480)
        cm.zoom_level = zoom
        cm.pan_x, cm.pan_y = pan
        cx, cy = cm.get_canvas_coords(123.0, 321.0)
        assert cm.get_orig_coords(cx, cy) == pytest.approx((123.0, 321.0))

    def test_yolo_normalized_to_canvas(self, cm):
        # Normalized -> image pixels (what storage does) -> canvas pixels.
        cm.update_scales(800, 600, 400, 400)
        ix, iy = 0.5 * 400, 0.5 * 400
        assert cm.get_canvas_coords(ix, iy) == pytest.approx((400, 300))


class TestHitTesting:
    ANNS = [
        {"type": "rectangle", "class_idx": 0, "points": [0, 0, 100, 100]},
        {"type": "rectangle", "class_idx": 0, "points": [50, 50, 150, 150]},
        {"type": "polygon", "class_idx": 1, "points": [200, 200, 300, 200, 250, 300]},
    ]

    def test_topmost_wins(self, cm):
        assert cm.find_annotation_at(75, 75, self.ANNS) == 1
        assert cm.find_annotation_at(10, 10, self.ANNS) == 0

    def test_edges_inclusive(self, cm):
        assert cm.find_annotation_at(0, 0, self.ANNS) == 0

    def test_miss_returns_none(self, cm):
        assert cm.find_annotation_at(500, 500, self.ANNS) is None
        assert cm.find_annotation_at(0, 0, []) is None

    def test_polygon_hit_uses_exact_shape(self, cm):
        # Was pinned as a bounding-box hit; polygons are now hit by a point-in-polygon test.
        assert cm.find_annotation_at(250, 250, self.ANNS) == 2
        assert cm.find_annotation_at(205, 295, self.ANNS) is None  # inside the bbox, outside the triangle

    def test_handles(self, cm):
        rect = {"type": "rectangle", "class_idx": 0, "points": [10, 10, 100, 100]}
        assert cm.get_handle_at_pos(10, 10, rect) == "nw"
        assert cm.get_handle_at_pos(104, 6, rect) == "ne"
        assert cm.get_handle_at_pos(100, 100, rect) == "se"
        assert cm.get_handle_at_pos(10, 100, rect) == "sw"
        assert cm.get_handle_at_pos(18, 10, rect) == "nw"   # radius 8 inclusive
        assert cm.get_handle_at_pos(19, 10, rect) is None
        assert cm.get_handle_at_pos(50, 50, rect) is None

    def test_handles_none_for_polygon_or_no_selection(self, cm):
        poly = {"type": "polygon", "class_idx": 0, "points": [0, 0, 1, 1, 2, 0]}
        assert cm.get_handle_at_pos(0, 0, poly) is None
        assert cm.get_handle_at_pos(0, 0, None) is None
