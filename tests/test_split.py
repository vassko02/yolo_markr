"""Unit tests for the split sizing, yaml quoting, overwrite protection and slider rebalancing."""

import os
import re

import pytest

from data.dataset_generator import DatasetGenerator, compute_split_sizes, yaml_quote
from ui.dialogs import rebalance_ratios


class TestSplitSizes:
    def test_regular_split(self):
        assert compute_split_sizes(20, 0.7, 0.15, 0.15) == {"train": 14, "val": 3, "test": 3}

    def test_leftover_goes_to_test(self):
        assert compute_split_sizes(10, 0.5, 0.25, 0.25) == {"train": 5, "val": 2, "test": 3}

    def test_no_test_split_never_receives_images(self):
        for total in range(1, 40):
            sizes = compute_split_sizes(total, 0.8, 0.2, 0.0)
            assert sizes["test"] == 0 and sum(sizes.values()) == total

    def test_no_test_split_leftover_goes_to_train(self):
        assert compute_split_sizes(7, 0.8, 0.2, 0.0) == {"train": 6, "val": 1, "test": 0}

    def test_val_gets_at_least_one_image_when_requested(self):
        for total in range(2, 40):
            assert compute_split_sizes(total, 0.7, 0.15, 0.15)["val"] >= 1
            assert compute_split_sizes(total, 0.9, 0.1, 0.0)["val"] >= 1

    def test_train_gets_an_image_when_requested(self):
        assert compute_split_sizes(1, 0.7, 0.15, 0.15) == {"train": 1, "val": 0, "test": 0}

    def test_zero_ratio_split_stays_empty(self):
        sizes = compute_split_sizes(3, 1.0, 0.0, 0.0)
        assert sizes == {"train": 3, "val": 0, "test": 0}

    @pytest.mark.parametrize("total", range(0, 60))
    def test_sizes_always_add_up(self, total):
        sizes = compute_split_sizes(total, 0.7, 0.15, 0.15)
        assert sum(sizes.values()) == total and min(sizes.values()) >= 0

    def test_ratios_slightly_above_one_cannot_overflow(self):
        sizes = compute_split_sizes(1000, 1.01, 0.0, 0.0)
        assert sum(sizes.values()) == 1000


def test_yaml_quote_escapes_apostrophe():
    assert yaml_quote("o'brien") == "'o''brien'"
    assert yaml_quote("plain") == "'plain'"


@pytest.fixture
def source(tmp_path, make_image):
    def _make(n):
        src = tmp_path / "src"
        (src / "labels").mkdir(parents=True, exist_ok=True)
        names = []
        for i in range(n):
            make_image(src / f"i{i:03d}.png", (8, 8))
            (src / "labels" / f"i{i:03d}.txt").write_text("0 0.5 0.5 0.1 0.1\n")
            names.append(f"i{i:03d}.png")
        return names, str(src), str(src / "labels"), str(tmp_path / "out")
    return _make


def export(src, classes=("a",), **kw):
    names, img_dir, lbl_dir, out = src
    return DatasetGenerator.generate_yolo_dataset(names, img_dir, lbl_dir, out, list(classes), **kw)


def list_split(out, split):
    d = os.path.join(out, "dataset", split, "images")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def test_zero_test_ratio_creates_no_test_folder_and_no_images_there(source):
    src = source(11)
    export(src, train_ratio=0.8, val_ratio=0.2, test_ratio=0.0, seed=1)
    assert not os.path.exists(os.path.join(src[3], "dataset", "test"))
    assert len(list_split(src[3], "train")) + len(list_split(src[3], "val")) == 11


def test_seed_makes_the_split_reproducible_without_touching_global_random(source):
    src = source(20)
    export(src, seed=5)
    first = list_split(src[3], "train")
    export(src, seed=5, overwrite=True)
    assert list_split(src[3], "train") == first
    export(src, seed=6, overwrite=True)
    assert list_split(src[3], "train") != first


def test_existing_dataset_requires_overwrite(source):
    src = source(6)
    export(src, seed=1)
    assert DatasetGenerator.dataset_exists(src[3])
    with pytest.raises(FileExistsError):
        export(src, seed=1)


def test_overwrite_removes_the_old_files(source):
    src = source(10)
    export(src, seed=1)
    stale = os.path.join(src[3], "dataset", "train", "images", "stale.png")
    open(stale, "wb").close()
    export(src, seed=1, overwrite=True)
    assert not os.path.exists(stale)


def test_dataset_exists_is_false_for_missing_or_empty_folder(tmp_path):
    assert not DatasetGenerator.dataset_exists(str(tmp_path))
    (tmp_path / "dataset").mkdir()
    assert not DatasetGenerator.dataset_exists(str(tmp_path))


def test_yaml_names_are_escaped(source):
    src = source(4)
    export(src, classes=("it's", "plain"), seed=1)
    text = open(os.path.join(src[3], "dataset", "data.yaml"), encoding="utf-8").read()
    assert "names: ['it''s', 'plain']" in text


def test_yaml_never_points_to_a_missing_folder(source):
    for n in range(1, 6):
        src = source(n)
        export(src, seed=1, overwrite=True)
        base = os.path.join(src[3], "dataset")
        text = open(os.path.join(base, "data.yaml"), encoding="utf-8").read()
        for key in ("train", "val", "test"):
            match = re.search(rf"^{key}: (.+)$", text, re.M)
            if match:
                assert os.path.isdir(os.path.join(base, match.group(1))), (n, key)


def test_nothing_is_deleted_when_there_is_nothing_to_export(tmp_path):
    keep = tmp_path / "out" / "dataset" / "train"
    keep.mkdir(parents=True)
    (keep / "keep.txt").write_text("x")
    assert DatasetGenerator.generate_yolo_dataset([], str(tmp_path), str(tmp_path), str(tmp_path / "out"), [],
                                                  overwrite=True) == 0
    assert (keep / "keep.txt").exists()


def test_negative_ratio_is_rejected(source):
    with pytest.raises(ValueError):
        export(source(4), train_ratio=1.2, val_ratio=-0.2, test_ratio=0.0)


class TestRebalance:
    @pytest.mark.parametrize("active", ["train", "val", "test"])
    @pytest.mark.parametrize("value", [0, 1, 33, 50, 99, 100])
    def test_sum_stays_100(self, active, value):
        values = {"train": 70, "val": 15, "test": 15}
        values[active] = value
        assert sum(rebalance_ratios(active, values).values()) == 100

    def test_others_keep_their_proportion(self):
        out = rebalance_ratios("train", {"train": 40, "val": 15, "test": 15})
        assert out == {"train": 40, "val": 30, "test": 30}

    def test_full_slider_zeroes_the_others(self):
        assert rebalance_ratios("val", {"train": 70, "val": 100, "test": 15}) == {"train": 0, "val": 100, "test": 0}

    def test_both_others_zero_split_evenly_for_every_slider(self):
        # Used to be wrong for the test slider (remainder was derived from the wrong slider).
        assert rebalance_ratios("test", {"train": 0, "val": 0, "test": 40}) == {"train": 30, "val": 30, "test": 40}
        assert rebalance_ratios("train", {"train": 40, "val": 0, "test": 0}) == {"train": 40, "val": 30, "test": 30}
