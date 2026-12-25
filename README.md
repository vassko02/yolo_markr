# yolo_markr

A lightweight desktop tool for annotating images in the [YOLO](https://docs.ultralytics.com/datasets/detect/) text
format. It is written in Python with Tkinter and Pillow. You draw bounding boxes and polygons on an image, and the
tool keeps the matching `.txt` label file in sync. You can also edit that file by hand in a built-in text editor.
The tool also creates augmented copies of your images and exports a train/val/test dataset with a `data.yaml`.

## Features

**Annotating**

- **Rectangle mode** and **polygon mode**. Drag to draw a box. In polygon mode, click to add vertices and
  double-click to close the shape (at least three distinct vertices are needed).
- **Batch Delete mode**: drag a rectangle, and every annotation whose center lies inside it is deleted.
- **Select and edit**: click a shape to select it, then drag it to move it. Selected rectangles have corner handles for
  resizing. Coordinates are clamped to the image.
- **Copy / paste**: a pasted shape is a slightly shifted copy (rectangles by 10% of their size, polygons by 5 image
  pixels), kept inside the image.
- **Undo / redo** with a history of up to 50 steps (`UNDO_LIMIT` in `config/config.py`). The history is kept per
  loaded image and is cleared when you open another image or folder.
- **Zoom and pan** (zoom range 0.2x to 15x).
- **Dark and light theme**, switched with a button.

**Classes**

- Add, edit and remove classes in the right-hand panel. The list is stored in `classes.txt` in the image folder. If
  the folder has no `classes.txt`, the defaults `person, car, chair, dog, bottle` are used.
- Removing a class asks for confirmation when existing label files use that class ID or a higher one. **Class IDs are
  not rewritten**: removing a class shifts the IDs of the following classes in `classes.txt`, but the existing label
  files are left unchanged, so their IDs then point to different names. The last remaining class cannot be removed.
- Selecting a class while a shape is selected changes the class of that shape.

**Label file editing**

- **Live YOLO TXT editor**: the label file of the current image is shown in the right-hand panel and can be edited.
  Changes are saved after a short pause (500 ms) or when the editor loses focus, and the canvas is updated from the
  saved text. Annotation changes on the canvas update the text immediately.
- Lines that the tool cannot interpret are never discarded. They stay in the file and in the editor, and the tool warns
  you once per file.
- Label files are written atomically (temporary file, then replace), and a file is only rewritten when its content
  changes.

**Files**

- File list with a **search box** (case-insensitive substring, debounced) and a **status filter**
  (`All`, `Labeled (✔)`, `Unlabeled`). Labeled images are marked with a check mark and shown in green. An image
  counts as labeled when its label file exists and is not empty.

**Data augmentation** (`Data Augmentation` button)

- Available operations: random **brightness** and **contrast** changes (maximum variance 0.0 to 1.0, default 0.2),
  **horizontal flip**, **vertical flip** and **orthogonal rotation** (90, 180 or 270 degrees, chosen at random).
  Each enabled operation is applied to a variant with a 50% chance.
- The **multiplier** (1 to 20) sets how many variants are attempted per image. Fewer can be written if a variant
  ends up with no operation applied.
- The flips and the rotation are only available with the option **"Augment Labels together with Images"** (on by
  default). With it, the label coordinates are transformed together with the image. Without it, only brightness and
  contrast can be used, and the original label file is copied unchanged next to each variant.
- Output goes to `<image folder>/augmented_images/` with labels in `<image folder>/augmented_images/labels/`.
  Variants are named `<name>_aug_<n>.<ext>` (for example `photo_aug_1.jpg`). The original image and its label are
  copied there too, and existing copies are not overwritten. All images in the folder are processed, including
  unlabeled ones (their variants get no label file). If you enable no operation, only the originals are copied.
- JPEG variants are written with quality 95. A failure on one image is reported at the end and does not stop the run.

**Dataset generation** (`Generate Dataset` button)

- Choose the **train / val / test ratios** with three sliders (default 70 / 15 / 15). The sliders keep the sum at
  100%.
- Only images that have a label file are exported. They are shuffled randomly and copied into the splits.
- The output is written to `<chosen folder>/dataset/`:

  ```
  dataset/
    train/images/  train/labels/
    val/images/    val/labels/
    test/images/   test/labels/     (only if the test split is not empty)
    data.yaml
  ```

  `data.yaml` lists `train`, `val` and `test` (the `test` entry is left empty if there is no test split), `nc`, and the
  `names` from the current class list.
- If `<chosen folder>/dataset` already exists and is not empty, you are asked to confirm. Confirming replaces the
  `train`, `val` and `test` folders and `data.yaml` as a whole. Other content of `dataset/` is kept. The export is built
  in a temporary folder and swapped in when complete, so a failure leaves the previous export in place.
- The export is refused if the image or label folder lies inside one of the `train`, `val` or `test` folders that
  would be replaced. In that case, choose a different output folder.

## Requirements

- **Python 3.11 or newer** (the pinned Pillow 13.0.0 requires it; the code itself uses `Path.is_relative_to`, which
  needs Python 3.9). Developed with Python 3.13.
- **Tkinter**. It is included in the standard Python installers for Windows and macOS. On Linux it is often a separate
  package, for example `sudo apt install python3-tk` on Debian/Ubuntu.
- [Pillow](https://pypi.org/project/pillow/), pinned in `requirements.txt`.
- For development: [pytest](https://pypi.org/project/pytest/), pinned in `requirements-dev.txt` (which also
  includes `requirements.txt`).

## Installation

Windows (PowerShell or cmd):

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

Linux / macOS:

```
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

For development and tests, install `requirements-dev.txt` instead.

## Usage

Start the application from the project root:

```
python main.py
```

(use `.venv\Scripts\python main.py` on Windows or `.venv/bin/python main.py` on Linux / macOS if the virtual
environment is not activated).

1. Click **Select Folder** and choose a folder that contains images. Label files are stored in a `labels`
   subfolder, which is created if it does not exist.
2. Pick a class in the right-hand panel, choose **Rectangle Mode** or **Polygon Mode**, and draw.
3. Move between images with **Previous / Next** or the `Up` / `Down` arrow keys. Changes are saved automatically.

### Keyboard and mouse shortcuts

Keyboard shortcuts are not active while the focus is in a text field (the search box, the label text editor, a
dialog entry or a drop-down), so typing there does not trigger them.

| Input | Action |
| --- | --- |
| Left click and drag (Rectangle mode) | Draw a rectangle (ignored if a side is 2 px or less) |
| Left click (Polygon mode) | Add a polygon vertex |
| Double-click (Polygon mode) | Close the polygon |
| Left click on a shape | Select it (and make its class the current class) |
| Drag a selected shape | Move it |
| Drag a corner handle of the selected rectangle | Resize it |
| Left click and drag (Batch Delete mode) | Delete every annotation whose center is inside the box (box sides must be over 5 px) |
| `Delete` | Delete the selected annotation |
| `Ctrl+C` / `Ctrl+V` | Copy the selected annotation / paste a shifted copy |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `0` to `9` | Select the class with that ID (and apply it to the selected annotation) |
| `Up` / `Down` | Previous / next image in the (filtered) list |
| `Ctrl` + mouse wheel | Zoom in / out |
| Middle mouse button drag | Pan |

## Label format

For an image `<image folder>/photo.jpg`, labels are stored in `<image folder>/labels/photo.txt`, one annotation per
line. Coordinates are normalized to the image size (0 to 1) and written with 6 decimals. Coordinates are clamped to
the image.

```
# rectangle: class x_center y_center width height
0 0.512500 0.430000 0.200000 0.350000

# polygon: class x1 y1 x2 y2 x3 y3 ...
1 0.100000 0.200000 0.400000 0.200000 0.250000 0.600000
```

- A line with four coordinates is read as a rectangle; any other even number of coordinates is read as a polygon.
  The class ID must be a non-negative integer.
- When an image has no annotations left, its label file is deleted (the same happens if you clear the text editor).
- Lines that cannot be interpreted keep their place relative to the other lines when the tool saves the file; lines
  that were after all annotations stay at the end.
- Class names are in `<image folder>/classes.txt`, one per line. The line number (starting at 0) is the class ID.
- Supported images (top level of the chosen folder only): `.jpg`, `.jpeg`, `.png`, `.bmp` (the extension check is
  case-insensitive). Only the JPEG, PNG and BMP decoders are allowed, so a renamed file of another format is
  rejected.

## Folder structure

```
main.py                 entry point
config/config.py        constants (modes, limits, themes, colors)
data/                   logic without Tkinter
  annotation_ops.py       geometry and edit operations (clamp, move, paste, hit tests)
  history.py              undo / redo stack
  storage_manager.py      image list, label files, classes.txt, labeled cache
  fs_utils.py             atomic file writes and copies
  augmenter.py            image + label augmentation
  dataset_generator.py    train/val/test split and data.yaml
ui/                     Tkinter user interface
  app.py                  main window, annotation state, saving
  canvas_manager.py       zoom, pan, rendering, drawing of shapes
  input_controller.py     mouse and keyboard handling
  file_panel.py           file list, search and filter
  label_panel.py          class list (add / edit / remove)
  txt_editor.py           live label text editor
  dialogs.py              augmentation and dataset split dialogs
  layout_manager.py       widget layout and theming
  theme.py, window_utils.py
tests/                  pytest tests
tools/benchmark.py      performance benchmark
```

Folders created by the tool inside your image folder or chosen output folder:

- `labels/` - label files of the opened image folder.
- `augmented_images/` (with `labels/`) - output of data augmentation, inside the image folder.
- `dataset/` - output of dataset generation, inside the folder you choose.

## Testing

```
python -m pytest
```

Some tests open a Tk window; they are skipped if Tk cannot be created (for example on a machine without a display).

Performance benchmark on synthetic data (canvas rendering, file list, augmentation, dataset generation):

```
python tools/benchmark.py --repeat 3
```

It needs a working Tk installation, and it works in a temporary folder that it removes afterwards.

## Privacy note

Augmentation and dataset export write copies of your images. What happens to embedded metadata (such as EXIF) differs:

- **Dataset export** and the **original images copied into `augmented_images/`** are copies of the source files
  (`shutil.copy2`), so their content, including embedded metadata, is unchanged.
- **Augmented variants** (`*_aug_<n>.*`) are re-encoded by Pillow. In a test with a JPEG and a PNG carrying an EXIF tag,
  the variants did not contain the EXIF data. The tool does not intentionally carry EXIF over, but you should not rely
  on this as a way to anonymize images.
- Source images are never modified.

Check the output yourself before you publish a dataset that was made from photos with personal or location data.
