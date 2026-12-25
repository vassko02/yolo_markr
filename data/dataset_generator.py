"""Partitioning of labeled images into YOLO train / val / test folders plus data.yaml."""

import logging
import os
import random
import shutil
import stat
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from data.fs_utils import atomic_write_text

log = logging.getLogger(__name__)

SPLIT_NAMES = ("train", "val", "test")
DATASET_DIR_NAME = "dataset"
YAML_NAME = "data.yaml"
_EXPORT_ITEMS = (*SPLIT_NAMES, YAML_NAME)  # the only entries of `dataset/` an export owns
_BACKUP_DIR_NAME = "previous"
RATIO_SUM_TOLERANCE = 0.01
COPY_WORKERS = 8


def compute_split_sizes(total, train_ratio, val_ratio, test_ratio):
    """Number of images per split.

    Sizes are truncated; the leftover goes to the test split, or - if test is 0% - to train
    (or val), so a split that was not requested never receives images. A requested train/val
    split gets at least one image whenever the data set is large enough to afford it.
    """
    train = min(int(total * train_ratio), total)
    val = min(int(total * val_ratio), total - train)
    sizes = {"train": train, "val": val, "test": 0}
    receiver = "test" if test_ratio > 0 else ("train" if train_ratio > 0 else "val")
    sizes[receiver] += total - train - val

    for name, ratio in (("train", train_ratio), ("val", val_ratio)):
        if ratio > 0 and sizes[name] == 0:
            donor = max(("test", "val", "train"), key=lambda key: sizes[key])
            if sizes[donor] >= 2 or (donor == "test" and sizes[donor] == 1):
                sizes[donor] -= 1
                sizes[name] += 1
    return sizes


def yaml_quote(text):
    """Single-quoted YAML scalar (an apostrophe is written twice)."""
    return "'" + text.replace("'", "''") + "'"


def _collect_pairs(image_files, image_dir, labels_dir):
    """(image path, label path) for every image that has a label file."""
    src_img_dir, src_lbl_dir = Path(image_dir), Path(labels_dir)
    pairs = []
    for name in image_files:
        label = src_lbl_dir / f"{os.path.splitext(name)[0]}.txt"
        if label.exists():
            pairs.append((src_img_dir / name, label))
    return pairs


def _validate_ratios(ratios):
    if min(ratios) < 0 or not (1 - RATIO_SUM_TOLERANCE <= sum(ratios) <= 1 + RATIO_SUM_TOLERANCE):
        raise ValueError("The sum of train, val, and test ratios must equal 1.0.")


def _ensure_sources_outside_export(image_dir, labels_dir, dataset_dir):
    """Refuses to export when a source folder is, or lies inside, a split folder that would be replaced.

    Replacing the split folders would delete the images or labels being exported. Paths are
    resolved first so symlinks, `..` and letter case cannot hide the overlap.
    """
    splits = [(dataset_dir / split).resolve() for split in SPLIT_NAMES]
    for label, folder in (("image", image_dir), ("label", labels_dir)):
        source = Path(folder).resolve()
        for split in splits:
            if source == split or source.is_relative_to(split):
                raise ValueError(
                    f"The {label} folder '{source}' is inside the export folder '{split}' that would be replaced. "
                    "Choose a different output folder or open the original image folder.")


class _RestoreFailedError(OSError):
    """Rolling back a failed swap failed too; the old export must be recovered from the staging folder."""


def _remove_path(path):
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


def _swap_in(staging, dataset_dir):
    """Replaces the old train/val/test/data.yaml with the finished ones from `staging`.

    The old items are parked in `staging` first, so a failure half way puts them back and the
    previous export stays complete. Other content of `dataset_dir` is never touched.
    """
    dataset_dir.mkdir(parents=True, exist_ok=True)
    backup = staging / _BACKUP_DIR_NAME
    backup.mkdir()
    parked, placed = [], []
    try:
        for name in _EXPORT_ITEMS:
            if (dataset_dir / name).exists():
                os.replace(dataset_dir / name, backup / name)
                parked.append(name)
        for name in _EXPORT_ITEMS:
            if (staging / name).exists():
                os.replace(staging / name, dataset_dir / name)
                placed.append(name)
    except BaseException:
        try:
            for name in placed:
                _remove_path(dataset_dir / name)
            for name in parked:
                os.replace(backup / name, dataset_dir / name)
        except OSError as restore_error:
            raise _RestoreFailedError(
                f"The export failed and the previous one could not be fully restored. "
                f"Its remaining parts are kept in '{backup}'.") from restore_error
        raise


def _retry_as_writable(function, path, _error):
    """rmtree error handler: files copied from read-only sources are read-only too (Windows refuses to delete them)."""
    os.chmod(path, stat.S_IWRITE)
    function(path)


def _remove_tree(path):
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry_as_writable)
    else:
        shutil.rmtree(path, onerror=lambda function, target, exc_info: _retry_as_writable(function, target, exc_info))


def _discard_staging(staging, on_leftover=None):
    """Best-effort removal of the temporary folder (and, after a swap, of the old export).

    If something stays behind, it is logged and `on_leftover(staging)` is called so the caller can tell the user.
    """
    try:
        _remove_tree(staging)
    except OSError:
        log.warning("Could not remove the temporary export folder %s", staging, exc_info=True)
        if on_leftover is not None:
            on_leftover(str(staging))


def _build_yaml(classes, has_test):
    test_line = "test: ./test/images\n\n" if has_test else "test:\n\n"
    names = ", ".join(yaml_quote(name) for name in classes)
    return f"train: ./train/images\nval: ./val/images\n{test_line}nc: {len(classes)}\nnames: [{names}]\n"


def _copy_file(job):
    src, dest = job
    shutil.copy2(src, dest)


def _write_export(target, valid_pairs, sizes, classes):
    """Copies the shuffled pairs into the split folders of `target` and writes data.yaml."""
    jobs, start = {}, 0  # destination -> source; two images may share one label file
    for split in SPLIT_NAMES:
        pairs = valid_pairs[start:start + sizes[split]]
        start += sizes[split]
        if pairs or split != "test":  # data.yaml always lists train and val, so both must exist
            (target / split / "images").mkdir(parents=True, exist_ok=True)
            (target / split / "labels").mkdir(parents=True, exist_ok=True)
        for img, lbl in pairs:
            jobs[target / split / "images" / img.name] = img
            jobs[target / split / "labels" / lbl.name] = lbl

    with ThreadPoolExecutor(max_workers=COPY_WORKERS) as pool:
        list(pool.map(_copy_file, ((src, dest) for dest, src in jobs.items())))

    atomic_write_text(str(target / YAML_NAME), _build_yaml(classes, sizes["test"] > 0))


class DatasetGenerator:
    """Splits source image/label pairs into YOLO subfolders and exports metadata."""

    @staticmethod
    def dataset_exists(output_root):
        """True if `<output_root>/dataset` already exists and is not empty."""
        out_path = Path(output_root) / DATASET_DIR_NAME
        return out_path.is_dir() and any(out_path.iterdir())

    @staticmethod
    def generate_yolo_dataset(image_files, image_dir, labels_dir, output_root, classes,
                              train_ratio=0.7, val_ratio=0.15, test_ratio=0.15, seed=None, overwrite=False, on_leftover=None):
        """Splits the labeled images into train / val / test and writes data.yaml.

        Everything is placed inside `<output_root>/dataset`. Source files are only read. The export
        is built in a temporary sibling folder and swapped in when complete.

        Args:
            image_files (list): image file names available in image_dir.
            image_dir (str): folder with the source images.
            labels_dir (str): folder with the source label files.
            output_root (str): folder that receives the `dataset` folder.
            classes (list): class names for data.yaml.
            train_ratio, val_ratio, test_ratio (float): split proportions (sum must be 1.0).
            seed (int or None): makes the shuffle reproducible (used by tests).
            overwrite (bool): allow replacing an existing, non-empty `dataset` folder. The old
                train/val/test folders and data.yaml are replaced as a whole so old and new
                files never mix; anything else inside `dataset` is kept.
            on_leftover (callable or None): called with the path of the temporary folder if it
                could not be removed completely (the export itself is not affected).

        Returns:
            int: number of exported image/label pairs (0 if there was nothing to export).

        Raises:
            ValueError: invalid ratios, or a source folder lies inside a split folder that the
                export would replace (checked before anything is deleted).
            FileExistsError: the dataset folder is not empty and overwrite is False.
        """
        ratios = (train_ratio, val_ratio, test_ratio)
        _validate_ratios(ratios)
        dataset_dir = Path(output_root) / DATASET_DIR_NAME
        _ensure_sources_outside_export(image_dir, labels_dir, dataset_dir)

        valid_pairs = _collect_pairs(image_files, image_dir, labels_dir)
        if not valid_pairs:
            return 0
        if DatasetGenerator.dataset_exists(output_root) and not overwrite:
            raise FileExistsError(f"{dataset_dir} already exists and is not empty.")

        random.Random(seed if seed is not None else random.getrandbits(64)).shuffle(valid_pairs)
        sizes = compute_split_sizes(len(valid_pairs), *ratios)

        # Built next to the final folder (same volume, so the swap is a rename) and moved into
        # place only when complete; any failure leaves the previous export untouched.
        Path(output_root).mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{DATASET_DIR_NAME}.tmp-", dir=output_root))
        try:
            _write_export(staging, valid_pairs, sizes, classes)
            _swap_in(staging, dataset_dir)
        except _RestoreFailedError:
            raise  # the staging folder now holds the only copy of the old export: keep it
        except BaseException:
            _discard_staging(staging, on_leftover)
            raise
        _discard_staging(staging, on_leftover)  # after the swap it only holds the replaced old export
        return len(valid_pairs)
