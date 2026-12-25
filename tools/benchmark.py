"""Non-interactive performance benchmark for the annotator.

Everything runs on synthetic data inside a temporary directory and a hidden Tk root.

Usage (from the project root):
    .venv/Scripts/python tools/benchmark.py [--repeat N]
"""

import argparse
import os
import random
import shutil
import statistics
import sys
import tempfile
import time
import tkinter as tk
from types import SimpleNamespace

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from data.augmenter import DataAugmenter  # noqa: E402
from data.dataset_generator import DatasetGenerator  # noqa: E402
from ui.app import YoloAnnotatorApp  # noqa: E402

CANVAS_SIZE = (1000, 700)
BIG_IMAGE_SIZE = (4000, 3000)
LIST_SIZE = 10_000
AUG_IMAGES = 50
AUG_MULTIPLIER = 3
DATASET_IMAGES = 2000

results = []


def timed(label, func, repeat):
    """Runs func `repeat` times and records the median / best duration in ms."""
    samples = []
    for _ in range(repeat):
        start = time.perf_counter()
        func()
        samples.append((time.perf_counter() - start) * 1000.0)
    results.append((label, statistics.median(samples), min(samples)))


def make_noise_image(path, size, fmt="JPEG"):
    """Creates a textured (non-trivially compressible) image so resampling cost is realistic."""
    rng = random.Random(1)
    small = Image.frombytes("RGB", (64, 48), bytes(rng.randrange(256) for _ in range(64 * 48 * 3)))
    small.resize(size, Image.Resampling.BICUBIC).save(path, fmt)


def make_tiny_png(tmp):
    """Path of a small PNG that is copied to create many files quickly."""
    path = os.path.join(tmp, "tiny.png")
    if not os.path.exists(path):
        Image.new("RGB", (8, 8), (30, 60, 90)).save(path)
    return path


def make_app(root):
    app = YoloAnnotatorApp(root)
    # A withdrawn window is never laid out, so pin the canvas size to a realistic value.
    app.canvas.winfo_width = lambda: CANVAS_SIZE[0]
    app.canvas.winfo_height = lambda: CANVAS_SIZE[1]
    return app


def open_folder(app, folder):
    """Loads a folder into the app and selects the first image."""
    app.storage.setup_directories(folder)
    app.file_panel.refresh()
    app.load_image(app.file_panel.filtered_files[0])


def bench_render(root, tmp, repeat):
    folder = os.path.join(tmp, "big")
    os.makedirs(folder)
    make_noise_image(os.path.join(folder, "big.jpg"), BIG_IMAGE_SIZE)
    app = make_app(root)
    timed("load_image 4000x3000", lambda: open_folder(app, folder), repeat)
    for zoom in (1.0, 4.0, 15.0):
        app.canvas_mgr.set_zoom(zoom)

        def render_cold():
            app.canvas_mgr.set_image(app.orig_image)  # empties the render cache
            app.render_canvas_image()

        timed(f"render zoom {zoom:g}x (cold)", render_cold, repeat)
        timed(f"render zoom {zoom:g}x (cached)", app.render_canvas_image, repeat)

    app.canvas_mgr.set_zoom(4.0)
    app.input.on_pan_start(SimpleNamespace(x=100, y=100))
    step = {"x": 100}

    def pan_step():
        step["x"] += 7
        app.input.on_pan_drag(SimpleNamespace(x=step["x"], y=100))

    def pan_step_and_release():
        pan_step()
        app.input.on_pan_end(SimpleNamespace(x=0, y=0))

    timed("pan step, drag motion (zoom 4x)", pan_step, repeat * 4)
    timed("pan step + release re-render (zoom 4x)", pan_step_and_release, repeat)
    app.root.update_idletasks()


def bench_file_list(root, tmp, repeat):
    folder = os.path.join(tmp, "many")
    os.makedirs(os.path.join(folder, "labels"))
    tiny = make_tiny_png(tmp)
    for i in range(LIST_SIZE):
        name = f"img_{i:05d}"
        shutil.copyfile(tiny, os.path.join(folder, name + ".png"))
        if i % 3 == 0:
            with open(os.path.join(folder, "labels", name + ".txt"), "w", encoding="utf-8") as f:
                f.write("0 0.5 0.5 0.2 0.2\n")
    app = make_app(root)
    open_folder(app, folder)
    timed(f"refresh file list ({LIST_SIZE} images)", lambda: app.file_panel.refresh(app.current_img_name), repeat)

    counter = {"n": 0}

    def save_and_refresh():
        counter["n"] += 1  # a different box each time, so every save really writes the file
        app.annotations = [{"type": "rectangle", "class_idx": 0, "points": [1.0, 1.0, 5.0 + counter["n"] % 3, 5.0]}]
        app.commit_change()

    timed(f"save + list refresh ({LIST_SIZE} images)", save_and_refresh, repeat)


def bench_augment(tmp, repeat):
    src = os.path.join(tmp, "aug_src")
    os.makedirs(os.path.join(src, "labels"))
    for i in range(AUG_IMAGES):
        make_noise_image(os.path.join(src, f"a{i:03d}.jpg"), (1280, 960))
        with open(os.path.join(src, "labels", f"a{i:03d}.txt"), "w", encoding="utf-8") as f:
            f.write("0 0.500000 0.500000 0.200000 0.300000\n1 0.2 0.2 0.4 0.2 0.3 0.5\n")
    options = {"labels_too": True, "flip_horizontal": True, "flip_vertical": True,
               "rotate_orthogonal": True, "bright_var": 0.2, "contrast_var": 0.2,
               "multiplier": AUG_MULTIPLIER}

    def run():
        random.seed(0)
        out = os.path.join(tmp, "aug_out")
        shutil.rmtree(out, ignore_errors=True)
        for name in sorted(os.listdir(src)):
            if name.endswith(".jpg"):
                DataAugmenter.augment_dataset(
                    os.path.join(src, name),
                    os.path.join(src, "labels", name[:-4] + ".txt"),
                    out, options)

    timed(f"augment {AUG_IMAGES} images x{AUG_MULTIPLIER}", run, max(1, repeat // 2))


def bench_dataset(tmp, repeat):
    src = os.path.join(tmp, "ds_src")
    os.makedirs(os.path.join(src, "labels"))
    tiny = make_tiny_png(tmp)
    names = []
    for i in range(DATASET_IMAGES):
        name = f"d{i:05d}.png"
        shutil.copyfile(tiny, os.path.join(src, name))
        with open(os.path.join(src, "labels", f"d{i:05d}.txt"), "w", encoding="utf-8") as f:
            f.write("0 0.5 0.5 0.2 0.2\n")
        names.append(name)

    def run():
        out = os.path.join(tmp, "ds_out")
        shutil.rmtree(out, ignore_errors=True)
        DatasetGenerator.generate_yolo_dataset(names, src, os.path.join(src, "labels"), out, ["a", "b"])

    timed(f"dataset generation ({DATASET_IMAGES} images)", run, max(1, repeat // 2))


def main_cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=5, help="repetitions per measurement")
    args = parser.parse_args()

    tmp = tempfile.mkdtemp(prefix="yolo_markr_bench_")
    root = tk.Tk()
    root.withdraw()
    try:
        bench_render(root, tmp, args.repeat)
        bench_file_list(root, tmp, args.repeat)
        bench_augment(tmp, args.repeat)
        bench_dataset(tmp, args.repeat)
    finally:
        root.destroy()
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"{'measurement':<42}{'median ms':>12}{'best ms':>12}")
    for label, median, best in results:
        print(f"{label:<42}{median:>12.1f}{best:>12.1f}")


if __name__ == "__main__":
    main_cli()
