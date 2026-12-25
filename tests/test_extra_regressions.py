"""Extra regression tests: legacy label files, filtered saves, editor debounce, dataset overwrite scope."""

import hashlib
import os
import random
from tkinter import filedialog

import pytest
from PIL import Image

from data.dataset_generator import DatasetGenerator
from data.storage_manager import StorageManager
from test_app_integration import dialogs, make_app, open_folder  # noqa: F401  (fixtures)

BOM = b"\xef\xbb\xbf"
RECT = "0 0.500000 0.500000 0.200000 0.400000"
POLY = "1 0.100000 0.100000 0.300000 0.100000 0.200000 0.300000"
BAD = "this is not yolo 1 2 3"
LEGACY = BOM + "\r\n".join([RECT, POLY, BAD, RECT.replace("0 ", "2 ", 1)]).encode() + b"\r\n"


def make_folder(tmp_path, names=("a.png", "b.png"), size=(200, 100)):
    root = tmp_path / "work"
    (root / "labels").mkdir(parents=True)
    for n in names:
        Image.new("RGB", size, (20, 30, 40)).save(root / n)
    return root


# --- legacy label file -----------------------------------------------------------------------

LEGACY_BAD_LAST = BOM + "\r\n".join([RECT, POLY, RECT.replace("0 ", "2 ", 1), BAD]).encode() + b"\r\n"
LEGACY_NO_BAD = BOM + "\r\n".join([RECT, POLY]).encode() + b"\r\n"


@pytest.mark.parametrize("content", [LEGACY_BAD_LAST, LEGACY_NO_BAD])
def test_legacy_file_unchanged_is_byte_identical_after_save(make_app, tmp_path, dialogs, content):
    root = make_folder(tmp_path)
    path = root / "labels" / "a.txt"
    path.write_bytes(content)
    app = make_app(root)
    app.load_image("a.png")
    mtime = path.stat().st_mtime_ns
    app.commit_change()
    assert path.read_bytes() == content
    assert path.stat().st_mtime_ns == mtime


def test_legacy_file_bad_line_in_the_middle_unchanged_is_byte_identical(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    path = root / "labels" / "a.txt"
    path.write_bytes(LEGACY)
    app = make_app(root)
    app.load_image("a.png")
    assert [a["type"] for a in app.annotations] == ["rectangle", "polygon", "rectangle"]
    mtime = path.stat().st_mtime_ns
    app.commit_change()
    assert path.read_bytes() == LEGACY
    assert path.stat().st_mtime_ns == mtime


def test_legacy_file_modified_keeps_the_bad_line_and_the_good_ones(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    path = root / "labels" / "a.txt"
    path.write_bytes(LEGACY)
    app = make_app(root)
    app.load_image("a.png")
    app.add_annotation({"type": "rectangle", "class_idx": 3, "points": [0, 0, 20, 10]})
    lines = path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n").split("\n")
    assert lines.count(BAD) == 1
    good = [ln for ln in lines if ln and ln != BAD]
    assert good[:3] == [RECT, POLY, RECT.replace("0 ", "2 ", 1)] and len(good) == 4
    # delete everything that parses: the bad line must still be there
    app.delete_in_box((0, 0, 200, 100))
    assert path.read_bytes().decode("utf-8-sig").split() == BAD.split()


def test_legacy_file_with_only_a_bad_line_survives_a_class_change(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    path = root / "labels" / "a.txt"
    path.write_bytes(("0 0.5 0.5 0.2 0.2\n" + BAD + "\n").encode())
    app = make_app(root)
    app.load_image("a.png")
    app.select_annotation(0)
    app.choose_class(1)
    assert BAD in path.read_text().splitlines()
    assert path.read_text().splitlines()[0].startswith("1 ")


def test_six_decimal_rect_and_polygon_files_never_drift_on_resave():
    rnd = random.Random(7)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        sm = StorageManager()
        sm.setup_directories(d)
        for size in [(640, 480), (1920, 1080), (37, 91), (4000, 3000), (1, 1)]:
            lines = []
            for _ in range(60):
                xc, yc, w, h = (rnd.randint(0, 1000000) / 1e6 for _ in range(4))
                lines.append(f"{rnd.randint(0, 9)} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}")
                lines.append(f"1 " + " ".join(f"{rnd.randint(0, 1000000) / 1e6:.6f}" for _ in range(6)))
            p = os.path.join(sm.labels_dir, "x.txt")
            text = "\n".join(lines) + "\n"
            open(p, "w", newline="").write(text)
            anns = sm.load_labels("x.png", *size)
            # in-image rectangles: clamping changes boxes that stick out of the image, so only
            # polygons and boxes that fit are expected to be stable
            sm.save_labels("x.png", anns, *size)
            out = open(p, newline="").read().split("\n")
            for old, new in zip(lines, out):
                vals_old, vals_new = old.split()[1:], new.split()[1:]
                if len(vals_old) == 4:
                    xc, yc, w, h = map(float, vals_old)
                    if xc - w / 2 < 0 or yc - h / 2 < 0 or xc + w / 2 > 1 or yc + h / 2 > 1:
                        continue
                assert all(abs(float(a) - float(b)) <= 1.5e-6 for a, b in zip(vals_old, vals_new)), (size, old, new)


# --- save target under filter / search ---------------------------------------------------------

def test_unlabeled_filter_text_edit_goes_to_the_shown_image(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path, ("a.png", "b.png", "c.png"))
    (root / "labels" / "a.txt").write_text(RECT + "\n")
    app = make_app(root)
    app.load_image("b.png")
    app.layout.cmb_filter.set("Unlabeled")
    app.file_panel.refresh(app.current_img_name)
    assert app.file_panel.filtered_files == ["b.png", "c.png"] and app.current_img_name == "b.png"
    app.root.update()
    app.layout.txt_display.insert("end", "0 0.5 0.5 0.1 0.1")
    app.root.update()
    app.txt_editor.flush()
    assert (root / "labels" / "b.txt").exists()
    assert not (root / "labels" / "c.txt").exists()
    assert (root / "labels" / "a.txt").read_text() == RECT + "\n"
    assert app.current_img_name == "b.png" and len(app.annotations) == 1


def test_unlabeled_filter_undo_and_class_change_hit_the_right_file(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path, ("a.png", "b.png", "c.png"))
    app = make_app(root)
    app.layout.cmb_filter.set("Unlabeled")
    app.file_panel.refresh(app.current_img_name)
    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [1, 1, 30, 30]})  # a.png leaves the list
    assert app.file_panel.filtered_files == ["b.png", "c.png"]
    app.select_annotation(0)
    app.choose_class(2)
    assert (root / "labels" / "a.txt").read_text().startswith("2 ")
    app.undo()
    assert (root / "labels" / "a.txt").read_text().startswith("0 ")
    app.undo()
    assert not (root / "labels" / "a.txt").exists()
    assert not (root / "labels" / "b.txt").exists() and not (root / "labels" / "c.txt").exists()
    assert app.current_img_name == "a.png"


def test_search_active_arrow_navigation_then_save_goes_to_the_loaded_image(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path, ("img1.png", "img2.png", "zzz.png"))
    app = make_app(root)
    app.layout.ent_search.insert(0, "img")
    app.file_panel.refresh(app.current_img_name)
    app.next_image()
    assert app.current_img_name == "img2.png"
    app.layout.ent_search.delete(0, "end")
    app.layout.ent_search.insert(0, "zzz")
    app.file_panel.refresh(app.current_img_name)  # loaded image is not in the list any more
    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [1, 1, 30, 30]})
    assert (root / "labels" / "img2.txt").exists()
    assert not (root / "labels" / "zzz.txt").exists() and not (root / "labels" / "img1.txt").exists()


# --- txt editor debounce -----------------------------------------------------------------------

def _type(app, text="2 0.5 0.5 0.1 0.1"):
    app.root.update()
    app.layout.txt_display.insert("end", text)
    app.root.update()


def test_edit_then_listbox_click_on_other_image_saves_to_the_original(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    app = make_app(root)
    assert app.current_img_name == "a.png"
    _type(app)
    app.file_listbox.selection_clear(0, "end")
    app.file_listbox.selection_set(1)
    app.file_panel._on_listbox_select(None)  # what a click does
    assert app.current_img_name == "b.png"
    assert "2 0.5 0.5 0.1 0.1" in (root / "labels" / "a.txt").read_text()
    assert not (root / "labels" / "b.txt").exists()
    assert app.layout.txt_display.get("1.0", "end-1c") == ""


def test_edit_then_next_image_and_waiting_for_the_timer_never_touches_the_next_file(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    app = make_app(root)
    _type(app)
    app.next_image()
    for _ in range(8):  # let any stale debounce timer fire
        app.root.after(100, lambda: None)
        app.root.update()
        app.root.after(100)
    app.root.update()
    assert (root / "labels" / "a.txt").exists() and not (root / "labels" / "b.txt").exists()
    assert app.txt_editor._timer is None and app.txt_editor._pending_name is None


def test_edit_then_prev_image_via_second_edit_each_goes_to_its_own_file(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    app = make_app(root)
    _type(app, "0 0.1 0.1 0.1 0.1")
    app.next_image()
    _type(app, "1 0.2 0.2 0.2 0.2")
    app.prev_image()
    assert (root / "labels" / "a.txt").read_text().strip() == "0 0.1 0.1 0.1 0.1"
    assert (root / "labels" / "b.txt").read_text().strip() == "1 0.2 0.2 0.2 0.2"


def test_edit_then_folder_switch_saves_into_the_old_folder(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    other = tmp_path / "other"
    (other / "labels").mkdir(parents=True)
    Image.new("RGB", (50, 50)).save(other / "a.png")  # same file name in another folder
    app = make_app(root)
    _type(app)
    open_folder(app, other)
    assert (root / "labels" / "a.txt").exists()
    assert not (other / "labels" / "a.txt").exists()


def test_edit_then_close_flushes(make_app, tmp_path, dialogs, monkeypatch):
    root = make_folder(tmp_path)
    app = make_app(root)
    _type(app)
    monkeypatch.setattr(app.root, "destroy", lambda: None)
    app.on_close()
    assert (root / "labels" / "a.txt").exists()


def test_focus_out_flushes_pending_edit(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path)
    app = make_app(root)
    _type(app)
    app.txt_editor.flush()  # the FocusOut binding calls exactly this
    assert (root / "labels" / "a.txt").exists() and app.txt_editor._timer is None


def test_edit_while_unlabeled_filter_hides_nothing_wrong_when_file_becomes_labeled(make_app, tmp_path, dialogs):
    root = make_folder(tmp_path, ("a.png", "b.png"))
    app = make_app(root)
    app.layout.cmb_filter.set("Unlabeled")
    app.file_panel.refresh(app.current_img_name)
    _type(app)
    app.next_image()  # a.png becomes labeled during the flush, list is rebuilt
    assert (root / "labels" / "a.txt").exists() and not (root / "labels" / "b.txt").exists()
    assert app.current_img_name == "b.png"


# --- dataset overwrite scope -------------------------------------------------------------------

def _tree(path):
    out = {}
    for base, _, files in os.walk(path):
        for f in files:
            p = os.path.join(base, f)
            out[os.path.relpath(p, path)] = hashlib.md5(open(p, "rb").read()).hexdigest()
    return out


@pytest.mark.parametrize("out_is_source", [False, True])
def test_overwrite_only_clears_dataset_train_val_test(tmp_path, out_is_source):
    src = tmp_path / "src"
    (src / "labels").mkdir(parents=True)
    names = []
    for i in range(8):
        Image.new("RGB", (8, 8), (i, i, i)).save(src / f"i{i}.png")
        (src / "labels" / f"i{i}.txt").write_text("0 0.5 0.5 0.1 0.1\n")
        names.append(f"i{i}.png")
    (src / "train").mkdir()
    (src / "train" / "mine.txt").write_text("user folder named train next to the source")
    out = src if out_is_source else tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "notes.txt").write_text("keep me")
    (out / "dataset").mkdir(exist_ok=True)
    (out / "dataset" / "README.md").write_text("keep me too")
    (out / "dataset" / "extra").mkdir()
    (out / "dataset" / "extra" / "x.bin").write_bytes(b"1")
    for split in ("train", "val", "test"):
        (out / "dataset" / split / "images").mkdir(parents=True)
        (out / "dataset" / split / "images" / "old.png").write_bytes(b"old")
    before_src_files = {k: v for k, v in _tree(src).items() if not k.startswith("dataset")}
    n = DatasetGenerator.generate_yolo_dataset(names, str(src), str(src / "labels"), str(out), ["a"],
                                               seed=1, overwrite=True)
    assert n == 8
    assert (out / "notes.txt").read_text() == "keep me"
    assert (out / "dataset" / "README.md").read_text() == "keep me too"
    assert (out / "dataset" / "extra" / "x.bin").read_bytes() == b"1"
    for split in ("train", "val", "test"):
        assert not (out / "dataset" / split / "images" / "old.png").exists()
    after_src = {k: v for k, v in _tree(src).items() if not k.startswith("dataset")}
    assert after_src == {k: v for k, v in before_src_files.items() if k in after_src} and set(before_src_files) <= set(after_src)
    assert (src / "train" / "mine.txt").exists()


def test_overwrite_with_no_labeled_images_deletes_nothing(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    Image.new("RGB", (4, 4)).save(src / "a.png")
    out = tmp_path / "out"
    (out / "dataset" / "train").mkdir(parents=True)
    (out / "dataset" / "train" / "keep.txt").write_text("x")
    assert DatasetGenerator.generate_yolo_dataset(["a.png"], str(src), str(src), str(out), [], overwrite=True) == 0
    assert (out / "dataset" / "train" / "keep.txt").exists()
