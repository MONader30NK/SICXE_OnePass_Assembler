"""Tkinter front end for the one-pass SIC/XE assembler (project bonus).

Run with:
    python gui.py

The GUI replaces the trace file: it shows the rearranged source, the object
program, the full trace and the error list in separate tabs.  It can also save
the three normal output files.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from assembler import Assembler
from rearrange import parse_source, rearrange


class AssemblerGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("SIC/XE One-Pass Assembler")
        self.root.geometry("1100x760")
        self.root.minsize(820, 560)

        self.source_path: Optional[str] = None
        self.assembler: Optional[Assembler] = None

        self._build_ui()
        self._load_default_source()

    # -- UI ---------------------------------------------------------------

    def _build_ui(self) -> None:
        top = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        top.pack(fill="x")

        ttk.Button(top, text="Open source...", command=self.open_source).pack(side="left")
        ttk.Label(top, text="Student:").pack(side="left", padx=(12, 4))
        self.student_var = tk.StringVar(value="student")
        ttk.Entry(top, textvariable=self.student_var, width=22).pack(side="left")
        ttk.Button(top, text="Assemble", command=self.assemble).pack(side="left", padx=(12, 0))
        ttk.Button(top, text="Save outputs...", command=self.save_outputs).pack(side="left", padx=(6, 0))

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(top, textvariable=self.status_var, foreground="#555").pack(side="right")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=4)

        self.source_text = self._add_tab("Source")
        self.rearranged_text = self._add_tab("Rearranged")
        self.object_text = self._add_tab("Object")
        self.trace_text = self._add_tab("Trace")
        self.error_text = self._add_tab("Errors")

        self._set_text(self.error_text, "(no errors)")

    def _add_tab(self, title: str) -> tk.Text:
        frame = ttk.Frame(self.notebook)
        self.notebook.add(frame, text=title)
        text = tk.Text(frame, wrap="none", undo=True, font=("Consolas", 10))
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        text.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return text

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _load_default_source(self) -> None:
        here = os.path.dirname(os.path.abspath(__file__))
        default = os.path.join(here, "samples", "TESTFW.txt")
        if os.path.exists(default):
            self._read_file(default)
        else:
            self._set_text(self.source_text, "")

    def _read_file(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            messagebox.showerror("Open source", str(exc))
            return
        self.source_path = path
        self.source_text.configure(state="normal")
        self.source_text.delete("1.0", "end")
        self.source_text.insert("1.0", text)
        self.status_var.set(f"Loaded {os.path.basename(path)}")
        self.root.title(f"SIC/XE One-Pass Assembler - {os.path.basename(path)}")

    def open_source(self) -> None:
        path = filedialog.askopenfilename(
            title="Open SIC/XE source",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if path:
            self._read_file(path)

    # -- actions ----------------------------------------------------------

    def assemble(self) -> None:
        source = self.source_text.get("1.0", "end-1c")
        statements, trailing = parse_source(source)
        if not statements:
            messagebox.showwarning("Assemble", "The source contains no statements.")
            return

        try:
            order, report, _original, final_layout = rearrange(statements)
            asm = Assembler(
                order,
                report,
                final_layout,
                student=self.student_var.get().strip() or "student",
                source_name=os.path.basename(self.source_path) if self.source_path else "source",
                trailing_comments=trailing,
            )
            asm.run()
        except Exception as exc:  # keep the GUI alive on unexpected input
            messagebox.showerror("Assembler error", f"{type(exc).__name__}: {exc}")
            return

        self.assembler = asm
        self._set_text(self.rearranged_text, asm.rearranged_text)
        self._set_text(self.object_text, asm.obj_text)
        self._set_text(self.trace_text, asm.trace_text)
        if asm.errors:
            self._set_text(self.error_text, "\n".join(asm.errors) + "\n")
            self.status_var.set(f"{len(asm.errors)} error(s)")
            self.notebook.select(self.error_text.master)
        else:
            self._set_text(self.error_text, "(no errors)\n")
            self.status_var.set("Assembled successfully with no errors")

    def save_outputs(self) -> None:
        if self.assembler is None:
            messagebox.showinfo("Save outputs", "Assemble the source first.")
            return
        outdir = filedialog.askdirectory(title="Choose output directory")
        if not outdir:
            return
        asm = self.assembler
        name = (asm.program_name.strip() or "PROGRAM")[:6]
        student = "".join(ch if ch.isalnum() or ch in "._-" else "_"
                          for ch in (self.student_var.get().strip() or "student"))
        base = f"{name}_{student}"
        files = {
            base + "_obj.txt": asm.obj_text,
            base + "_trace.txt": asm.trace_text,
            base + "_rearranged.txt": asm.rearranged_text,
        }
        for filename, content in files.items():
            with open(os.path.join(outdir, filename), "w", encoding="utf-8",
                      newline="\n") as fh:
                fh.write(content)
        messagebox.showinfo("Save outputs", "Saved:\n" + "\n".join(files))
        self.status_var.set(f"Saved {len(files)} files to {outdir}")


def main() -> None:
    root = tk.Tk()
    AssemblerGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
