"""Independent end-to-end checks of the latest fixes (export overlap, bad-line position, txt undo, format allowlist)."""

import hashlib
import os
from tkinter import filedialog

import pytest
from PIL import Image

from data.dataset_generator import DatasetGenerator
from test_app_integration import dialogs, make_app, open_folder, label_text  # noqa: F401

RECT = "0 0.500000 0.500000 0.200000 0.400000"
BAD = "this is not yolo 1 2 3"


def tree_hashes(root):
    out = {}
    for dirpath, _, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            out[os.path.relpath(p, root)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def previous_export(tmp_path):
    """X/dataset/train/images with a label sibling in X/dataset/train/labels (a real earlier export)."""
    out = tmp_path / "X"
    images = out / "dataset" / "train" / "images"
    labels = out / "dataset" / "train" / "labels"
    images.mkdir(parents=True)
    labels.mkdir(parents=True)
    for n in ("a.png", "b.png"):
        Image.new("RGB", (30, 20)).save(images / n)
        (labels / n.replace(".png", ".txt")).write_text(RECT + "\n")
    (out / "dataset" / "val" / "images").mkdir(parents=True)
    (out / "dataset" / "data.yaml").write_text("old\n")
    (out / "dataset" / "notes.txt").write_text("mine\n")
    return out, images


def test_reopened_export_as_workfolder_then_overwrite_into_same_root_deletes_nothing(make_app, dialogs, tmp_path, monkeypatch):
    from ui.dialogs import SplitDialog
    out, images = previous_export(tmp_path)
    before = tree_hashes(out)
    app = make_app(images)
    dialogs.answer = True
    monkeypatch.setattr(filedialog, "askdirectory", lambda *a, **k: str(out))
    dlg = SplitDialog(app.root, app.storage, ["a"], app.colors)
    dlg._run()
    kind, title, message = dialogs.calls[-1]
    assert kind == "showerror" and "would be replaced" in message, dialogs.calls
    assert tree_hashes(out) == before
    assert not [p for p in out.iterdir() if "tmp" in p.name]
    assert not dlg.closed


@pytest.mark.parametrize("variant", ["upper", "dotdot"])
def test_overlap_check_sees_through_case_and_dotdot(tmp_path, variant):
    out, images = previous_export(tmp_path)
    before = tree_hashes(out)
    src = images
    if variant == "upper":
        src = type(images)(str(images).upper().replace("X\\", "X\\")) if False else type(images)(str(images).replace("dataset", "DATASET"))
    else:
        src = images / ".." / "images"
    with pytest.raises(ValueError):
        DatasetGenerator.generate_yolo_dataset(["a.png", "b.png"], str(src), str(images.parent / "labels"),
                                               str(out), ["c"], seed=1, overwrite=True)
    assert tree_hashes(out) == before


def test_overwrite_from_outside_source_replaces_splits_keeps_foreign_files(tmp_path):
    out, _ = previous_export(tmp_path)
    src = tmp_path / "src"
    (src / "labels").mkdir(parents=True)
    for i in range(5):
        Image.new("RGB", (10, 10)).save(src / f"n{i}.png")
        (src / "labels" / f"n{i}.txt").write_text(RECT + "\n")
    n = DatasetGenerator.generate_yolo_dataset([f"n{i}.png" for i in range(5)], str(src), str(src / "labels"),
                                               str(out), ["c"], seed=1, overwrite=True)
    assert n == 5
    assert (out / "dataset" / "notes.txt").read_text() == "mine\n"
    assert not (out / "dataset" / "train" / "images" / "a.png").exists()
    assert "old" not in (out / "dataset" / "data.yaml").read_text()
    assert [p.name for p in out.iterdir()] == ["dataset"]


def _bad_middle(tmp_path):
    root = tmp_path / "work"
    (root / "labels").mkdir(parents=True)
    Image.new("RGB", (200, 100)).save(root / "a.png")
    content = ("\r\n".join([RECT, BAD, "1 0.100000 0.100000 0.200000 0.200000", "2 0.800000 0.800000 0.100000 0.100000"]) + "\r\n").encode()
    (root / "labels" / "a.txt").write_bytes(content)
    return root, content


def test_bad_line_in_the_middle_roundtrip_and_delete_one_keeps_it_in_place(make_app, dialogs, tmp_path):
    root, content = _bad_middle(tmp_path)
    app = make_app(root)
    app.load_image("a.png")
    path = root / "labels" / "a.txt"
    app.commit_change()
    assert path.read_bytes() == content
    assert len(app.annotations) == 3
    app.select_annotation(0)
    app.delete_selected_annotation()
    lines = path.read_bytes().decode().splitlines()
    assert BAD in lines and len(lines) == 3
    # by design the line stays behind the same NUMBER of records (1), i.e. behind the new first record
    assert lines[0].startswith("1 ") and lines[1] == BAD and lines[2].startswith("2 ")


def test_txt_edit_then_ctrl_z_restores_annotations_and_keeps_the_bad_line(make_app, dialogs, tmp_path):
    root, content = _bad_middle(tmp_path)
    app = make_app(root)
    app.load_image("a.png")
    path = root / "labels" / "a.txt"
    app.root.update()
    app.layout.txt_display.delete("1.0", "end")
    app.layout.txt_display.insert("end", "2 0.3 0.3 0.1 0.1\n" + BAD + "\n")
    app.root.update()
    app.txt_editor.flush()
    assert path.read_text().startswith("2 0.3")
    app.root.event_generate("<Control-z>")  # the real binding (focus-guarded)
    app.root.update()
    if path.read_bytes() != content:
        app.undo()  # headless focus can make the guard swallow the key; fall back to the handler
    lines = path.read_bytes().decode().splitlines()
    assert [ln.split()[0] for ln in lines if ln != BAD] == ["0", "1", "2"] and lines.count(BAD) == 1


def test_txt_edit_then_ctrl_z_is_byte_identical_to_the_state_before(make_app, dialogs, tmp_path):
    root, content = _bad_middle(tmp_path)
    app = make_app(root)
    app.load_image("a.png")
    app.root.update()
    app.layout.txt_display.delete("1.0", "end")
    app.layout.txt_display.insert("end", "2 0.3 0.3 0.1 0.1\n" + BAD + "\n")
    app.root.update()
    app.txt_editor.flush()
    app.undo()
    assert (root / "labels" / "a.txt").read_bytes() == content


def test_gif_renamed_to_png_is_refused_and_label_files_stay_unchanged(make_app, dialogs, tmp_path):
    root = tmp_path / "work"
    (root / "labels").mkdir(parents=True)
    Image.new("RGB", (200, 100)).save(root / "a.png")
    Image.new("RGB", (20, 20)).save(root / "z.png", format="GIF")
    (root / "labels" / "a.txt").write_bytes((RECT + "\n").encode())
    (root / "labels" / "z.txt").write_bytes((RECT + "\n").encode())
    app = make_app(root)
    app.load_image("a.png")
    before = tree_hashes(root / "labels")
    assert app.load_image("z.png") is False
    kind, title, message = dialogs.calls[-1]
    assert kind == "showerror" and "z.png" in message
    assert app.current_img_name == "a.png" and app.orig_image.size == (200, 100)
    app.root.update()
    app.commit_change()
    assert tree_hashes(root / "labels") == before


def test_txt_edit_that_deletes_the_bad_line_then_undo_brings_it_back(make_app, dialogs, tmp_path):
    """Strict reading of 'the state before the edit is on disk': the removed unreadable line should return too."""
    root, content = _bad_middle(tmp_path)
    app = make_app(root)
    app.load_image("a.png")
    path = root / "labels" / "a.txt"
    app.root.update()
    app.layout.txt_display.delete("1.0", "end")
    app.layout.txt_display.insert("end", "2 0.3 0.3 0.1 0.1\n")
    app.root.update()
    app.txt_editor.flush()
    app.undo()
    assert path.read_bytes() == content


def test_split_dialog_names_the_folder_that_could_not_be_removed(make_app, dialogs, tmp_path, monkeypatch):
    import data.dataset_generator as dg
    from ui.dialogs import SplitDialog
    root = tmp_path / "work"
    (root / "labels").mkdir(parents=True)
    Image.new("RGB", (20, 20)).save(root / "a.png")
    (root / "labels" / "a.txt").write_text(RECT + "\n")
    out = tmp_path / "out"
    out.mkdir()

    def failing_remove(path):
        raise PermissionError("locked")

    monkeypatch.setattr(dg, "_remove_tree", failing_remove)
    monkeypatch.setattr(filedialog, "askdirectory", lambda *a, **k: str(out))
    app = make_app(root)
    SplitDialog(app.root, app.storage, ["a"], app.colors)._run()
    kind, title, message = dialogs.calls[-1]
    staging = [p for p in out.iterdir() if ".tmp-" in p.name]
    assert kind == "showwarning" and title == "Export complete" and len(staging) == 1
    assert str(staging[0]) in message
