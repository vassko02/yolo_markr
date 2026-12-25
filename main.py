"""Entry point of the YOLO Annotation Tool."""

import tkinter as tk

from ui.app import YoloAnnotatorApp


def main():
    root = tk.Tk()
    YoloAnnotatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
