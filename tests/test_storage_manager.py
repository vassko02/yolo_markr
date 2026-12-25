"""Characterization tests for data/storage_manager.py."""

import os

import pytest


def write_label(sm, name, text):
    with open(os.path.join(sm.labels_dir, name), "w", encoding="utf-8") as f:
        f.write(text)


def read_label(sm, name):
    with open(os.path.join(sm.labels_dir, name), encoding="utf-8") as f:
        return f.read()


class TestSetup:
    def test_creates_labels_dir_and_lists_sorted_images(self, tmp_path, make_image):
        from data.storage_manager import StorageManager
        make_image(tmp_path / "b.png")
        make_image(tmp_path / "a.JPG")
        (tmp_path / "notes.txt").write_text("x")
        sm = StorageManager()
        files = sm.setup_directories(str(tmp_path))
        assert files == ["a.JPG", "b.png"]
        assert os.path.isdir(tmp_path / "labels")
        assert sm.labels_dir == os.path.join(str(tmp_path), "labels")

    def test_is_image_labeled(self, workspace):
        assert not workspace.is_image_labeled("a.png")
        write_label(workspace, "a.txt", "")
        assert not workspace.is_image_labeled("a.png")  # empty file
        write_label(workspace, "a.txt", "0 0.5 0.5 0.1 0.1\n")
        assert workspace.is_image_labeled("a.png")

    def test_get_txt_content(self, workspace):
        assert workspace.get_txt_content("a.png") == ""
        write_label(workspace, "a.txt", "raw text")
        assert workspace.get_txt_content("a.png") == "raw text"


class TestSaveLabels:
    def test_rectangle_format_six_decimals(self, workspace):
        ann = [{"type": "rectangle", "class_idx": 2, "points": [10, 20, 30, 60]}]
        workspace.save_labels("a.png", ann, 100, 200)
        # xc=20/100, yc=40/200, w=20/100, h=40/200
        assert read_label(workspace, "a.txt") == "2 0.200000 0.200000 0.200000 0.200000\n"

    def test_polygon_format(self, workspace):
        ann = [{"type": "polygon", "class_idx": 1, "points": [10, 20, 50, 20, 30, 100]}]
        workspace.save_labels("a.png", ann, 100, 200)
        assert read_label(workspace, "a.txt") == "1 0.100000 0.100000 0.500000 0.100000 0.300000 0.500000\n"

    def test_multiple_annotations_one_line_each(self, workspace):
        ann = [
            {"type": "rectangle", "class_idx": 0, "points": [0, 0, 10, 10]},
            {"type": "polygon", "class_idx": 1, "points": [0, 0, 10, 0, 10, 10]},
        ]
        workspace.save_labels("a.png", ann, 10, 10)
        assert len(read_label(workspace, "a.txt").splitlines()) == 2

    def test_empty_annotations_removes_existing_file(self, workspace):
        write_label(workspace, "a.txt", "0 0.5 0.5 0.1 0.1\n")
        workspace.save_labels("a.png", [], 10, 10)
        assert not os.path.exists(os.path.join(workspace.labels_dir, "a.txt"))

    def test_empty_annotations_without_file_is_noop(self, workspace):
        workspace.save_labels("a.png", [], 10, 10)
        assert os.listdir(workspace.labels_dir) == []

    def test_uses_basename_without_extension(self, workspace):
        ann = [{"type": "rectangle", "class_idx": 0, "points": [0, 0, 5, 5]}]
        workspace.save_labels("photo.v2.jpeg", ann, 10, 10)
        assert os.path.exists(os.path.join(workspace.labels_dir, "photo.v2.txt"))


class TestLoadLabels:
    def test_missing_file_gives_empty_list(self, workspace):
        assert workspace.load_labels("none.png", 10, 10) == []

    def test_empty_file_gives_empty_list(self, workspace):
        write_label(workspace, "a.txt", "")
        assert workspace.load_labels("a.png", 10, 10) == []

    def test_rectangle_denormalized(self, workspace):
        write_label(workspace, "a.txt", "3 0.5 0.5 0.2 0.4\n")
        [ann] = workspace.load_labels("a.png", 100, 200)
        assert ann["type"] == "rectangle" and ann["class_idx"] == 3
        assert ann["points"] == pytest.approx([40, 60, 60, 140])

    def test_polygon_denormalized(self, workspace):
        write_label(workspace, "a.txt", "1 0.1 0.1 0.5 0.1 0.3 0.5\n")
        [ann] = workspace.load_labels("a.png", 100, 200)
        assert ann["type"] == "polygon" and ann["class_idx"] == 1
        assert ann["points"] == pytest.approx([10, 20, 50, 20, 30, 100])

    def test_blank_lines_and_crlf_are_skipped(self, workspace):
        write_label(workspace, "a.txt", "\n0 0.5 0.5 0.2 0.2\r\n   \n\n")
        assert len(workspace.load_labels("a.png", 10, 10)) == 1

    def test_class_only_line_becomes_empty_polygon(self, workspace):
        # Current behaviour: a line with just a class id yields a polygon without points.
        write_label(workspace, "a.txt", "4\n")
        [ann] = workspace.load_labels("a.png", 10, 10)
        assert ann == {"type": "polygon", "class_idx": 4, "points": []}

    def test_non_numeric_line_is_skipped_not_raised(self, workspace):
        # Was pinned as ValueError; malformed lines are now skipped (and preserved on save).
        write_label(workspace, "a.txt", "0 0.5 abc 0.2 0.2\n1 0.5 0.5 0.2 0.2\n")
        [ann] = workspace.load_labels("a.png", 10, 10)
        assert ann["class_idx"] == 1

    def test_odd_coordinate_count_is_skipped_not_raised(self, workspace):
        # Was pinned as IndexError (5 coords -> polygon branch).
        write_label(workspace, "a.txt", "0 0.1 0.2 0.3 0.4 0.5\n")
        assert workspace.load_labels("a.png", 10, 10) == []


class TestUnparsableLinePlacement:
    RECT = "0 0.500000 0.500000 0.200000 0.400000"
    POLY = "1 0.100000 0.100000 0.300000 0.100000 0.200000 0.300000"
    BAD1, BAD2 = "not yolo", "3 oops"

    def _write(self, sm, lines, name="a.txt"):
        data = b"\xef\xbb\xbf" + "\r\n".join(lines).encode() + b"\r\n"
        path = os.path.join(sm.labels_dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path, data

    def _load(self, sm):
        return sm.load_labels("a.png", 100, 100)

    def test_bad_lines_anywhere_keep_the_file_untouched(self, workspace):
        path, data = self._write(workspace, [self.BAD1, self.RECT, self.BAD2, self.POLY, self.BAD1])
        mtime = os.stat(path).st_mtime_ns
        workspace.save_labels("a.png", self._load(workspace), 100, 100)
        with open(path, "rb") as f:
            assert f.read() == data
        assert os.stat(path).st_mtime_ns == mtime

    def test_bad_line_stays_between_its_neighbours_when_an_annotation_is_added(self, workspace):
        self._write(workspace, [self.RECT, self.BAD1, self.POLY])
        anns = self._load(workspace) + [{"type": "rectangle", "class_idx": 2, "points": [0, 0, 10, 10]}]
        workspace.save_labels("a.png", anns, 100, 100)
        lines = read_label(workspace, "a.txt").splitlines()
        assert lines[:3] == [self.RECT, self.BAD1, self.POLY] and lines[3].startswith("2 ")

    def test_bad_line_survives_when_the_annotation_before_it_is_deleted(self, workspace):
        self._write(workspace, [self.RECT, self.POLY, self.BAD1])
        workspace.save_labels("a.png", self._load(workspace)[1:], 100, 100)
        assert read_label(workspace, "a.txt").splitlines() == [self.POLY, self.BAD1]

    def test_bad_lines_survive_when_every_annotation_is_deleted(self, workspace):
        self._write(workspace, [self.BAD1, self.RECT, self.BAD2])
        workspace.save_labels("a.png", [], 100, 100)
        assert read_label(workspace, "a.txt").splitlines() == [self.BAD1, self.BAD2]

    def test_explicit_skipped_lines_restore_an_earlier_arrangement(self, workspace):
        self._write(workspace, [self.RECT, self.BAD1, self.POLY, self.BAD2])
        anns, state = workspace.load_label_state("a.png", 100, 100)
        assert state == [(1, self.BAD1), (None, self.BAD2)]
        workspace.save_raw_text("a.png", self.POLY + "\n")  # edited: the bad lines are gone
        placed = workspace.save_labels("a.png", anns, 100, 100, skipped=state)
        assert read_label(workspace, "a.txt").splitlines() == [self.RECT, self.BAD1, self.POLY, self.BAD2]
        assert placed == state

    def test_returned_state_follows_clamped_positions(self, workspace):
        self._write(workspace, [self.RECT, self.POLY, self.BAD1, self.RECT])
        anns, state = workspace.load_label_state("a.png", 100, 100)
        assert state == [(2, self.BAD1)]
        assert workspace.save_labels("a.png", anns[:1], 100, 100, skipped=state) == [(None, self.BAD1)]

    def test_position_list_of_the_parser(self):
        from data.storage_manager import parse_label_text_with_positions
        records, skipped = parse_label_text_with_positions(f"{self.BAD1}\n{self.RECT}\n\n{self.BAD2}\n")
        assert len(records) == 1 and skipped == [(0, self.BAD1), (1, self.BAD2)]


class TestRoundTrip:
    def test_rect_and_polygon_roundtrip(self, workspace):
        anns = [
            {"type": "rectangle", "class_idx": 0, "points": [12.0, 8.0, 52.0, 48.0]},
            {"type": "polygon", "class_idx": 5, "points": [10.0, 10.0, 90.0, 20.0, 50.0, 70.0, 5.0, 60.0]},
        ]
        workspace.save_labels("a.png", anns, 128, 96)
        loaded = workspace.load_labels("a.png", 128, 96)
        assert [a["type"] for a in loaded] == ["rectangle", "polygon"]
        assert [a["class_idx"] for a in loaded] == [0, 5]
        for orig, back in zip(anns, loaded):
            assert back["points"] == pytest.approx(orig["points"], abs=1e-3)

    def test_unicode_filename(self, workspace):
        anns = [{"type": "rectangle", "class_idx": 0, "points": [1, 1, 5, 5]}]
        workspace.save_labels("kép_é.png", anns, 10, 10)
        assert len(workspace.load_labels("kép_é.png", 10, 10)) == 1


class TestClasses:
    def test_roundtrip(self, workspace):
        workspace.save_classes(["cat", "dog", "kutya_é"])
        assert workspace.load_classes() == ["cat", "dog", "kutya_é"]
        with open(os.path.join(workspace.image_dir, "classes.txt"), encoding="utf-8") as f:
            assert f.read() == "cat\ndog\nkutya_é\n"

    def test_load_missing_returns_none(self, workspace):
        assert workspace.load_classes() is None

    def test_load_skips_blank_lines_and_strips(self, workspace):
        with open(os.path.join(workspace.image_dir, "classes.txt"), "w", encoding="utf-8") as f:
            f.write("  a \n\n\nb\n   \n")
        assert workspace.load_classes() == ["a", "b"]

    def test_empty_file_gives_empty_list(self, workspace):
        open(os.path.join(workspace.image_dir, "classes.txt"), "w").close()
        assert workspace.load_classes() == []

    def test_without_directory_save_is_noop_and_load_none(self, tmp_path, monkeypatch):
        from data.storage_manager import StorageManager
        monkeypatch.chdir(tmp_path)
        sm = StorageManager()
        sm.save_classes(["a"])
        assert sm.load_classes() is None
        assert os.listdir(tmp_path) == []

    def test_save_empty_list_creates_empty_file(self, workspace):
        workspace.save_classes([])
        assert workspace.load_classes() == []
