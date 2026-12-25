"""Characterization tests for data/dataset_generator.py."""

import os
import random
import re
import stat
from pathlib import Path

import pytest

import data.dataset_generator as dg
from data.dataset_generator import DatasetGenerator


@pytest.fixture
def pairs(tmp_path, make_image):
    """Factory: n image+label pairs in tmp_path/src."""
    def _make(n, unlabeled=0):
        src = tmp_path / "src"
        (src / "labels").mkdir(parents=True, exist_ok=True)
        names = []
        for i in range(n + unlabeled):
            name = f"img_{i:03d}.png"
            make_image(src / name, (8, 8))
            if i < n:
                (src / "labels" / f"img_{i:03d}.txt").write_text(f"0 0.5 0.5 0.1 0.1 # {i}\n")
            names.append(name)
        return names, str(src), str(src / "labels"), str(tmp_path / "out")
    return _make


def gen(p, classes=("a", "b"), **kw):
    names, img_dir, lbl_dir, out = p
    return DatasetGenerator.generate_yolo_dataset(names, img_dir, lbl_dir, out, list(classes), **kw)


def split_files(out, split, kind):
    d = os.path.join(out, "dataset", split, kind)
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def test_default_split_counts_and_return(pairs):
    p = pairs(20)
    random.seed(1)
    assert gen(p) == 20
    out = p[3]
    assert [len(split_files(out, s, "images")) for s in ("train", "val", "test")] == [14, 3, 3]
    assert [len(split_files(out, s, "labels")) for s in ("train", "val", "test")] == [14, 3, 3]


def test_no_overlap_and_everything_copied(pairs):
    p = pairs(30)
    random.seed(2)
    gen(p)
    out = p[3]
    seen = []
    for s in ("train", "val", "test"):
        imgs = split_files(out, s, "images")
        lbls = split_files(out, s, "labels")
        assert [os.path.splitext(i)[0] for i in imgs] == [os.path.splitext(l)[0] for l in lbls]
        seen += imgs
    assert sorted(seen) == sorted(p[0])
    assert len(seen) == len(set(seen))


def test_label_content_copied_verbatim(pairs):
    p = pairs(10)
    gen(p)
    out = p[3]
    for s in ("train", "val", "test"):
        for l in split_files(out, s, "labels"):
            i = int(re.search(r"(\d+)", l).group(1))
            text = open(os.path.join(out, "dataset", s, "labels", l)).read()
            assert text == f"0 0.5 0.5 0.1 0.1 # {i}\n"


def test_images_without_label_are_skipped(pairs):
    p = pairs(10, unlabeled=4)
    assert gen(p) == 10
    out = p[3]
    total = sum(len(split_files(out, s, "images")) for s in ("train", "val", "test"))
    assert total == 10


def test_custom_ratios_truncate_and_test_gets_remainder(pairs):
    p = pairs(10)
    gen(p, train_ratio=0.5, val_ratio=0.25, test_ratio=0.25)
    out = p[3]
    # int(5.0)=5, int(2.5)=2, remainder 3
    assert [len(split_files(out, s, "images")) for s in ("train", "val", "test")] == [5, 2, 3]


def test_no_test_split_leaves_no_test_dir_and_empty_yaml_key(pairs):
    p = pairs(10)
    gen(p, train_ratio=0.8, val_ratio=0.2, test_ratio=0.0)
    out = p[3]
    assert not os.path.exists(os.path.join(out, "dataset", "test"))
    yaml = open(os.path.join(out, "dataset", "data.yaml"), encoding="utf-8").read()
    assert yaml == "train: ./train/images\nval: ./val/images\ntest:\n\nnc: 2\nnames: ['a', 'b']\n"


def test_data_yaml_with_test(pairs):
    p = pairs(10)
    gen(p, classes=("cat", "dög"))
    yaml = open(os.path.join(p[3], "dataset", "data.yaml"), encoding="utf-8").read()
    assert yaml == "train: ./train/images\nval: ./val/images\ntest: ./test/images\n\nnc: 2\nnames: ['cat', 'dög']\n"


def test_seeded_split_is_reproducible(pairs, tmp_path):
    p = pairs(20)
    random.seed(7)
    gen(p)
    first = split_files(p[3], "train", "images")
    import shutil
    shutil.rmtree(os.path.join(p[3], "dataset"))
    random.seed(7)
    gen(p)
    assert split_files(p[3], "train", "images") == first


@pytest.mark.parametrize("ratios", [(0.5, 0.5, 0.5), (0.5, 0.2, 0.2), (1.0, 0.0, 0.1)])
def test_bad_ratio_sum_raises(pairs, ratios):
    p = pairs(5)
    with pytest.raises(ValueError):
        gen(p, train_ratio=ratios[0], val_ratio=ratios[1], test_ratio=ratios[2])
    assert not os.path.exists(os.path.join(p[3], "dataset"))


def test_ratio_tolerance_accepted(pairs):
    p = pairs(5)
    assert gen(p, train_ratio=0.7, val_ratio=0.15, test_ratio=0.1501) == 5


def test_no_valid_pairs_returns_zero_and_writes_nothing(pairs):
    p = pairs(0, unlabeled=3)
    assert gen(p) == 0
    assert not os.path.exists(os.path.join(p[3], "dataset"))


def test_empty_file_list(tmp_path):
    assert DatasetGenerator.generate_yolo_dataset([], str(tmp_path), str(tmp_path), str(tmp_path / "o"), []) == 0


@pytest.mark.parametrize("n", [1, 2, 3])
def test_yaml_paths_exist_for_small_datasets(pairs, n):
    p = pairs(n)
    gen(p)
    base = os.path.join(p[3], "dataset")
    yaml = open(os.path.join(base, "data.yaml"), encoding="utf-8").read()
    for key in ("train", "val"):
        rel = re.search(rf"^{key}: (.+)$", yaml, re.M).group(1)
        assert os.path.isdir(os.path.normpath(os.path.join(base, rel))), key


# --- source / export overlap and atomic replacement ---------------------------------------------

def _old_export(out, marker=b"old"):
    """A complete previous export plus an unrelated file inside dataset/."""
    ds = out / "dataset"
    for split in ("train", "val", "test"):
        (ds / split / "images").mkdir(parents=True)
        (ds / split / "labels").mkdir(parents=True)
        (ds / split / "images" / f"{split}.png").write_bytes(marker)
        (ds / split / "labels" / f"{split}.txt").write_bytes(marker)
    (ds / "data.yaml").write_text("old yaml")
    (ds / "README.md").write_text("keep")
    return ds


def _snapshot(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


def _leftovers(out):
    return [p.name for p in out.iterdir() if ".tmp-" in p.name]


@pytest.mark.parametrize("image_sub, labels_sub", [
    ("train/images", "train/labels"),   # reopened previous export
    ("train", "train"),                 # folder equals the split itself
    ("val/images/..", "val/labels"),    # `..` must not hide the overlap
    ("test", None),                     # only the image folder overlaps
    (None, "val/labels"),               # only the label folder overlaps
])
def test_source_inside_replaced_split_is_refused_before_anything_is_deleted(tmp_path, make_image, image_sub, labels_sub):
    out = tmp_path / "out"
    ds = _old_export(out)
    src = tmp_path / "src"
    src.mkdir()
    make_image(src / "a.png", (8, 8))
    (src / "a.txt").write_text("0 0.5 0.5 0.1 0.1\n")
    image_dir = str(ds / image_sub) if image_sub else str(src)
    labels_dir = str(ds / labels_sub) if labels_sub else str(src)
    before = _snapshot(out)
    with pytest.raises(ValueError, match="would be replaced"):
        DatasetGenerator.generate_yolo_dataset(["a.png"], image_dir, labels_dir, str(out), ["a"], overwrite=True)
    assert _snapshot(out) == before and not _leftovers(out)


def test_export_next_to_a_reopened_export_keeps_the_sources(tmp_path):
    """Opening X/dataset/train/images and exporting into X again must not delete that folder."""
    out = tmp_path / "x"
    ds = _old_export(out)
    images = ds / "train" / "images"
    (images / "labels").mkdir()
    (images / "labels" / "train.txt").write_text("0 0.5 0.5 0.1 0.1\n")
    before = _snapshot(out)
    with pytest.raises(ValueError):
        DatasetGenerator.generate_yolo_dataset(["train.png"], str(images), str(images / "labels"), str(out), [],
                                               overwrite=True)
    assert _snapshot(out) == before


def test_source_inside_dataset_but_outside_the_splits_is_allowed(tmp_path, make_image):
    out = tmp_path / "out"
    ds = _old_export(out)
    extra = ds / "extra"
    (extra / "labels").mkdir(parents=True)
    make_image(extra / "a.png", (8, 8))
    (extra / "labels" / "a.txt").write_text("0 0.5 0.5 0.1 0.1\n")
    n = DatasetGenerator.generate_yolo_dataset(["a.png"], str(extra), str(extra / "labels"), str(out), ["a"],
                                               overwrite=True)
    assert n == 1
    assert (extra / "a.png").exists() and (ds / "README.md").read_text() == "keep"
    assert not (ds / "val" / "images" / "val.png").exists()


def test_successful_overwrite_replaces_the_old_export_and_leaves_no_temp_folder(pairs):
    p = pairs(10)
    out = Path(p[3])
    ds = _old_export(out)
    assert gen(p, overwrite=True) == 10
    assert not (ds / "train" / "images" / "train.png").exists()
    assert (ds / "README.md").read_text() == "keep"
    assert "nc: 2" in (ds / "data.yaml").read_text()
    assert sum(len(split_files(p[3], s, "images")) for s in ("train", "val", "test")) == 10
    assert not _leftovers(out)


def test_failure_while_copying_keeps_the_old_export_and_removes_the_temp_folder(pairs, monkeypatch):
    p = pairs(10)
    out = Path(p[3])
    _old_export(out)
    before = _snapshot(out)
    calls = []

    def failing_copy(job):
        calls.append(job)
        if len(calls) == 4:
            raise OSError("disk full")
        dg.shutil.copy2(*job)

    monkeypatch.setattr(dg, "_copy_file", failing_copy)
    with pytest.raises(OSError, match="disk full"):
        gen(p, overwrite=True)
    assert _snapshot(out) == before and not _leftovers(out)


def test_failure_while_swapping_restores_the_old_export(pairs, monkeypatch):
    p = pairs(10)
    out = Path(p[3])
    _old_export(out)
    before = _snapshot(out)
    real_replace, count = os.replace, []

    def flaky_replace(src, dst):
        count.append(src)
        if len(count) == 6:  # 4 old items are parked, then the 2nd new item fails
            raise PermissionError("locked")
        real_replace(src, dst)

    monkeypatch.setattr(dg.os, "replace", flaky_replace)
    with pytest.raises(PermissionError):
        gen(p, overwrite=True)
    assert _snapshot(out) == before and not _leftovers(out)


def test_failed_rollback_keeps_the_temp_folder_with_the_old_export(pairs, monkeypatch):
    p = pairs(10)
    out = Path(p[3])
    _old_export(out)
    real_replace, count = os.replace, []

    def always_failing_after_parking(src, dst):
        count.append(src)
        if len(count) > 4:
            raise PermissionError("locked")
        real_replace(src, dst)

    monkeypatch.setattr(dg.os, "replace", always_failing_after_parking)
    with pytest.raises(OSError, match="could not be fully restored"):
        gen(p, overwrite=True)
    leftovers = _leftovers(out)
    assert len(leftovers) == 1
    assert (out / leftovers[0] / "previous" / "train" / "images" / "train.png").read_bytes() == b"old"


def test_declined_overwrite_creates_no_temp_folder(pairs):
    p = pairs(5)
    out = Path(p[3])
    _old_export(out)
    with pytest.raises(FileExistsError):
        gen(p)
    assert not _leftovers(out)


# --- read-only files and leftover staging folders ------------------------------------------------

def _make_read_only(folder):
    for path in Path(folder).rglob("*"):
        if path.is_file():
            os.chmod(path, stat.S_IREAD)


def test_export_of_read_only_sources_leaves_no_staging_folder_even_when_replacing_it(pairs):
    p = pairs(10)
    out = Path(p[3])
    _make_read_only(p[1])
    _make_read_only(p[2])
    leftovers = []
    assert gen(p, on_leftover=leftovers.append) == 10  # copy2 carries the read-only flag over
    # the second export replaces read-only files, which end up in (and must be removed from) the staging folder
    assert gen(p, overwrite=True, on_leftover=leftovers.append) == 10
    assert not _leftovers(out) and leftovers == []
    assert sum(len(split_files(p[3], s, "images")) for s in ("train", "val", "test")) == 10


def test_unremovable_staging_folder_is_reported_and_the_export_still_succeeds(pairs, monkeypatch):
    p = pairs(10)
    out = Path(p[3])

    def failing_remove(path):
        raise PermissionError("locked")

    monkeypatch.setattr(dg, "_remove_tree", failing_remove)
    leftovers = []
    assert gen(p, on_leftover=leftovers.append) == 10
    assert [Path(path).name for path in leftovers] == _leftovers(out) and len(leftovers) == 1
    assert Path(leftovers[0]).parent == out
    assert (out / "dataset" / "data.yaml").is_file()
