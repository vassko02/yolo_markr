"""File system operations and YOLO label (de)serialization.

Label files are never rewritten blindly: lines this tool cannot interpret are carried over
unchanged (and in place) on every save, and every write is atomic (see data.fs_utils).
"""

import math
import os

from config.config import DRAW_MODE_POLY, DRAW_MODE_RECT, IMAGE_EXTS
from data.annotation_ops import clamp, clamp_points
from data.fs_utils import atomic_write_text

LABELS_DIR_NAME = "labels"
CLASSES_FILE_NAME = "classes.txt"
LABEL_EXT = ".txt"
RECT_COORD_COUNT = 4


def _read_text(path, errors):
    """Reads a text file, dropping a UTF-8 BOM."""
    with open(path, "r", encoding="utf-8-sig", errors=errors) as handle:
        return handle.read()


def _parse_class_id(token):
    try:
        value = float(token)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0 or not value.is_integer():
        return None
    return int(value)


def parse_label_line(line):
    """Parses one YOLO line into (class_id, [normalized coords]); None if it is not understood.

    Four coordinates are a bounding box (xc yc w h); any other even count is a polygon.
    """
    tokens = line.split()
    class_id = _parse_class_id(tokens[0])
    if class_id is None:
        return None
    try:
        coords = [float(token) for token in tokens[1:]]
    except ValueError:
        return None
    if not all(math.isfinite(c) for c in coords):
        return None
    if len(coords) != RECT_COORD_COUNT and len(coords) % 2 != 0:
        return None
    return class_id, coords


def parse_label_text_with_positions(text):
    """Like parse_label_text, but each unparsable line carries (records before it, raw line)."""
    records, skipped = [], []
    for raw_line in text.split("\n"):
        line = raw_line.rstrip("\r")
        if not line.strip():
            continue
        record = parse_label_line(line)
        if record is None:
            skipped.append((len(records), line))
        else:
            records.append(record)
    return records, skipped


def parse_label_text(text):
    """Splits label text into parsed records [(class_id, coords)] and unparsable raw lines."""
    records, skipped = parse_label_text_with_positions(text)
    return records, [line for _, line in skipped]


def _normalize_skipped(skipped, record_count):
    """Marks lines that were behind every record with position None (they stay at the end)."""
    return [(None if position >= record_count else position, raw_line) for position, raw_line in skipped]


def _merge_skipped_lines(lines, skipped):
    """Puts unparsable lines back after the same number of records they followed.

    `skipped` is [(records before the line or None for "behind every record", raw line)], ordered
    by position. Lines that were behind every record stay at the end, so annotations added later
    do not end up behind them. If annotations were deleted since, the position is clamped to the
    end of the list: the line moves but is never dropped.

    Returns (merged lines, skipped in the same format, valid for the merged result).
    """
    merged, placed = list(lines), []
    record_count = len(lines)
    for already_inserted, (position, raw_line) in enumerate(skipped):
        at_end = position is None or position >= record_count
        index = len(merged) if at_end else min(position + already_inserted, len(merged))
        merged.insert(index, raw_line)
        before = index - already_inserted  # records before the line (positions ascend, so no shifting)
        placed.append((None if before >= record_count else before, raw_line))
    return merged, placed


def record_to_annotation(class_id, coords, img_w, img_h):
    """Converts a normalized label record into a pixel-space annotation."""
    if len(coords) == RECT_COORD_COUNT:
        xc, yc, w, h = coords
        points = [(xc - w / 2) * img_w, (yc - h / 2) * img_h, (xc + w / 2) * img_w, (yc + h / 2) * img_h]
        return {"type": DRAW_MODE_RECT, "class_idx": class_id, "points": points}
    points = []
    for i in range(0, len(coords), 2):
        points.extend([coords[i] * img_w, coords[i + 1] * img_h])
    return {"type": DRAW_MODE_POLY, "class_idx": class_id, "points": points}


def _unit(value):
    """Limits a normalized coordinate to 0..1 (also avoids printing -0.000000)."""
    return clamp(value, 0.0, 1.0)


def format_label_line(class_id, values):
    """Formats a class id and normalized values as a YOLO line (6 decimals, limited to 0..1)."""
    return " ".join([str(class_id)] + [f"{_unit(v):.6f}" for v in values])


def annotation_to_line(annotation, img_w, img_h):
    """Serializes an annotation as a YOLO line (6 decimals, normalized, clamped to the image)."""
    class_id = annotation["class_idx"]
    pts = clamp_points(annotation["points"], img_w, img_h)  # clamp the shape first, then normalize
    if annotation["type"] == DRAW_MODE_RECT:
        x1, y1, x2, y2 = pts
        w, h = x2 - x1, y2 - y1
        values = [(x1 + w / 2) / img_w, (y1 + h / 2) / img_h, w / img_w, h / img_h]
    else:
        values = [pts[i] / img_w if i % 2 == 0 else pts[i] / img_h for i in range(len(pts))]
    return format_label_line(class_id, values)


class StorageManager:
    """Manages the working folder: image list, label files, class names."""

    def __init__(self):
        self.image_dir = ""
        self.labels_dir = ""
        self.image_files = []
        self._labeled = set()  # base names whose label file exists and is non-empty

    # --- folder setup -------------------------------------------------------------------

    def setup_directories(self, selected_dir):
        """Sets up image and labels directories based on the chosen path."""
        labels_dir = os.path.join(selected_dir, LABELS_DIR_NAME)
        os.makedirs(labels_dir, exist_ok=True)
        with os.scandir(selected_dir) as entries:
            files = sorted(e.name for e in entries if e.name.lower().endswith(IMAGE_EXTS) and e.is_file())
        labeled = self._scan_labeled(labels_dir)
        # Assigned only after every scan succeeded, so a failure leaves the previous folder intact.
        self.image_dir, self.labels_dir = selected_dir, labels_dir
        self.image_files, self._labeled = files, labeled
        return self.image_files

    def image_path(self, img_name):
        return os.path.join(self.image_dir, img_name)

    def label_path(self, img_name):
        """Single place that maps an image file name to its label file."""
        return os.path.join(self.labels_dir, os.path.splitext(img_name)[0] + LABEL_EXT)

    # --- labeled state ------------------------------------------------------------------

    @staticmethod
    def _scan_labeled(labels_dir):
        """Base names of all non-empty label files (one directory scan, no per-image stat)."""
        with os.scandir(labels_dir) as entries:
            return {entry.name[:-len(LABEL_EXT)] for entry in entries
                    if entry.name.endswith(LABEL_EXT) and entry.is_file() and entry.stat().st_size > 0}

    def is_image_labeled(self, img_name):
        """Checks the disk: a non-empty annotation file exists for the image."""
        path = self.label_path(img_name)
        return os.path.exists(path) and os.path.getsize(path) > 0

    def is_labeled(self, img_name):
        """Cached variant of is_image_labeled, kept current by the save methods."""
        return os.path.splitext(img_name)[0] in self._labeled

    def update_labeled(self, img_name):
        """Re-checks one image and updates the cache; returns the new labeled state."""
        base = os.path.splitext(img_name)[0]
        labeled = self.is_image_labeled(img_name)
        if labeled:
            self._labeled.add(base)
        else:
            self._labeled.discard(base)
        return labeled

    # --- label files --------------------------------------------------------------------

    def get_txt_content(self, img_name):
        """Returns the raw content of the YOLO text file."""
        path = self.label_path(img_name)
        if os.path.exists(path):
            return _read_text(path, "replace")
        return ""

    def _read_label_text(self, img_name):
        """Raw text of the label file for parsing; undecodable bytes survive via surrogateescape."""
        path = self.label_path(img_name)
        if not os.path.exists(path):
            return ""
        return _read_text(path, "surrogateescape")

    def load_label_state(self, img_name, img_w, img_h):
        """Parses the label file; returns (annotations, unparsable lines with their positions).

        The unparsable lines are [(records before the line, or None if behind every record, raw line)]:
        pass them back to save_labels to restore a state exactly.
        """
        records, skipped = parse_label_text_with_positions(self._read_label_text(img_name))
        annotations = [record_to_annotation(cid, coords, img_w, img_h) for cid, coords in records]
        return annotations, _normalize_skipped(skipped, len(records))

    def load_labels_report(self, img_name, img_w, img_h):
        """Parses the label file; returns (annotations, number_of_unparsable_lines)."""
        annotations, skipped = self.load_label_state(img_name, img_w, img_h)
        return annotations, len(skipped)

    def load_labels(self, img_name, img_w, img_h):
        """Parses a YOLO text file and returns denormalized annotations (bad lines are skipped)."""
        return self.load_labels_report(img_name, img_w, img_h)[0]

    def save_labels(self, img_name, annotations, img_w, img_h, skipped=None):
        """Writes the annotations into the label file, keeping lines that could not be parsed.

        Unparsable lines keep their place between the annotations instead of being dropped or
        moved to the end, so a save never destroys data this tool does not understand. They are
        taken from the file on disk, or from `skipped` (the format of load_label_state) when the
        caller tracks them itself, e.g. to restore an earlier state.

        The file is not rewritten (BOM, CRLF and mtime survive) if the text to write equals its
        content. That only holds for a file that is already in the canonical 6-decimal format: a
        file written with other precision never equals the serialized text, so it is normalized
        to 6 decimals by the first real save.

        Returns the unparsable lines in the file as written, in the format of load_label_state.
        """
        existing = self._read_label_text(img_name)
        if skipped is None:
            records, on_disk = parse_label_text_with_positions(existing)
            skipped = _normalize_skipped(on_disk, len(records))
        lines, placed = _merge_skipped_lines([annotation_to_line(a, img_w, img_h) for a in annotations], skipped)
        path = self.label_path(img_name)
        if not lines:
            if os.path.exists(path):
                os.remove(path)
        else:
            text = "\n".join(lines) + "\n"
            if not os.path.exists(path) or existing != text:
                atomic_write_text(path, text)
        self.update_labeled(img_name)
        return placed

    def save_raw_text(self, img_name, text):
        """Stores the text typed in the editor verbatim; blank text removes the file."""
        path = self.label_path(img_name)
        if not text.strip():
            if os.path.exists(path):
                os.remove(path)
        else:
            atomic_write_text(path, text)
        self.update_labeled(img_name)

    def count_files_using_class_from(self, class_idx):
        """Number of label files in the folder that use class_idx or a higher class id."""
        count = 0
        with os.scandir(self.labels_dir) as entries:
            names = [e.name for e in entries if e.name.endswith(LABEL_EXT) and e.is_file()]
        for name in names:
            text = _read_text(os.path.join(self.labels_dir, name), "replace")
            for line in text.split("\n"):
                tokens = line.split()
                class_id = _parse_class_id(tokens[0]) if tokens else None
                if class_id is not None and class_id >= class_idx:
                    count += 1
                    break
        return count

    # --- classes ------------------------------------------------------------------------

    def save_classes(self, classes):
        """Saves the class list into classes.txt of the working folder."""
        if not self.image_dir:
            return
        text = "".join(f"{name}\n" for name in classes)
        atomic_write_text(os.path.join(self.image_dir, CLASSES_FILE_NAME), text)

    def load_classes(self):
        """Loads classes.txt from the working folder, or None if there is none."""
        if not self.image_dir:
            return None
        path = os.path.join(self.image_dir, CLASSES_FILE_NAME)
        if not os.path.exists(path):
            return None
        return [line.strip() for line in _read_text(path, "replace").split("\n") if line.strip()]
