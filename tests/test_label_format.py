"""Unit tests for the label parser / serializer and the safe-write behavior of data/storage_manager.py."""

import os

import pytest

from data.fs_utils import atomic_copy, atomic_write_text
from data.storage_manager import StorageManager, annotation_to_line, parse_label_line, parse_label_text


def label_path(sm, name="a.txt"):
    return os.path.join(sm.labels_dir, name)


def write_bytes(sm, data, name="a.txt"):
    with open(label_path(sm, name), "wb") as f:
        f.write(data)


def read_bytes(sm, name="a.txt"):
    with open(label_path(sm, name), "rb") as f:
        return f.read()


class TestParseLine:
    def test_rectangle_and_polygon(self):
        assert parse_label_line("3 0.5 0.5 0.2 0.4") == (3, [0.5, 0.5, 0.2, 0.4])
        assert parse_label_line("1 0.1 0.1 0.5 0.1 0.3 0.5") == (1, [0.1, 0.1, 0.5, 0.1, 0.3, 0.5])

    @pytest.mark.parametrize("line", [
        "x 0.5 0.5 0.2 0.2",        # class id not a number
        "-1 0.5 0.5 0.2 0.2",       # negative class id
        "1.5 0.5 0.5 0.2 0.2",      # fractional class id
        "0 0.5 abc 0.2 0.2",        # non numeric coordinate
        "0 0.1 0.2 0.3 0.4 0.5",    # odd coordinate count (not a box, not a polygon)
        "0 nan 0.5 0.2 0.2",        # not finite
        "0 inf 0.5 0.2 0.2",
    ])
    def test_unparsable(self, line):
        assert parse_label_line(line) is None

    def test_integer_valued_float_class_id_is_accepted(self):
        assert parse_label_line("2.0 0.5 0.5 0.1 0.1")[0] == 2


class TestParseText:
    def test_splits_good_and_bad_lines_and_skips_blanks(self):
        text = "0 0.5 0.5 0.2 0.2\n\n   \nbroken line\r\n1 0.1 0.1 0.2 0.1 0.3 0.4\n"
        records, bad = parse_label_text(text)
        assert [r[0] for r in records] == [0, 1]
        assert bad == ["broken line"]


class TestSerialize:
    def test_values_are_clamped_to_unit_range(self):
        ann = {"type": "rectangle", "class_idx": 1, "points": [-10, -10, 200, 200]}
        assert annotation_to_line(ann, 100, 100) == "1 0.500000 0.500000 1.000000 1.000000"

    def test_polygon_clamped_and_no_negative_zero(self):
        ann = {"type": "polygon", "class_idx": 0, "points": [-1e-12, 5, 150, 5, 50, 500]}
        assert annotation_to_line(ann, 100, 100) == "0 0.000000 0.050000 1.000000 0.050000 0.500000 1.000000"

    def test_empty_polygon_is_just_the_class_id(self):
        assert annotation_to_line({"type": "polygon", "class_idx": 4, "points": []}, 10, 10) == "4"


class TestSaveKeepsUnparsableLines:
    def test_bad_lines_survive_a_save_at_the_end_of_the_file(self, workspace):
        write_bytes(workspace, b"0 0.5 0.5 0.2 0.2\nthis is junk\n")
        anns, bad = workspace.load_labels_report("a.png", 100, 100)
        assert len(anns) == 1 and bad == 1
        anns.append({"type": "rectangle", "class_idx": 1, "points": [0, 0, 10, 10]})
        workspace.save_labels("a.png", anns, 100, 100)
        lines = read_bytes(workspace).decode().splitlines()
        assert lines[-1] == "this is junk"
        assert len(lines) == 3

    def test_deleting_every_annotation_keeps_a_file_that_only_has_bad_lines(self, workspace):
        write_bytes(workspace, b"0 0.5 0.5 0.2 0.2\nnot yolo\n")
        workspace.save_labels("a.png", [], 100, 100)
        assert read_bytes(workspace).decode().splitlines() == ["not yolo"]
        assert workspace.is_labeled("a.png")

    def test_file_is_removed_when_nothing_at_all_is_left(self, workspace):
        write_bytes(workspace, b"0 0.5 0.5 0.2 0.2\n")
        workspace.save_labels("a.png", [], 100, 100)
        assert not os.path.exists(label_path(workspace))

    def test_undecodable_bytes_round_trip(self, workspace):
        write_bytes(workspace, b"0 0.5 0.5 0.2 0.2\nbad \xff\xfe bytes\n")
        anns = workspace.load_labels("a.png", 100, 100)
        anns[0]["points"][0] += 1
        workspace.save_labels("a.png", anns, 100, 100)
        assert b"bad \xff\xfe bytes" in read_bytes(workspace)

    def test_unchanged_content_is_not_rewritten(self, workspace):
        write_bytes(workspace, b"0 0.500000 0.500000 0.200000 0.200000\n")
        before = os.stat(label_path(workspace)).st_mtime_ns
        anns = workspace.load_labels("a.png", 100, 100)
        workspace.save_labels("a.png", anns, 100, 100)
        assert os.stat(label_path(workspace)).st_mtime_ns == before
        assert read_bytes(workspace) == b"0 0.500000 0.500000 0.200000 0.200000\n"


class TestBom:
    def test_label_file_with_bom_is_read(self, workspace):
        write_bytes(workspace, b"\xef\xbb\xbf0 0.5 0.5 0.2 0.2\n")
        anns, bad = workspace.load_labels_report("a.png", 100, 100)
        assert len(anns) == 1 and bad == 0

    def test_classes_file_with_bom(self, workspace):
        with open(os.path.join(workspace.image_dir, "classes.txt"), "wb") as f:
            f.write(b"\xef\xbb\xbfcat\ndog\n")
        assert workspace.load_classes() == ["cat", "dog"]

    def test_text_preview_hides_bom(self, workspace):
        write_bytes(workspace, b"\xef\xbb\xbf0 0.5 0.5 0.2 0.2\n")
        assert workspace.get_txt_content("a.png").startswith("0 ")


class TestAtomicWrites:
    def test_failed_write_leaves_the_original_untouched_and_no_temp_file(self, workspace, monkeypatch):
        write_bytes(workspace, b"0 0.5 0.5 0.2 0.2\n")

        def boom(src, dst):
            raise PermissionError("locked")

        monkeypatch.setattr("data.fs_utils.os.replace", boom)
        with pytest.raises(PermissionError):
            workspace.save_labels("a.png", [{"type": "rectangle", "class_idx": 1, "points": [0, 0, 5, 5]}], 10, 10)
        assert read_bytes(workspace) == b"0 0.5 0.5 0.2 0.2\n"
        assert os.listdir(workspace.labels_dir) == ["a.txt"]

    def test_atomic_write_and_copy(self, tmp_path):
        target = tmp_path / "x.txt"
        atomic_write_text(str(target), "hello\n")
        assert target.read_text() == "hello\n"
        copy = tmp_path / "y.txt"
        atomic_copy(str(target), str(copy))
        assert copy.read_text() == "hello\n"
        assert sorted(os.listdir(tmp_path)) == ["x.txt", "y.txt"]

    def test_classes_save_is_atomic(self, workspace, monkeypatch):
        workspace.save_classes(["a", "b"])

        def boom(src, dst):
            raise PermissionError("locked")

        monkeypatch.setattr("data.fs_utils.os.replace", boom)
        with pytest.raises(PermissionError):
            workspace.save_classes(["only"])
        assert workspace.load_classes() == ["a", "b"]


class TestLabeledCache:
    def test_cache_follows_saves(self, workspace):
        assert not workspace.is_labeled("a.png")
        workspace.save_labels("a.png", [{"type": "rectangle", "class_idx": 0, "points": [0, 0, 5, 5]}], 10, 10)
        assert workspace.is_labeled("a.png")
        workspace.save_labels("a.png", [], 10, 10)
        assert not workspace.is_labeled("a.png")

    def test_cache_is_built_on_setup_and_ignores_empty_files(self, tmp_path):
        (tmp_path / "labels").mkdir()
        (tmp_path / "labels" / "full.txt").write_text("0 0.5 0.5 0.1 0.1\n")
        (tmp_path / "labels" / "empty.txt").write_text("")
        sm = StorageManager()
        sm.setup_directories(str(tmp_path))
        assert sm.is_labeled("full.png") and not sm.is_labeled("empty.png")

    def test_raw_text_save_updates_cache(self, workspace):
        workspace.save_raw_text("a.png", "0 0.5 0.5 0.1 0.1")
        assert workspace.is_labeled("a.png")
        workspace.save_raw_text("a.png", "  \n")
        assert not workspace.is_labeled("a.png") and not os.path.exists(label_path(workspace))


class TestSetupDirectories:
    def test_only_files_with_image_extensions(self, tmp_path, make_image):
        make_image(tmp_path / "a.png")
        (tmp_path / "folder.png").mkdir()  # a directory that looks like an image
        sm = StorageManager()
        assert sm.setup_directories(str(tmp_path)) == ["a.png"]


class TestClassUsage:
    def test_counts_files_with_that_class_or_higher(self, workspace):
        write_bytes(workspace, b"0 0.5 0.5 0.1 0.1\n", "a.txt")
        write_bytes(workspace, b"2 0.5 0.5 0.1 0.1\n", "b.txt")
        write_bytes(workspace, b"1 0.5 0.5 0.1 0.1\n3 0.1 0.1 0.2 0.2\n", "c.txt")
        assert workspace.count_files_using_class_from(0) == 3
        assert workspace.count_files_using_class_from(2) == 2
        assert workspace.count_files_using_class_from(4) == 0
