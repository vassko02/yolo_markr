"""Unit tests for data/annotation_ops.py (pure geometry, no Tk)."""

import pytest

from data import annotation_ops as ops


def rect(*pts, cid=0):
    return {"type": "rectangle", "class_idx": cid, "points": list(pts)}


def poly(*pts, cid=0):
    return {"type": "polygon", "class_idx": cid, "points": list(pts)}


class TestClamp:
    def test_point_inside_is_unchanged(self):
        assert ops.clamp_point(5, 6, 10, 20) == (5, 6)

    def test_point_outside_is_limited(self):
        assert ops.clamp_point(-3, 99, 10, 20) == (0, 20)

    def test_flat_points_use_width_for_x_and_height_for_y(self):
        assert ops.clamp_points([-1, -1, 50, 50, 5, 5], 10, 20) == [0, 0, 10, 20, 5, 5]


class TestMove:
    def test_free_move(self):
        pts, dx, dy = ops.move_points([10, 10, 20, 20], 5, -3, 100, 100)
        assert pts == [15, 7, 25, 17] and (dx, dy) == (5, -3)

    def test_stops_at_borders_and_keeps_size(self):
        pts, dx, dy = ops.move_points([10, 10, 30, 20], -50, 500, 100, 100)
        assert pts == [0, 90, 20, 100] and (dx, dy) == (-10, 80)

    def test_polygon_moves_as_a_whole(self):
        pts, _, _ = ops.move_points([90, 10, 99, 10, 95, 20], 50, 0, 100, 100)
        assert pts == [91, 10, 100, 10, 96, 20]

    def test_shape_already_outside_is_not_pushed_further_out(self):
        pts, dx, _ = ops.move_points([-5, 10, 5, 20], -10, 0, 100, 100)
        assert dx == 0 and pts[0] == -5
        pts, dx, _ = ops.move_points([-5, 10, 5, 20], 10, 0, 100, 100)
        assert dx == 10  # moving back inside is allowed

    def test_empty_points(self):
        assert ops.move_points([], 5, 5, 10, 10) == ([], 0.0, 0.0)


class TestPaste:
    def test_rectangle_shift_ten_percent(self):
        out = ops.paste_annotation(rect(10, 20, 30, 60, cid=2), 1000, 1000)
        assert out["points"] == pytest.approx([12, 24, 32, 64]) and out["class_idx"] == 2

    def test_polygon_shift_five_pixels(self):
        assert ops.paste_annotation(poly(0, 0, 10, 0, 5, 10), 100, 100)["points"] == [5, 5, 15, 5, 10, 15]

    def test_is_clamped_to_image(self):
        out = ops.paste_annotation(rect(90, 90, 100, 100), 100, 100)
        assert all(0 <= v <= 100 for v in out["points"])

    def test_original_is_not_modified(self):
        original = rect(10, 10, 20, 20)
        ops.paste_annotation(original, 100, 100)
        assert original["points"] == [10, 10, 20, 20]


class TestResize:
    @pytest.mark.parametrize("handle,anchor", [("nw", (30, 60)), ("ne", (10, 60)), ("se", (10, 20)), ("sw", (30, 20))])
    def test_opposite_corner(self, handle, anchor):
        assert ops.opposite_corner([10, 20, 30, 60], handle) == anchor

    def test_rect_from_corners_flips_over_the_anchor(self):
        assert ops.rect_from_corners((30, 60), (50, 70), 100, 100) == [30, 60, 50, 70]
        assert ops.rect_from_corners((30, 60), (5, 10), 100, 100) == [5, 10, 30, 60]

    def test_pointer_is_clamped(self):
        assert ops.rect_from_corners((30, 60), (500, -50), 100, 100) == [30, 0, 100, 60]


class TestBatchDelete:
    def test_removes_by_center_inside_box(self):
        anns = [rect(0, 0, 10, 10), rect(50, 50, 60, 60), poly(0, 0, 10, 0, 5, 10), poly()]
        left = ops.remove_in_box(anns, (0, 0, 20, 20))
        assert left == [anns[1], anns[3]]  # empty polygon has no center and is kept

    def test_box_edges_inclusive(self):
        assert ops.remove_in_box([rect(0, 0, 10, 10)], (5, 5, 5, 5)) == []


class TestPointInPolygon:
    TRI = [0, 0, 10, 0, 5, 10]

    def test_inside_outside(self):
        assert ops.point_in_polygon(5, 3, self.TRI)
        assert not ops.point_in_polygon(1, 9, self.TRI)  # inside the bounding box only

    def test_outline_counts_as_inside(self):
        assert ops.point_in_polygon(5, 0, self.TRI)  # on an edge
        assert ops.point_in_polygon(0, 0, self.TRI)  # on a vertex

    def test_concave_shape(self):
        u_shape = [0, 0, 10, 0, 10, 10, 7, 10, 7, 3, 3, 3, 3, 10, 0, 10]
        assert ops.point_in_polygon(5, 1, u_shape)
        assert not ops.point_in_polygon(5, 6, u_shape)  # inside the notch

    def test_too_few_points(self):
        assert not ops.point_in_polygon(1, 1, [0, 0, 5, 5])


class TestFindAnnotation:
    def test_topmost_wins_and_polygon_uses_shape(self):
        anns = [rect(0, 0, 100, 100), poly(0, 0, 10, 0, 5, 10)]
        assert ops.find_annotation_at(anns, 5, 3) == 1
        assert ops.find_annotation_at(anns, 1, 9) == 0  # bbox of the polygon, but not its shape
        assert ops.find_annotation_at(anns, 500, 500) is None

    def test_degenerate_polygon_falls_back_to_bbox(self):
        assert ops.find_annotation_at([poly(0, 0, 10, 10)], 5, 5) == 0
        assert ops.find_annotation_at([poly()], 5, 5) is None


class TestFinalizePolygon:
    def test_three_distinct_points(self):
        assert ops.finalize_polygon([(0, 0), (10, 0), (5, 10)], 1) == [0, 0, 10, 0, 5, 10]

    def test_double_click_duplicate_is_removed(self):
        pts = [(0, 0), (10, 0), (5, 10), (5.2, 10.1)]
        assert ops.finalize_polygon(pts, 1) == [0, 0, 10, 0, 5, 10]

    def test_closing_vertex_on_first_is_removed(self):
        assert ops.finalize_polygon([(0, 0), (10, 0), (5, 10), (0.1, 0)], 1) == [0, 0, 10, 0, 5, 10]

    def test_needs_three_distinct_points(self):
        assert ops.finalize_polygon([(0, 0), (10, 0), (10.2, 0.1)], 1) is None
        assert ops.finalize_polygon([(0, 0)], 1) is None
