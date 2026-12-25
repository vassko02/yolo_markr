"""Starts the app through the real entry point (main.main) and runs the Tk main loop briefly."""

import os
import subprocess
import sys
import time

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_main_entry_point_loads_a_folder_and_runs_the_mainloop(tmp_path):
    """Separate interpreter: Tk's mainloop only ends when no other root exists in the process."""
    import json
    work = tmp_path / "work"
    (work / "labels").mkdir(parents=True)
    Image.new("RGB", (320, 240), (30, 60, 90)).save(work / "photo.jpg", quality=90)
    (work / "labels" / "photo.txt").write_text("0 0.5 0.5 0.25 0.25\n")
    probe = os.path.join(ROOT, "tests", "_startup_probe.py")
    res = subprocess.run([sys.executable, probe, str(work)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    line = [ln for ln in res.stdout.splitlines() if ln.startswith("PROBE ")][-1]
    state = json.loads(line[6:])
    assert state["errors"] == [] and "Traceback" not in res.stderr, (state, res.stderr)
    assert state["name"] == "photo.jpg" and state["image_items"] >= 1 and state["listbox"] == 1
    assert state["annotations"] == 1 and state["editor"].startswith("0 0.5")


def test_python_main_py_starts_and_stays_up(tmp_path):
    py = sys.executable
    proc = subprocess.Popen([py, "main.py"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        time.sleep(4)
        assert proc.poll() is None, proc.communicate()[1].decode(errors="replace")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
    err = proc.stderr.read().decode(errors="replace")
    assert "Traceback" not in err, err
