"""Input validation and robustness of data/augmenter.py."""

import pytest
from PIL import Image

import data.augmenter as aug_mod
from data.augmenter import DataAugmenter


@pytest.fixture
def forced(monkeypatch):
    monkeypatch.setattr(aug_mod.random, "choice", lambda seq: True if list(seq) == [True, False] else 90)


def make_pair(tmp_path, label_bytes, ext="png", size=(40, 20)):
    img = tmp_path / f"pic.{ext}"
    Image.new("RGB", size, (50, 60, 70)).save(img)
    lbl = tmp_path / "pic.txt"
    lbl.write_bytes(label_bytes)
    return str(img), str(lbl)


@pytest.mark.parametrize("bad", [0, -1, 1.5, "3", None, True])
def test_invalid_multiplier_is_rejected_before_anything_is_written(tmp_path, bad):
    img, lbl = make_pair(tmp_path, b"0 0.5 0.5 0.2 0.2\n")
    with pytest.raises(ValueError):
        DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": bad, "flip_horizontal": True})
    assert not (tmp_path / "out").exists()


def test_bad_label_lines_are_skipped_not_fatal(tmp_path, forced):
    img, lbl = make_pair(tmp_path, b"junk line\n0 0.5 0.5 0.2 0.2\n1 0.1 abc 0.2 0.2\n")
    n = DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 1, "flip_horizontal": True})
    assert n == 1
    out = (tmp_path / "out" / "augmented_images" / "labels" / "pic_aug_1.txt").read_text().splitlines()
    assert out == ["0 0.500000 0.500000 0.200000 0.200000"]


def test_label_with_bom_is_augmented(tmp_path, forced):
    img, lbl = make_pair(tmp_path, b"\xef\xbb\xbf0 0.25 0.5 0.2 0.2\n")
    DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 1, "flip_horizontal": True})
    out = (tmp_path / "out" / "augmented_images" / "labels" / "pic_aug_1.txt").read_text().split()
    assert float(out[1]) == pytest.approx(0.75)


def test_jpeg_is_saved_with_high_quality(tmp_path, forced):
    img, lbl = make_pair(tmp_path, b"0 0.5 0.5 0.2 0.2\n", ext="jpg", size=(64, 64))
    DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 1, "flip_horizontal": True})
    saved = Image.open(tmp_path / "out" / "augmented_images" / "pic_aug_1.jpg")
    # Quality 95 quantizes with steps up to 12; the Pillow default (75) goes above 100.
    assert max(saved.quantization[0]) <= 16


def test_source_image_file_is_not_left_open(tmp_path, forced):
    img, lbl = make_pair(tmp_path, b"0 0.5 0.5 0.2 0.2\n")
    DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 2, "flip_horizontal": True})
    (tmp_path / "pic.png").unlink()  # fails on Windows while a handle is still open


def test_rotation_size_swap_on_non_square_image(tmp_path, monkeypatch):
    """Normalized w/h just swap on a 90/270 rotation (regression for the aspect-ratio scaling bug)."""
    monkeypatch.setattr(aug_mod.random, "choice", lambda seq: True if list(seq) == [True, False] else 90)
    img, lbl = make_pair(tmp_path, b"0 0.5 0.5 0.25 0.5\n", size=(80, 20))
    DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 1, "rotate_orthogonal": True})
    out = (tmp_path / "out" / "augmented_images" / "labels" / "pic_aug_1.txt").read_text().split()
    assert [float(v) for v in out[1:]] == pytest.approx([0.5, 0.5, 0.5, 0.25])


# --- atomic output --------------------------------------------------------------------------------

def _names_in(folder):
    return sorted(p.name for p in folder.iterdir())


def test_failed_variant_save_keeps_the_previous_file_and_leaves_no_temp_file(tmp_path, forced, monkeypatch):
    img, lbl = make_pair(tmp_path, b"0 0.5 0.5 0.2 0.2\n")
    out = tmp_path / "out" / "augmented_images"
    out.mkdir(parents=True)
    (out / "pic_aug_1.png").write_bytes(b"previous run")

    def half_written_save(self, fp, format=None, **params):
        with open(fp, "wb") as handle:
            handle.write(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(Image.Image, "save", half_written_save)
    with pytest.raises(OSError, match="disk full"):
        DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 1, "flip_horizontal": True})
    assert (out / "pic_aug_1.png").read_bytes() == b"previous run"
    assert not [name for name in _names_in(out) if name.endswith(".tmp")]


def test_failed_copy_of_the_original_leaves_no_half_file(tmp_path, monkeypatch):
    import data.fs_utils as fs_utils
    img, lbl = make_pair(tmp_path, b"0 0.5 0.5 0.2 0.2\n")

    def half_copy(src, dst):
        with open(dst, "wb") as handle:
            handle.write(b"half")
        raise OSError("interrupted")

    monkeypatch.setattr(fs_utils.shutil, "copy2", half_copy)
    with pytest.raises(OSError, match="interrupted"):
        DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 1, "flip_horizontal": True})
    out = tmp_path / "out" / "augmented_images"
    assert not (out / "pic.png").exists()
    assert not [name for name in _names_in(out) if name.endswith(".tmp")]


@pytest.mark.parametrize("ext, fmt", [("png", "PNG"), ("jpg", "JPEG"), ("jpeg", "JPEG"), ("bmp", "BMP")])
def test_variants_are_written_in_the_format_of_their_extension(tmp_path, forced, ext, fmt):
    img, lbl = make_pair(tmp_path, b"0 0.5 0.5 0.2 0.2\n", ext=ext)
    DataAugmenter.augment_dataset(img, lbl, str(tmp_path / "out"), {"multiplier": 1, "flip_horizontal": True})
    with Image.open(tmp_path / "out" / "augmented_images" / f"pic_aug_1.{ext}") as saved:
        assert saved.format == fmt


# --- image format allow-list ----------------------------------------------------------------------

@pytest.mark.parametrize("fmt", ["GIF", "TIFF", "PPM", "ICO"])
def test_renamed_file_of_a_disallowed_format_is_not_opened(tmp_path, fmt):
    fake = tmp_path / "fake.png"
    Image.new("RGB", (16, 16)).save(fake, format=fmt)
    with pytest.raises(Image.UnidentifiedImageError):
        DataAugmenter.augment_dataset(str(fake), None, str(tmp_path / "out"), {"multiplier": 1, "bright_var": 0.3})


def test_allowed_format_with_a_wrong_extension_still_opens(tmp_path):
    from ui.canvas_manager import load_display_image
    odd = tmp_path / "jpeg_content.png"
    Image.new("RGB", (16, 8)).save(odd, format="JPEG")
    assert load_display_image(str(odd)).size == (16, 8)


@pytest.mark.parametrize("fmt", ["GIF", "TIFF", "PPM"])
def test_display_loader_rejects_disallowed_formats(tmp_path, fmt):
    from ui.canvas_manager import load_display_image
    fake = tmp_path / "fake.jpg"
    Image.new("RGB", (16, 16)).save(fake, format=fmt)
    with pytest.raises(Image.UnidentifiedImageError):
        load_display_image(str(fake))
