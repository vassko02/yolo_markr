"""Integration tests that drive the real app with a hidden Tk root (skipped without a display)."""

import os
from tkinter import filedialog, messagebox
from types import SimpleNamespace

import pytest
from PIL import Image

from ui.app import YoloAnnotatorApp
from ui import input_controller

CANVAS = (1000, 700)
RECT_LINE = "0 0.500000 0.500000 0.200000 0.400000\n"
POLY_LINE = "1 0.100000 0.100000 0.300000 0.100000 0.200000 0.300000\n"


def event(x=0, y=0, **extra):
    fields = {"x": x, "y": y, "num": 0, "delta": 0, "char": ""}
    fields.update(extra)
    return SimpleNamespace(**fields)


@pytest.fixture
def dialogs(monkeypatch):
    """Replaces the message boxes; `answers` decides yes/no questions."""
    log = SimpleNamespace(calls=[], answer=False)

    def recorder(kind):
        def fake(title, message, **kwargs):
            log.calls.append((kind, title, message))
            return log.answer
        return fake

    for kind in ("showerror", "showwarning", "showinfo", "askyesno"):
        monkeypatch.setattr(messagebox, kind, recorder(kind))
    return log


@pytest.fixture
def make_app(clean_tk_root, dialogs):
    def _make(folder=None):
        app = YoloAnnotatorApp(clean_tk_root)
        app.canvas.winfo_width = lambda: CANVAS[0]
        app.canvas.winfo_height = lambda: CANVAS[1]
        if folder is not None:
            open_folder(app, folder)
        return app

    return _make


def open_folder(app, folder, monkeypatch=None):
    original = filedialog.askdirectory
    filedialog.askdirectory = lambda *a, **k: str(folder)
    try:
        app.select_directory()
    finally:
        filedialog.askdirectory = original


@pytest.fixture
def folder(tmp_path):
    """Working folder with pic.png (200x100) + labels, and an unlabeled other.png."""
    root = tmp_path / "work"
    (root / "labels").mkdir(parents=True)
    Image.new("RGB", (200, 100), (20, 30, 40)).save(root / "pic.png")
    Image.new("RGB", (200, 100), (40, 30, 20)).save(root / "other.png")
    (root / "labels" / "pic.txt").write_text(RECT_LINE + POLY_LINE, newline="\n")
    (root / "classes.txt").write_text("cat\ndog\nbird\n")
    return root


def label_text(folder, name):
    path = folder / "labels" / f"{name}.txt"
    # The tool writes platform newlines (as it always did); compare on "\n".
    return path.read_bytes().decode().replace("\r\n", "\n") if path.exists() else None


def click_image_point(app, ix, iy):
    """Simulates a mouse press at an image position."""
    cx, cy = app.canvas_mgr.get_canvas_coords(ix, iy)
    app.input.on_mouse_click(event(cx, cy))
    return cx, cy


def drag_image(app, start, end):
    sx, sy = app.canvas_mgr.get_canvas_coords(*start)
    ex, ey = app.canvas_mgr.get_canvas_coords(*end)
    app.input.on_mouse_click(event(sx, sy))
    app.input.on_mouse_drag(event((sx + ex) / 2, (sy + ey) / 2))
    app.input.on_mouse_drag(event(ex, ey))
    app.input.on_mouse_release(event(ex, ey))


# --- loading and saving --------------------------------------------------------------------

def test_unchanged_label_file_stays_byte_identical_after_a_save(make_app, folder):
    path = folder / "labels" / "pic.txt"
    before, mtime = path.read_bytes(), path.stat().st_mtime_ns
    app = make_app(folder)
    assert app.current_img_name == "other.png"  # sorted first; open the labeled one
    app.load_image("pic.png")
    assert len(app.annotations) == 2
    app.commit_change()
    assert path.read_bytes() == before
    assert path.stat().st_mtime_ns == mtime


def test_loading_alone_never_touches_the_label_file(make_app, folder):
    path = folder / "labels" / "pic.txt"
    stat = path.stat()
    app = make_app(folder)
    app.load_image("pic.png")
    assert path.stat().st_mtime_ns == stat.st_mtime_ns


def test_saves_go_to_the_loaded_image_after_filter_changes(make_app, folder):
    """Regression: the list is rebuilt on save, but the label must still go to the loaded image."""
    app = make_app(folder)
    app.layout.cmb_filter.set("Unlabeled")
    app.file_panel.refresh(app.current_img_name)
    assert app.current_img_name == "other.png" and app.file_panel.filtered_files == ["other.png"]

    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [10, 10, 50, 50]})
    # other.png is labeled now, so the filtered list is empty - a stale index would point elsewhere
    assert app.file_panel.filtered_files == []
    app.add_annotation({"type": "rectangle", "class_idx": 1, "points": [20, 20, 60, 60]})
    assert len(label_text(folder, "other").splitlines()) == 2
    assert label_text(folder, "pic") == RECT_LINE + POLY_LINE


def test_saves_go_to_the_loaded_image_after_a_search(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.layout.ent_search.insert(0, "other")
    app.file_panel.refresh(app.current_img_name)
    assert app.file_panel.filtered_files == ["other.png"]
    app.delete_selected_annotation()  # nothing selected: no-op
    app.annotations.append({"type": "rectangle", "class_idx": 0, "points": [1, 1, 9, 9]})
    app.commit_change()
    assert len(label_text(folder, "pic").splitlines()) == 3
    assert label_text(folder, "other") is None


def test_selection_is_restored_by_name_after_a_refresh(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.file_panel.refresh(app.current_img_name)
    assert app.file_panel.selected_name() == "pic.png"
    app.layout.ent_search.insert(0, "o")  # matches "other" only ("pic" has no o)
    app.file_panel.refresh(app.current_img_name)
    assert app.file_panel.selected_name() is None  # loaded image is filtered out, nothing wrong is highlighted


def test_file_list_row_is_updated_in_place(make_app, folder):
    app = make_app(folder)
    assert app.file_listbox.get(0).startswith("  ")
    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [1, 1, 9, 9]})
    assert app.file_listbox.get(0).startswith("✔")
    assert app.file_panel.selected_name() == "other.png"


def test_neighbor_navigation_works_for_an_image_outside_the_filtered_list(make_app, folder):
    app = make_app(folder)
    app.layout.cmb_filter.set("Labeled (✔)")
    app.file_panel.refresh(app.current_img_name)  # other.png (loaded) is not labeled -> not listed
    assert app.file_panel.neighbor("other.png", +1) == "pic.png"
    assert app.file_panel.neighbor("other.png", -1) is None


def test_bad_lines_are_kept_when_the_canvas_saves(make_app, folder):
    (folder / "labels" / "pic.txt").write_text(RECT_LINE + "garbage here\n")
    app = make_app(folder)
    app.load_image("pic.png")
    app.add_annotation({"type": "rectangle", "class_idx": 2, "points": [5, 5, 15, 15]})
    lines = label_text(folder, "pic").splitlines()
    assert lines[0] == RECT_LINE.strip() and lines[-1] == "garbage here" and len(lines) == 3


def test_unreadable_lines_are_reported_once(make_app, folder, dialogs):
    (folder / "labels" / "pic.txt").write_text(RECT_LINE + "garbage here\n")
    app = make_app(folder)
    app.load_image("pic.png")
    app.load_image("other.png")
    app.load_image("pic.png")
    assert [c[0] for c in dialogs.calls].count("showwarning") == 1


def test_broken_image_keeps_the_previous_state(make_app, folder, dialogs):
    (folder / "zzz.png").write_bytes(b"this is not a png")
    app = make_app(folder)
    app.load_image("pic.png")
    assert app.load_image("zzz.png") is False
    assert app.current_img_name == "pic.png" and len(app.annotations) == 2
    assert dialogs.calls[-1][0] == "showerror"
    assert app.file_panel.selected_name() == "pic.png"


def test_loading_closes_the_image_file(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    os.rename(folder / "pic.png", folder / "renamed.png")  # fails on Windows while the file is held open


# --- folder switching -----------------------------------------------------------------------

def test_folder_switch_resets_everything(make_app, folder, tmp_path):
    app = make_app(folder)
    app.load_image("pic.png")
    app.selected_ann_idx = 0
    app.save_history_state()
    app.input.poly_points.append((1, 1))
    assert app.label_panel.classes == ["cat", "dog", "bird"]

    empty = tmp_path / "empty"
    empty.mkdir()
    open_folder(app, empty)
    assert app.current_img_name is None and app.orig_image is None
    assert app.annotations == [] and app.selected_ann_idx is None
    assert app.history.undo_stack == [] and app.input.poly_points == []
    assert app.label_panel.classes == ["person", "car", "chair", "dog", "bottle"]  # no classes.txt -> defaults
    assert not (empty / "classes.txt").exists()
    assert app.layout.txt_display.get("1.0", "end-1c") == ""


def test_actions_without_an_image_do_not_raise(make_app, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    app = make_app(empty)
    app.undo()
    app.redo()
    app.delete_selected_annotation()
    app.copy_selected_annotation()
    app.paste_selected_annotation()
    app.commit_change()
    app.next_image()
    app.prev_image()
    app.input.on_mouse_click(event(10, 10))
    app.input.on_zoom(SimpleNamespace(num=4, delta=120))
    app.txt_editor.flush()
    app.render_canvas_image()


# --- classes --------------------------------------------------------------------------------

def test_removing_a_used_class_asks_first_and_never_rewrites_labels(make_app, folder, dialogs):
    app = make_app(folder)
    panel = app.label_panel
    panel.select(1)
    before = label_text(folder, "pic")  # uses class 1
    dialogs.answer = False
    panel.remove_label()
    assert panel.classes == ["cat", "dog", "bird"]
    ask = [c for c in dialogs.calls if c[0] == "askyesno"][-1]
    assert "NOT modified" in ask[2]

    dialogs.answer = True
    panel.remove_label()
    assert panel.classes == ["cat", "bird"] and panel.current_idx == 0
    assert (folder / "classes.txt").read_text() == "cat\nbird\n"
    assert label_text(folder, "pic") == before


def test_removing_an_unused_class_needs_no_confirmation(make_app, folder, dialogs):
    app = make_app(folder)
    app.label_panel.select(2)  # no label file uses class 2 or higher
    app.label_panel.remove_label()
    assert app.label_panel.classes == ["cat", "dog"]
    assert not [c for c in dialogs.calls if c[0] == "askyesno"]


def test_empty_label_name_is_rejected(make_app, folder, dialogs, monkeypatch):
    from tkinter import simpledialog
    app = make_app(folder)
    monkeypatch.setattr(simpledialog, "askstring", lambda *a, **k: "   ")
    app.label_panel.add_label()
    app.label_panel.edit_label()
    assert app.label_panel.classes == ["cat", "dog", "bird"]
    monkeypatch.setattr(simpledialog, "askstring", lambda *a, **k: " fish ")
    app.label_panel.add_label()
    assert app.label_panel.classes[-1] == "fish"


def test_changing_the_class_of_the_selection_only_records_a_real_change(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.select_annotation(0)  # class 0
    app.choose_class(0)
    assert app.history.undo_stack == []
    app.choose_class(2)
    assert app.annotations[0]["class_idx"] == 2 and len(app.history.undo_stack) == 1


# --- text editor ---------------------------------------------------------------------------

def test_text_editor_save_is_debounced_and_flushes_on_demand(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    widget = app.layout.txt_display
    app.root.update()
    path = folder / "labels" / "pic.txt"
    mtime = path.stat().st_mtime_ns

    widget.insert("end", "2 0.5 0.5 0.1 0.1")
    app.root.update()
    assert path.stat().st_mtime_ns == mtime  # nothing written yet: waiting for the debounce
    app.txt_editor.flush()
    assert "2 0.5 0.5 0.1 0.1" in path.read_text()
    assert len(app.annotations) == 3


def test_programmatic_text_updates_do_not_schedule_a_save(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.root.update()
    assert app.txt_editor._pending_name is None and app.txt_editor._timer is None


def test_editor_text_is_saved_for_the_image_it_was_typed_into(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.root.update()
    app.layout.txt_display.insert("end", "2 0.5 0.5 0.1 0.1")
    app.root.update()
    app.load_image("other.png")  # switching flushes the pending edit first
    assert "2 0.5 0.5 0.1 0.1" in label_text(folder, "pic")
    assert label_text(folder, "other") is None


def test_editor_keeps_unparsable_lines_as_typed(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.root.update()
    app.layout.txt_display.insert("end", "half typed li")
    app.root.update()
    app.txt_editor.flush()
    assert label_text(folder, "pic").endswith("half typed li")  # no trailing blank lines either
    assert len(app.annotations) == 2


def test_selection_stays_valid_after_the_text_is_reloaded(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.selected_ann_idx = 1
    app.root.update()
    app.layout.txt_display.delete("1.0", "end")
    app.layout.txt_display.insert("1.0", RECT_LINE)
    app.root.update()
    app.txt_editor.flush()
    assert len(app.annotations) == 1 and app.selected_ann_idx is None


# --- keyboard -------------------------------------------------------------------------------

def test_shortcuts_are_ignored_while_typing_in_an_entry(make_app, folder, monkeypatch):
    app = make_app(folder)
    app.load_image("pic.png")
    app.select_annotation(0)
    for widget in (app.layout.ent_search, app.layout.cmb_filter, app.layout.txt_display):
        assert input_controller.is_text_input(widget)
        monkeypatch.setattr(app.root, "focus_get", lambda w=widget: w)
        app.input.on_key_press(event(char="2"))
        app.input._guarded(app.delete_selected_annotation)(None)
        app.input.on_arrow(app.next_image)
        assert len(app.annotations) == 2 and app.annotations[0]["class_idx"] == 0
        assert app.current_img_name == "pic.png"

    monkeypatch.setattr(app.root, "focus_get", lambda: app.canvas)
    app.input.on_key_press(event(char="2"))
    assert app.annotations[0]["class_idx"] == 2


def test_non_ascii_digits_do_not_crash_the_key_handler(make_app, folder, monkeypatch):
    app = make_app(folder)
    monkeypatch.setattr(app.root, "focus_get", lambda: app.canvas)
    app.input.on_key_press(event(char="²"))  # str.isdigit() is True for it, int() fails


def test_arrow_keys_move_exactly_one_image(make_app, folder, monkeypatch):
    app = make_app(folder)
    monkeypatch.setattr(app.root, "focus_get", lambda: app.file_listbox)
    assert app.current_img_name == "other.png"
    result = app.file_listbox.bind("<Down>")
    assert result  # the list has its own binding that stops the default selection move
    app.input.on_arrow(app.next_image)
    assert app.current_img_name == "pic.png"
    app.input.on_arrow(app.next_image)  # already last
    assert app.current_img_name == "pic.png"
    app.input.on_arrow(app.prev_image)
    assert app.current_img_name == "other.png"


def test_both_lists_do_not_keep_the_x_selection(make_app, folder):
    app = make_app(folder)
    assert str(app.file_listbox.cget("exportselection")) in ("0", "False")
    assert str(app.class_listbox.cget("exportselection")) in ("0", "False")


# --- mouse editing --------------------------------------------------------------------------

def test_drawing_a_rectangle_is_clamped_to_the_image(make_app, folder):
    app = make_app(folder)
    app.load_image("other.png")
    sx, sy = app.canvas_mgr.get_canvas_coords(150, 50)
    ex, ey = app.canvas_mgr.get_canvas_coords(400, 300)  # far outside the image
    app.input.on_mouse_click(event(sx, sy))
    app.input.on_mouse_drag(event(ex, ey))
    app.input.on_mouse_release(event(ex, ey))
    pts = app.annotations[0]["points"]
    assert pts == pytest.approx([150, 50, 200, 100])
    assert label_text(folder, "other").split()[1:] == ["0.875000", "0.750000", "0.250000", "0.500000"]


def test_moving_stops_at_the_image_border(make_app, folder):
    app = make_app(folder)
    app.load_image("other.png")
    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [10, 10, 50, 50]})
    drag_image(app, (30, 30), (900, 900))
    assert app.annotations[0]["points"] == pytest.approx([160, 60, 200, 100])
    assert len(app.history.undo_stack) == 2


def test_resizing_by_a_corner_can_flip_over_the_opposite_corner(make_app, folder):
    app = make_app(folder)
    app.load_image("other.png")
    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [50, 20, 100, 60]})
    app.select_annotation(0)
    drag_image(app, (50, 20), (150, 90))  # pull the nw corner past the se corner
    assert app.annotations[0]["points"] == pytest.approx([100, 60, 150, 90])
    drag_image(app, (150, 90), (30, 10))  # the same handle now sits at the far corner
    assert app.annotations[0]["points"] == pytest.approx([30, 10, 100, 60])


def test_clicking_a_handle_without_moving_adds_no_history(make_app, folder):
    app = make_app(folder)
    app.load_image("other.png")
    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [50, 20, 100, 60]})
    app.select_annotation(0)
    undo_before = len(app.history.undo_stack)
    cx, cy = click_image_point(app, 50, 20)
    app.input.on_mouse_release(event(cx, cy))
    assert len(app.history.undo_stack) == undo_before


def test_polygon_double_click_does_not_duplicate_the_last_vertex(make_app, folder):
    app = make_app(folder)
    app.load_image("other.png")
    app.layout.mode_var.set("polygon")
    app.change_mode()
    for point in ((20, 20), (120, 20)):
        click_image_point(app, *point)
    cx, cy = click_image_point(app, 70, 80)  # first click of the double click adds the vertex
    app.input.finish_polygon(event(cx, cy))  # second press arrives as <Double-Button-1>
    [ann] = app.annotations
    assert ann["type"] == "polygon" and len(ann["points"]) == 6
    assert ann["points"] == pytest.approx([20, 20, 120, 20, 70, 80])


def test_polygon_with_fewer_than_three_distinct_points_is_not_created(make_app, folder):
    app = make_app(folder)
    app.load_image("other.png")
    app.layout.mode_var.set("polygon")
    app.change_mode()
    click_image_point(app, 20, 20)
    cx, cy = click_image_point(app, 100, 20)
    app.input.finish_polygon(event(cx, cy))
    assert app.annotations == [] and len(app.input.poly_points) == 2  # still drawing


def test_clicks_while_drawing_a_polygon_never_select_an_annotation(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.layout.mode_var.set("polygon")
    app.change_mode()
    click_image_point(app, 5, 95)  # empty area: first vertex
    click_image_point(app, 100, 50)  # inside the existing rectangle
    assert app.selected_ann_idx is None and len(app.input.poly_points) == 2


def test_switching_images_while_drawing_drops_the_unfinished_polygon(make_app, folder):
    app = make_app(folder)
    app.layout.mode_var.set("polygon")
    app.change_mode()
    click_image_point(app, 20, 20)
    app.load_image("pic.png")
    assert app.input.poly_points == []
    app.redraw()


def test_batch_delete_removes_what_is_inside(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.layout.mode_var.set("batch_delete")
    app.change_mode()
    drag_image(app, (50, 20), (150, 80))  # covers the rectangle center (100, 50), not the polygon
    assert [a["type"] for a in app.annotations] == ["polygon"]
    assert label_text(folder, "pic") == POLY_LINE


def test_undo_and_redo_restore_the_file(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.select_annotation(0)
    app.delete_selected_annotation()
    assert label_text(folder, "pic") == POLY_LINE
    app.undo()
    assert label_text(folder, "pic") == RECT_LINE + POLY_LINE
    app.redo()
    assert label_text(folder, "pic") == POLY_LINE


def test_paste_stays_inside_the_image(make_app, folder):
    app = make_app(folder)
    app.load_image("other.png")
    app.copied_annotation = {"type": "rectangle", "class_idx": 0, "points": [150, 60, 200, 100]}
    app.paste_selected_annotation()
    assert all(0 <= v <= 200 for v in app.annotations[0]["points"][0::2])
    assert all(0 <= v <= 100 for v in app.annotations[0]["points"][1::2])


# --- view -----------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "P", "LA", "CMYK", "I;16", "1", "YCbCr"])
def test_every_common_image_mode_can_be_displayed(make_app, folder, mode):
    ext = "jpg" if mode in ("CMYK", "YCbCr") else "png"  # PNG cannot store those modes
    Image.new(mode, (30, 20)).save(folder / f"mode.{ext}")
    app = make_app(folder)
    assert app.load_image(f"mode.{ext}")
    assert app.orig_image.mode in ("L", "RGB", "RGBA")
    assert app.orig_image.size == (30, 20)


def test_zoom_pan_render_keeps_output_within_the_canvas(make_app, folder):
    big = folder / "big.png"
    Image.new("RGB", (4000, 3000), (1, 2, 3)).save(big)
    app = make_app(folder)
    app.load_image("big.png")
    mgr = app.canvas_mgr
    for zoom in (0.2, 1.0, 4.0, 15.0):
        mgr.set_zoom(zoom)
        app.render_canvas_image()
        part = mgr._visible_part()
        if part is not None:
            _, _, (w, h) = part
            assert w <= CANVAS[0] and h <= CANVAS[1]
    app.input.on_pan_start(event(100, 100))
    app.input.on_pan_drag(event(150, 120))
    assert (mgr.pan_x, mgr.pan_y) == (50, 20)
    app.input.on_pan_end(event(150, 120))
    assert len(app.canvas.find_withtag("img")) == 1


def test_render_cache_is_reused_for_an_identical_view(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    mgr = app.canvas_mgr
    first = mgr._shown_photo
    app.render_canvas_image()
    assert mgr._shown_photo is first


def test_zoom_wheel_respects_limits(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    for _ in range(100):
        app.input.on_zoom(SimpleNamespace(num=4, delta=120))
    assert app.canvas_mgr.zoom_level <= 15.0
    for _ in range(200):
        app.input.on_zoom(SimpleNamespace(num=5, delta=-120))
    assert app.canvas_mgr.zoom_level >= 0.2


def test_zero_sized_canvas_is_survivable(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    mgr = app.canvas_mgr
    assert mgr.update_scales(0, 0, 200, 100) == mgr._fit_size
    mgr.update_scales(500, 500, 0, 0)
    app.render_canvas_image()


def test_theme_toggle_recolors_without_errors(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.select_annotation(0)
    app.toggle_theme()
    assert app.canvas_mgr.theme is app.colors and app.current_theme == "light"
    app.toggle_theme()


# --- dialogs --------------------------------------------------------------------------------

def pump(app, until, limit=500):
    for _ in range(limit):
        app.root.update()
        if until():
            return
    raise AssertionError("dialog did not finish")


def test_augmentation_dialog_runs_and_reports(make_app, folder, dialogs):
    from ui.dialogs import AugmentationDialog
    app = make_app(folder)
    dlg = AugmentationDialog(app.root, app.storage, app.style, app.colors)
    dlg.var_flip_h.set(True)
    dlg.scale_bright.set(0.0)
    dlg.scale_contrast.set(0.0)
    dlg.spin_count.delete(0, "end")
    dlg.spin_count.insert(0, "2")
    dlg._start()
    pump(app, lambda: dlg.closed)
    assert dialogs.calls[-1][0] == "showinfo"
    assert (folder / "augmented_images").is_dir()


def test_augmentation_dialog_validates_multiplier_and_geometry_follows_labels_flag(make_app, folder, dialogs):
    from ui.dialogs import AugmentationDialog
    app = make_app(folder)
    dlg = AugmentationDialog(app.root, app.storage, app.style, app.colors)
    for bad in ("", "x", "0", "99", "-1", "1.5"):
        dlg.spin_count.delete(0, "end")
        dlg.spin_count.insert(0, bad)
        dlg._start()
        assert dialogs.calls[-1][0] == "showerror"
        assert str(dlg.btn_generate.cget("state")) == "normal"
    dlg.var_flip_h.set(True)
    dlg.var_labels_too.set(False)
    dlg._sync_geometry_state()
    assert not dlg.var_flip_h.get()
    assert all(check.instate(["disabled"]) for check in dlg._geometry_checks)
    dlg.var_labels_too.set(True)
    dlg._sync_geometry_state()
    assert not any(check.instate(["disabled"]) for check in dlg._geometry_checks)


def test_closing_the_augmentation_dialog_mid_run_is_harmless(make_app, folder):
    from ui.dialogs import AugmentationDialog
    app = make_app(folder)
    dlg = AugmentationDialog(app.root, app.storage, app.style, app.colors)
    dlg.var_flip_h.set(True)
    dlg._start()
    app.root.update()
    dlg.close()
    for _ in range(20):
        app.root.update()  # pending steps must not touch destroyed widgets


def test_augmentation_dialog_failure_message_and_button_reenabled(make_app, folder, dialogs, monkeypatch):
    from ui import dialogs as dialogs_mod
    app = make_app(folder)

    def boom(**kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(dialogs_mod.DataAugmenter, "augment_dataset", staticmethod(boom))
    dlg = dialogs_mod.AugmentationDialog(app.root, app.storage, app.style, app.colors)
    dlg.var_flip_h.set(True)
    dlg._start()
    pump(app, lambda: dialogs.calls and dialogs.calls[-1][0] == "showwarning")
    assert "disk full" in dialogs.calls[-1][2]
    assert str(dlg.btn_generate.cget("state")) == "normal" and not dlg.closed


def test_split_dialog_exports_and_asks_before_overwriting(make_app, folder, dialogs, tmp_path, monkeypatch):
    from ui.dialogs import SplitDialog
    app = make_app(folder)
    out = tmp_path / "export"
    out.mkdir()
    monkeypatch.setattr(filedialog, "askdirectory", lambda *a, **k: str(out))
    dlg = SplitDialog(app.root, app.storage, app.label_panel.classes, app.colors)
    assert [dlg.sliders[k].get() for k in ("train", "val", "test")] == [70, 15, 15]
    dlg._run()
    assert (out / "dataset" / "data.yaml").exists() and dlg.closed

    dlg = SplitDialog(app.root, app.storage, app.label_panel.classes, app.colors)
    dialogs.answer = False  # decline the overwrite
    stale = out / "dataset" / "train" / "images" / "stale.png"
    stale.write_bytes(b"x")
    dlg._run()
    assert stale.exists() and not dlg.closed
    dialogs.answer = True
    dlg._run()
    assert not stale.exists()


def test_split_dialog_sliders_keep_a_sum_of_100(make_app, folder):
    from ui.dialogs import SplitDialog
    app = make_app(folder)
    dlg = SplitDialog(app.root, app.storage, [], app.colors)
    # A hidden window never redraws its scales, so their command callbacks are triggered by hand.
    dlg.sliders["train"].set(40)
    dlg._on_slider("train")
    assert sum(s.get() for s in dlg.sliders.values()) == 100
    dlg.sliders["test"].set(100)
    dlg._on_slider("test")
    assert sum(s.get() for s in dlg.sliders.values()) == 100 and dlg.sliders["train"].get() == 0


def test_split_dialog_reports_errors_and_stays_usable(make_app, folder, dialogs, tmp_path, monkeypatch):
    from ui import dialogs as dialogs_mod
    app = make_app(folder)

    def boom(**kwargs):
        raise OSError("read-only target")

    monkeypatch.setattr(dialogs_mod.DatasetGenerator, "generate_yolo_dataset", staticmethod(boom))
    monkeypatch.setattr(filedialog, "askdirectory", lambda *a, **k: str(tmp_path / "t"))
    dlg = dialogs_mod.SplitDialog(app.root, app.storage, [], app.colors)
    dlg._run()
    assert dialogs.calls[-1][0] == "showerror" and "read-only target" in dialogs.calls[-1][2]
    assert str(dlg.btn_execute.cget("state")) == "normal"


def _replace_editor_text(app, text):
    app.root.update()
    app.layout.txt_display.delete("1.0", "end")
    app.layout.txt_display.insert("end", text)
    app.root.update()
    app.txt_editor.flush()


def test_undo_after_a_text_edit_returns_to_the_state_before_the_edit(make_app, folder, dialogs):
    app = make_app(folder)
    app.load_image("pic.png")
    app.add_annotation({"type": "rectangle", "class_idx": 2, "points": [0, 0, 20, 10]})
    before_edit = label_text(folder, "pic")
    assert len(app.annotations) == 3
    _replace_editor_text(app, "1 0.5 0.5 0.1 0.1\n")
    assert [a["class_idx"] for a in app.annotations] == [1]
    app.undo()
    assert label_text(folder, "pic") == before_edit and len(app.annotations) == 3
    app.redo()
    assert [a["class_idx"] for a in app.annotations] == [1]
    assert label_text(folder, "pic") == "1 0.500000 0.500000 0.100000 0.100000\n"


def test_text_edit_clears_the_redo_branch(make_app, folder, dialogs):
    app = make_app(folder)
    app.load_image("pic.png")
    app.add_annotation({"type": "rectangle", "class_idx": 2, "points": [0, 0, 20, 10]})
    app.undo()
    assert app.history.redo_stack
    _replace_editor_text(app, "1 0.5 0.5 0.1 0.1\n")
    assert not app.history.redo_stack
    app.redo()  # nothing to redo any more
    assert [a["class_idx"] for a in app.annotations] == [1]


def test_text_edit_that_changes_nothing_leaves_the_history_alone(make_app, folder, dialogs):
    app = make_app(folder)
    app.load_image("pic.png")
    app.add_annotation({"type": "rectangle", "class_idx": 2, "points": [0, 0, 20, 10]})
    depth = len(app.history.undo_stack)
    _replace_editor_text(app, label_text(folder, "pic") + "\n\n")  # only blank lines are added
    assert len(app.history.undo_stack) == depth


def test_text_edit_that_only_adds_an_unreadable_line_is_one_undoable_step(make_app, folder, dialogs):
    app = make_app(folder)
    app.load_image("pic.png")
    app.add_annotation({"type": "rectangle", "class_idx": 2, "points": [0, 0, 20, 10]})
    before_edit = label_text(folder, "pic")
    depth = len(app.history.undo_stack)
    _replace_editor_text(app, before_edit + "just a comment\n")
    assert len(app.history.undo_stack) == depth + 1 and len(app.annotations) == 3
    app.undo()
    assert label_text(folder, "pic") == before_edit
    app.redo()
    assert label_text(folder, "pic") == before_edit + "just a comment\n"


def test_renamed_image_of_a_disallowed_format_shows_the_load_error_and_keeps_the_previous_image(make_app, folder, dialogs):
    Image.new("RGB", (10, 10)).save(folder / "zz_fake.png", format="GIF")
    app = make_app(folder)
    app.load_image("pic.png")
    assert app.load_image("zz_fake.png") is False
    assert dialogs.calls[-1][0] == "showerror" and "zz_fake.png" in dialogs.calls[-1][2]
    assert app.current_img_name == "pic.png"


def test_split_dialog_refuses_to_export_over_its_own_source_and_deletes_nothing(make_app, dialogs, tmp_path, monkeypatch):
    from ui.dialogs import SplitDialog
    out = tmp_path / "x"
    images = out / "dataset" / "train" / "images"
    (images / "labels").mkdir(parents=True)
    Image.new("RGB", (20, 20)).save(images / "keep.png")
    (images / "labels" / "keep.txt").write_text("0 0.5 0.5 0.1 0.1\n")
    (out / "dataset" / "val").mkdir()
    app = make_app(images)  # a previous export reopened as the working folder
    dialogs.answer = True   # the user confirms the overwrite question
    monkeypatch.setattr(filedialog, "askdirectory", lambda *a, **k: str(out))
    dlg = SplitDialog(app.root, app.storage, ["a"], app.colors)
    dlg._run()
    kind, title, message = dialogs.calls[-1]
    assert kind == "showerror" and title == "Cannot export" and "would be replaced" in message
    assert (images / "keep.png").exists() and (images / "labels" / "keep.txt").exists()
    assert str(dlg.btn_execute.cget("state")) == "normal" and not dlg.closed


def test_rendered_pixels_line_up_with_annotation_coordinates(make_app, folder, monkeypatch):
    """The drawn image part must sit exactly where get_canvas_coords says it does (zoom + pan)."""
    from PIL import ImageTk
    block = Image.new("RGB", (400, 300), (0, 0, 0))
    block.paste((255, 0, 0), (100, 50, 200, 150))
    block.save(folder / "block.png")
    app = make_app(folder)
    app.load_image("block.png")
    shown = {}
    real = ImageTk.PhotoImage

    def recording(image, **kwargs):
        shown["image"] = image.convert("RGB")
        return real(image, **kwargs)

    monkeypatch.setattr("ui.canvas_manager.ImageTk.PhotoImage", recording)
    mgr = app.canvas_mgr

    def pixel_at_image_point(ix, iy):
        cx, cy = mgr.get_canvas_coords(ix, iy)
        ox, oy = app.canvas.coords(app.canvas.find_withtag("img")[0])
        px, py = int(cx - ox), int(cy - oy)
        if not (0 <= px < shown["image"].width and 0 <= py < shown["image"].height):
            return None
        return shown["image"].getpixel((px, py))

    for zoom, pan in ((1.0, (0, 0)), (4.0, (0, 0)), (4.0, (-300, 120)), (15.0, (-1500, -800)), (0.5, (30, -20))):
        mgr.set_image(app.orig_image)  # empty cache so the pixels are really produced
        mgr.set_zoom(zoom)
        mgr.pan_x, mgr.pan_y = pan
        app.render_canvas_image()
        inside, outside = pixel_at_image_point(101, 51), pixel_at_image_point(99, 49)
        assert inside in (None, (255, 0, 0)), (zoom, pan, inside)
        assert outside in (None, (0, 0, 0)), (zoom, pan, outside)
        if zoom == 1.0:
            assert inside == (255, 0, 0) and outside == (0, 0, 0)


def test_annotation_with_an_unlisted_class_id_does_not_break_the_label_panel(make_app, folder, dialogs):
    (folder / "labels" / "other.txt").write_text("9 0.5 0.5 0.2 0.2\n")
    app = make_app(folder)
    assert app.current_img_name == "other.png"
    app.select_annotation(0)
    assert app.current_class_idx == 9
    app.label_panel.edit_label()
    app.label_panel.remove_label()
    assert app.label_panel.classes == ["cat", "dog", "bird"]
    app.draw_annotations()  # caption falls back to "ID 9"


def test_unreadable_classes_file_does_not_leave_the_app_half_switched(make_app, folder, tmp_path, dialogs, monkeypatch):
    app = make_app(folder)
    app.load_image("pic.png")
    other = tmp_path / "other_folder"
    other.mkdir()
    Image.new("RGB", (10, 10)).save(other / "x.png")

    def boom():
        raise PermissionError("denied")

    monkeypatch.setattr(app.storage, "load_classes", boom)
    open_folder(app, other)
    assert dialogs.calls[-1][0] == "showerror"
    assert app.current_img_name == "x.png" and app.storage.image_dir == str(other)
    assert app.label_panel.classes == ["person", "car", "chair", "dog", "bottle"]


def test_failed_folder_scan_keeps_the_previous_folder(make_app, folder, tmp_path, dialogs, monkeypatch):
    app = make_app(folder)
    app.load_image("pic.png")
    other = tmp_path / "other_folder"
    other.mkdir()

    def denied(labels_dir):
        raise PermissionError("denied")

    monkeypatch.setattr(type(app.storage), "_scan_labeled", staticmethod(denied))
    open_folder(app, other)
    assert dialogs.calls[-1][0] == "showerror"
    assert app.current_img_name == "pic.png" and app.storage.image_dir == str(folder)


def test_label_save_failure_is_reported_and_leaves_the_file_intact(make_app, folder, dialogs, monkeypatch):
    app = make_app(folder)
    app.load_image("pic.png")
    before = (folder / "labels" / "pic.txt").read_bytes()

    def boom(src, dst):
        raise PermissionError("locked by another program")

    monkeypatch.setattr("data.fs_utils.os.replace", boom)
    app.add_annotation({"type": "rectangle", "class_idx": 0, "points": [1, 1, 20, 20]})
    assert dialogs.calls[-1][0] == "showerror" and "could not be saved" in dialogs.calls[-1][2]
    assert (folder / "labels" / "pic.txt").read_bytes() == before
    assert [p.name for p in (folder / "labels").iterdir()] == ["pic.txt"]  # no stray temp file


def test_navigation_and_modifier_keys_in_the_editor_do_not_trigger_a_save(make_app, folder):
    app = make_app(folder)
    app.load_image("pic.png")
    app.root.update()
    widget = app.layout.txt_display
    for sequence in ("<KeyRelease-Left>", "<KeyRelease-Right>", "<KeyRelease-Up>", "<KeyRelease-Shift_L>",
                     "<KeyRelease-Control_L>", "<KeyRelease-Home>"):
        widget.event_generate(sequence)
    app.root.update()
    assert app.txt_editor._pending_name is None and app.txt_editor._timer is None


def test_text_edit_is_saved_by_itself_after_the_debounce_delay(make_app, folder):
    import time
    app = make_app(folder)
    app.load_image("pic.png")
    app.root.update()
    path = folder / "labels" / "pic.txt"
    app.layout.txt_display.insert("end", "2 0.5 0.5 0.1 0.1")
    deadline = time.time() + 3
    while time.time() < deadline and "2 0.5 0.5 0.1 0.1" not in path.read_text():
        app.root.update()
        time.sleep(0.02)
    assert "2 0.5 0.5 0.1 0.1" in path.read_text()
    assert len(app.annotations) == 3
