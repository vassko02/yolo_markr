"""Run in a separate interpreter by test_real_startup: real entry point + short main loop, prints JSON."""
import json
import os
import sys
import tkinter as tk
from tkinter import filedialog

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import main  # noqa: E402

work = sys.argv[1]
errors, state, created = [], {}, {}
filedialog.askdirectory = lambda *a, **k: work
tk.Tk.report_callback_exception = lambda self, *exc: errors.append(repr(exc[1]))
real_app, real_loop = main.YoloAnnotatorApp, tk.Tk.mainloop


def capture(root):
    created["app"] = real_app(root)
    return created["app"]


def run_loop(self, n=0):
    app = created["app"]
    self.deiconify()
    self.after(100, app.select_directory)

    def inspect():
        c = app.canvas
        state.update(image_items=[i for i in c.find_all() if c.type(i) == "image"], listbox=app.file_listbox.size(),
                     annotations=len(app.annotations), name=app.current_img_name,
                     editor=app.layout.txt_display.get("1.0", "end-1c"))
    self.after(800, inspect)
    self.after(1500, self.destroy)
    real_loop(self, n)


main.YoloAnnotatorApp = capture
tk.Tk.mainloop = run_loop
main.main()
state["image_items"] = len(state.get("image_items", []))
state["errors"] = errors
print("PROBE " + json.dumps(state))
