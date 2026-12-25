"""Characterization tests for data/augmenter.py.

Randomness is controlled by patching random.choice / random.uniform inside the
module. Label correctness is verified against the pixels of the output image:
a coloured block is drawn on the source image, and the bbox derived from the
block's position in the augmented image must match the augmented label.
"""

import os

import pytest
from PIL import Image

import data.augmenter as aug_mod
from data.augmenter import DataAugmenter

BLOCK = (10, 4, 20, 10)  # x1, y1, x2, y2 in pixels on a 40x20 image (non-square)
RED = (255, 0, 0)
BG = (0, 0, 0)


@pytest.fixture
def src(tmp_path):
    """Non-square image with one red block + matching YOLO label (class 3)."""
    w, h = 40, 20
    img = Image.new("RGB", (w, h), BG)
    x1, y1, x2, y2 = BLOCK
    for x in range(x1, x2):
        for y in range(y1, y2):
            img.putpixel((x, y), RED)
    img_path = tmp_path / "in" / "pic.png"
    img_path.parent.mkdir()
    img.save(img_path)
    xc, yc = (x1 + x2) / 2 / w, (y1 + y2) / 2 / h
    bw, bh = (x2 - x1) / w, (y2 - y1) / h
    lbl_path = tmp_path / "in" / "pic.txt"
    lbl_path.write_text(f"3 {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}\n")
    return str(img_path), str(lbl_path), tmp_path / "out"


def force(monkeypatch, enabled=True, angle=90):
    """Make every coin flip `enabled` and every orthogonal angle `angle`."""
    def fake_choice(seq):
        seq = list(seq)
        return enabled if seq == [True, False] else angle
    monkeypatch.setattr(aug_mod.random, "choice", fake_choice)


def run(src, options):
    img_path, lbl_path, out = src
    n = DataAugmenter.augment_dataset(img_path, lbl_path, str(out), options)
    img_dir = out / "augmented_images"
    return n, img_dir


def read_aug(img_dir, idx=1):
    img = Image.open(img_dir / f"pic_aug_{idx}.png").convert("RGB")
    cid, *c = (img_dir / "labels" / f"pic_aug_{idx}.txt").read_text().split()
    return img, int(cid), [float(v) for v in c]


def red_bbox_norm(img):
    """Normalized YOLO (xc, yc, w, h) of the red block, from pixels."""
    xs, ys = [], []
    for x in range(img.width):
        for y in range(img.height):
            if img.getpixel((x, y)) == RED:
                xs.append(x)
                ys.append(y)
    x1, x2, y1, y2 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    W, H = img.size
    return [(x1 + x2) / 2 / W, (y1 + y2) / 2 / H, (x2 - x1) / W, (y2 - y1) / H]


class TestBaseline:
    def test_missing_image_returns_zero_and_creates_nothing(self, tmp_path):
        n = DataAugmenter.augment_dataset(str(tmp_path / "nope.png"), None, str(tmp_path / "o"), {"flip_horizontal": True})
        assert n == 0 and not (tmp_path / "o").exists()

    def test_no_augmentation_enabled_copies_original_only(self, src):
        n, img_dir = run(src, {"multiplier": 3})
        assert n == 0
        assert sorted(os.listdir(img_dir)) == ["labels", "pic.png"]
        assert os.listdir(img_dir / "labels") == ["pic.txt"]

    def test_original_label_content_preserved(self, src):
        _, lbl, _ = src
        _, img_dir = run(src, {"multiplier": 1})
        assert (img_dir / "labels" / "pic.txt").read_text() == open(lbl).read()


class TestFlips:
    def test_flip_horizontal(self, src, monkeypatch):
        force(monkeypatch)
        n, d = run(src, {"multiplier": 1, "flip_horizontal": True})
        assert n == 1
        img, cid, c = read_aug(d)
        assert cid == 3 and img.size == (40, 20)
        assert c == pytest.approx(red_bbox_norm(img), abs=1e-6)
        assert c[0] == pytest.approx(1 - 15 / 40)

    def test_flip_vertical(self, src, monkeypatch):
        force(monkeypatch)
        _, d = run(src, {"multiplier": 1, "flip_vertical": True})
        img, _, c = read_aug(d)
        assert c == pytest.approx(red_bbox_norm(img), abs=1e-6)
        assert c[1] == pytest.approx(1 - 7 / 20)

    def test_both_flips_equal_rotate_180(self, src, monkeypatch):
        force(monkeypatch)
        _, d = run(src, {"multiplier": 1, "flip_horizontal": True, "flip_vertical": True})
        img, _, c = read_aug(d)
        assert c == pytest.approx(red_bbox_norm(img), abs=1e-6)

    def test_flip_polygon_label(self, src, monkeypatch, tmp_path):
        img_path, _, out = src
        poly = tmp_path / "poly.txt"
        poly.write_text("1 0.1 0.2 0.5 0.2 0.3 0.8\n")
        force(monkeypatch)
        DataAugmenter.augment_dataset(img_path, str(poly), str(out), {"multiplier": 1, "flip_horizontal": True, "flip_vertical": True})
        c = (out / "augmented_images" / "labels" / "pic_aug_1.txt").read_text().split()
        assert [float(v) for v in c[1:]] == pytest.approx([0.9, 0.8, 0.5, 0.8, 0.7, 0.2])


class TestRotation:
    def test_rotate_180_bbox(self, src, monkeypatch):
        force(monkeypatch, angle=180)
        _, d = run(src, {"multiplier": 1, "rotate_orthogonal": True})
        img, _, c = read_aug(d)
        assert img.size == (40, 20)
        assert c == pytest.approx(red_bbox_norm(img), abs=1e-6)

    @pytest.mark.parametrize("angle", [90, 270])
    def test_rotate_swaps_image_size(self, src, monkeypatch, angle):
        force(monkeypatch, angle=angle)
        _, d = run(src, {"multiplier": 1, "rotate_orthogonal": True})
        img, _, _ = read_aug(d)
        assert img.size == (20, 40)

    @pytest.mark.parametrize("angle", [90, 270])
    def test_rotate_center_matches_pixels(self, src, monkeypatch, angle):
        force(monkeypatch, angle=angle)
        _, d = run(src, {"multiplier": 1, "rotate_orthogonal": True})
        img, _, c = read_aug(d)
        real = red_bbox_norm(img)
        assert c[:2] == pytest.approx(real[:2], abs=1e-6)

    @pytest.mark.parametrize("angle", [90, 270])
    def test_rotate_size_matches_pixels_non_square(self, src, monkeypatch, angle):
        force(monkeypatch, angle=angle)
        _, d = run(src, {"multiplier": 1, "rotate_orthogonal": True})
        img, _, c = read_aug(d)
        assert c == pytest.approx(red_bbox_norm(img), abs=1e-6)

    @pytest.mark.parametrize("angle", [90, 270])
    def test_rotate_square_image_bbox_matches_pixels(self, tmp_path, monkeypatch, angle):
        img = Image.new("RGB", (40, 40), BG)
        for x in range(5, 15):
            for y in range(20, 32):
                img.putpixel((x, y), RED)
        p = tmp_path / "pic.png"
        img.save(p)
        l = tmp_path / "pic.txt"
        l.write_text(f"0 {10/40:.6f} {26/40:.6f} {10/40:.6f} {12/40:.6f}\n")
        force(monkeypatch, angle=angle)
        DataAugmenter.augment_dataset(str(p), str(l), str(tmp_path / "o"), {"multiplier": 1, "rotate_orthogonal": True})
        out_img, _, c = read_aug(tmp_path / "o" / "augmented_images")
        assert c == pytest.approx(red_bbox_norm(out_img), abs=1e-6)

    @pytest.mark.parametrize("angle", [90, 180, 270])
    def test_rotate_polygon_points_match_pixels(self, tmp_path, monkeypatch, angle):
        """A single-pixel marker at a polygon vertex must land on the rotated vertex."""
        w, h = 40, 20
        img = Image.new("RGB", (w, h), BG)
        img.putpixel((30, 5), RED)
        p = tmp_path / "pic.png"
        img.save(p)
        l = tmp_path / "pic.txt"
        # 3-point polygon; first vertex at pixel centre of the marker.
        l.write_text(f"0 {30.5/w:.6f} {5.5/h:.6f} 0.1 0.1 0.2 0.9\n")
        force(monkeypatch, angle=angle)
        DataAugmenter.augment_dataset(str(p), str(l), str(tmp_path / "o"), {"multiplier": 1, "rotate_orthogonal": True})
        out_img, _, c = read_aug(tmp_path / "o" / "augmented_images")
        W, H = out_img.size
        px = [(x, y) for x in range(W) for y in range(H) if out_img.getpixel((x, y)) == RED]
        assert px == [(int(c[0] * W), int(c[1] * H))]


class TestPipeline:
    def test_multiplier_and_naming(self, src, monkeypatch):
        force(monkeypatch)
        n, d = run(src, {"multiplier": 3, "flip_horizontal": True})
        assert n == 3
        assert sorted(os.listdir(d)) == ["labels", "pic.png", "pic_aug_1.png", "pic_aug_2.png", "pic_aug_3.png"]
        assert sorted(os.listdir(d / "labels")) == ["pic.txt", "pic_aug_1.txt", "pic_aug_2.txt", "pic_aug_3.txt"]

    def test_label_format_six_decimals(self, src, monkeypatch):
        force(monkeypatch)
        _, d = run(src, {"multiplier": 1, "flip_horizontal": True})
        line = (d / "labels" / "pic_aug_1.txt").read_text().strip()
        assert line.startswith("3 ") and all(len(t.split(".")[1]) == 6 for t in line.split()[1:])

    def test_labels_too_false_copies_label_unchanged(self, src, monkeypatch):
        _, lbl, _ = src
        force(monkeypatch)
        _, d = run(src, {"multiplier": 1, "flip_horizontal": True, "labels_too": False})
        assert (d / "labels" / "pic_aug_1.txt").read_text() == open(lbl).read()

    def test_no_label_file_produces_image_only(self, src, monkeypatch):
        img_path, _, out = src
        force(monkeypatch)
        n = DataAugmenter.augment_dataset(img_path, None, str(out), {"multiplier": 1, "flip_horizontal": True})
        assert n == 1
        assert not (out / "augmented_images" / "labels" / "pic_aug_1.txt").exists()

    def test_never_modified_counts_zero(self, src, monkeypatch):
        force(monkeypatch, enabled=False)
        n, d = run(src, {"multiplier": 2, "flip_horizontal": True})
        assert n == 0
        assert sorted(os.listdir(d)) == ["labels", "pic.png"]

    def test_brightness_changes_pixels_not_labels(self, src, monkeypatch):
        _, lbl, _ = src
        force(monkeypatch)
        monkeypatch.setattr(aug_mod.random, "uniform", lambda a, b: 0.5)
        _, d = run(src, {"multiplier": 1, "bright_var": 0.5})
        img, _, _ = read_aug(d)
        assert img.getpixel((12, 6))[0] < 255  # red block got darker
        assert (d / "labels" / "pic_aug_1.txt").read_text() == open(lbl).read()

    def test_contrast_runs(self, src, monkeypatch):
        force(monkeypatch)
        monkeypatch.setattr(aug_mod.random, "uniform", lambda a, b: 1.5)
        n, _ = run(src, {"multiplier": 1, "contrast_var": 0.5})
        assert n == 1

    def test_rerun_does_not_overwrite_original_copy(self, src, monkeypatch):
        force(monkeypatch)
        run(src, {"multiplier": 1, "flip_horizontal": True})
        _, d = run(src, {"multiplier": 1, "flip_horizontal": True})
        assert (d / "pic.png").exists()
