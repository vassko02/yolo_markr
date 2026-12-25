"""Image + label augmentation (color changes, flips, orthogonal rotations).

Outputs go to `<output_dir>/augmented_images/` and `<output_dir>/augmented_images/labels/`; the
original image and label are copied there as well. Labels are normalized YOLO values.
"""

import os
import random

from PIL import Image, ImageEnhance

from config.config import IMAGE_FORMATS, JPEG_QUALITY
from data.fs_utils import atomic_copy, atomic_write_text, atomic_write_with
from data.storage_manager import RECT_COORD_COUNT, format_label_line, parse_label_text

MAX_ATTEMPTS_PER_VARIANT = 10
ROTATION_ANGLES = (90, 180, 270)
_JPEG_EXTS = (".jpg", ".jpeg")


def _coin():
    return random.choice([True, False])


def _is_rect(coords):
    return len(coords) == RECT_COORD_COUNT


def _flip_horizontal_coords(coords):
    for i in range(0, 1 if _is_rect(coords) else len(coords), 2):
        coords[i] = 1.0 - coords[i]


def _flip_vertical_coords(coords):
    for i in range(1, 2 if _is_rect(coords) else len(coords), 2):
        coords[i] = 1.0 - coords[i]


def _rotate_coords(coords, angle):
    """Rotates normalized label coordinates the way PIL's ROTATE_90/180/270 (counter-clockwise) turn the image."""
    if _is_rect(coords):
        x, y, w, h = coords
        if angle == 90:
            coords[:] = [y, 1.0 - x, h, w]
        elif angle == 180:
            coords[:] = [1.0 - x, 1.0 - y, w, h]
        else:
            coords[:] = [1.0 - y, x, h, w]
        return
    for i in range(0, len(coords), 2):
        x, y = coords[i], coords[i + 1]
        if angle == 90:
            coords[i], coords[i + 1] = y, 1.0 - x
        elif angle == 180:
            coords[i], coords[i + 1] = 1.0 - x, 1.0 - y
        else:
            coords[i], coords[i + 1] = 1.0 - y, x


_PIL_ROTATIONS = {90: Image.ROTATE_90, 180: Image.ROTATE_180, 270: Image.ROTATE_270}


def _apply_color(img, options):
    """Random brightness / contrast change; returns (image, changed)."""
    changed = False
    for key, enhancer in (("bright_var", ImageEnhance.Brightness), ("contrast_var", ImageEnhance.Contrast)):
        variance = options.get(key, 0.0)
        if variance > 0.0 and _coin():
            img = enhancer(img).enhance(random.uniform(1.0 - variance, 1.0 + variance))
            changed = True
    return img, changed


def _apply_geometry(img, annotations, options, augment_labels):
    """Random flips and orthogonal rotation; labels follow only when augment_labels is set."""
    changed = False
    if options.get("flip_horizontal", False) and _coin():
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if augment_labels:
            for _, coords in annotations:
                _flip_horizontal_coords(coords)
        changed = True
    if options.get("flip_vertical", False) and _coin():
        img = img.transpose(Image.FLIP_TOP_BOTTOM)
        if augment_labels:
            for _, coords in annotations:
                _flip_vertical_coords(coords)
        changed = True
    if options.get("rotate_orthogonal", False) and _coin():
        angle = random.choice(list(ROTATION_ANGLES))
        img = img.transpose(_PIL_ROTATIONS[angle])
        if augment_labels:
            for _, coords in annotations:
                _rotate_coords(coords, angle)
        changed = True
    return img, changed


def _make_variant(source, orig_annotations, options, augment_labels):
    """Produces one augmented (image, annotations) pair, or None if nothing was applied."""
    for _ in range(MAX_ATTEMPTS_PER_VARIANT):
        annotations = [(cid, list(coords)) for cid, coords in orig_annotations]
        img, color_changed = _apply_color(source, options)
        img, geometry_changed = _apply_geometry(img, annotations, options, augment_labels)
        if color_changed or geometry_changed:
            return img, annotations
    return None


def _validate_multiplier(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("The augmentation multiplier must be a positive integer.")
    return value


def _save_image(img, path):
    """Saves atomically; the format is named explicitly because the temp file has no image extension."""
    ext = os.path.splitext(path)[1].lower()
    image_format = Image.registered_extensions().get(ext)
    if image_format is None:
        raise ValueError(f"Unsupported image extension '{ext}'.")
    options = {"quality": JPEG_QUALITY} if ext in _JPEG_EXTS else {}
    atomic_write_with(path, lambda temp_path: img.save(temp_path, format=image_format, **options))


def _read_annotations(label_path):
    """Parsed (class_id, coords) records of a label file; lines that cannot be parsed are skipped."""
    with open(label_path, "r", encoding="utf-8-sig", errors="surrogateescape") as handle:
        return parse_label_text(handle.read())[0]


def _copy_originals(image_path, label_path, out_img_dir, out_lbl_dir):
    """Puts the untouched image and label into the output folders (existing copies are kept)."""
    dest_img = os.path.join(out_img_dir, os.path.basename(image_path))
    if not os.path.exists(dest_img):
        atomic_copy(image_path, dest_img)
    base_name = os.path.splitext(os.path.basename(image_path))[0]
    dest_lbl = os.path.join(out_lbl_dir, f"{base_name}.txt")
    if label_path and os.path.exists(label_path) and not os.path.exists(dest_lbl):
        atomic_copy(label_path, dest_lbl)


def _any_augmentation_enabled(options):
    return bool(options.get("bright_var", 0.0) > 0.0 or options.get("contrast_var", 0.0) > 0.0
                or options.get("flip_horizontal", False) or options.get("flip_vertical", False)
                or options.get("rotate_orthogonal", False))


def _write_variant(img, annotations, source_label, paths, augment_labels):
    """Saves one augmented image and its label file; paths = (image_path, label_path)."""
    image_path, label_path = paths
    _save_image(img, image_path)
    if augment_labels and annotations:
        lines = [format_label_line(cid, coords) for cid, coords in annotations]
        atomic_write_text(label_path, "\n".join(lines) + "\n")
    elif not augment_labels and source_label:
        atomic_copy(source_label, label_path)


class DataAugmenter:
    """Creates randomized image variants together with matching label files."""

    @staticmethod
    def augment_dataset(image_path, label_path, output_dir, options):
        """Writes `multiplier` augmented variants of one image (plus a copy of the original).

        Parameters:
            image_path (str): source image.
            label_path (str or None): source label file (may be missing).
            output_dir (str): folder that receives `augmented_images/`.
            options (dict): multiplier, bright_var, contrast_var, flip_horizontal, flip_vertical,
                            rotate_orthogonal, labels_too.

        Returns:
            int: number of augmented variants written.

        Raises:
            ValueError: the multiplier is not a positive integer.
        """
        if not os.path.exists(image_path):
            return 0
        multiplier = _validate_multiplier(options.get("multiplier", 1))

        out_img_dir = os.path.join(output_dir, "augmented_images")
        out_lbl_dir = os.path.join(out_img_dir, "labels")
        os.makedirs(out_lbl_dir, exist_ok=True)
        _copy_originals(image_path, label_path, out_img_dir, out_lbl_dir)
        if not _any_augmentation_enabled(options):
            return 0

        has_label = bool(label_path) and os.path.exists(label_path)
        augment_labels = options.get("labels_too", True)
        orig_annotations = _read_annotations(label_path) if augment_labels and has_label else []
        with Image.open(image_path, formats=IMAGE_FORMATS) as opened:
            source = opened.copy()

        base_name, ext = os.path.splitext(os.path.basename(image_path))
        generated = 0
        for idx in range(multiplier):
            variant = _make_variant(source, orig_annotations, options, augment_labels)
            if variant is None:
                continue
            suffix = f"_aug_{idx + 1}"
            paths = (os.path.join(out_img_dir, f"{base_name}{suffix}{ext}"),
                     os.path.join(out_lbl_dir, f"{base_name}{suffix}.txt"))
            _write_variant(*variant, label_path if has_label else None, paths, augment_labels)
            generated += 1
        return generated
