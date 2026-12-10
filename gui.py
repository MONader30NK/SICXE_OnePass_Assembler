"""Tkinter front end for the one-pass SIC/XE assembler (project bonus).

Run with:
    python gui.py

The interface has a source editor with line numbers and syntax colouring, a
split output area (object / trace / errors / symbol and literal tables), a
quick-load panel for the supplied test inputs, a live summary panel, and a
light/dark theme toggle.  All actions use the same assembler classes as the
command-line version, so the results are identical.
"""

from __future__ import annotations

import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from assembler import Assembler
from rearrange import parse_source, rearrange, split_fields, strip_inline_comment


class AssemblerGUI:
    LIGHT = {
        "root": "#f4f6fa", "panel": "#ffffff", "text": "#0f172a",
        "text_bg": "#fbfcfe", "gutter_bg": "#eef1f6", "gutter_fg": "#9aa4b2",
        "field": "#ffffff", "tree_bg": "#ffffff", "tree_alt": "#f3f6fb",
    }
    DARK = {
        "root": "#181a1f", "panel": "#202329", "text": "#e5e7eb",
        "text_bg": "#1b1e24", "gutter_bg": "#25282f", "gutter_fg": "#7c8798",
        "field": "#2a2e36", "tree_bg": "#24272e", "tree_alt": "#2b2f37",
    }

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("SIC/XE One-Pass Assembler")
        self.root.geometry("1240x800")
        self.root.minsize(980, 620)

        self.source_path: Optional[str] = None
        self.assembler: Optional[Assembler] = None
        self.theme = "light"

        self._build_ui()
        self._apply_theme("light")
        self._load_default_source()
        if self.source_text.get("1.0", "end-1c").strip():
            self.assemble()

        self.root.bind("<F5>", lambda _event: self.assemble())

    # -- UI construction ---------------------------------------------------

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Logo.TLabel", font=("Segoe UI", 14, "bold"), foreground="#2563eb")
        style.configure("Heading.TLabel", font=("Segoe UI", 9, "bold"), foreground="#6b7280")
        style.configure("Card.TLabelframe", padding=8)
        style.configure("Card.TLabelframe.Label", font=("Segoe UI", 9, "bold"), foreground="#6b7280")
        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"))
        style.configure("Treeview", rowheight=22, font=("Consolas", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))
        style.configure("Badge.TLabel", foreground="#166534", background="#dcfce7",
                        padding=(6, 2))

        # Toolbar
        top = ttk.Frame(self.root, padding=(10, 8, 10, 6))
        top.pack(fill="x")
        ttk.Label(top, text="SIC/XE Assembler", style="Logo.TLabel").pack(side="left", padx=(0, 14))
        ttk.Button(top, text="Assemble (F5)", style="Primary.TButton",
                   command=self.assemble).pack(side="left")
        ttk.Button(top, text="Open source…", command=self.open_source).pack(side="left", padx=(6, 0))
        ttk.Button(top, text="Save outputs…", command=self.save_outputs).pack(side="left", padx=(6, 0))
        ttk.Button(top, text="Clear", command=self.clear).pack(side="left", padx=(6, 0))
        ttk.Frame(top).pack(side="left", expand=True)
        self.theme_button = ttk.Button(top, text="Dark mode", command=self.toggle_theme)
        self.theme_button.pack(side="left")

        # Three-column workspace
        work = tk.PanedWindow(self.root, orient=tk.HORIZONTAL, sashwidth=5)
        work.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        left = ttk.Frame(work, padding=(10, 10))
        center = tk.PanedWindow(work, orient=tk.VERTICAL, sashwidth=5)
        right = ttk.Frame(work, padding=(10, 10))
        work.add(left)
        work.add(center)
        work.add(right)
        work.paneconfigure(left, width=218)
        work.paneconfigure(right, width=252)

        self._build_left(left)
        self._build_center(center)
        self._build_right(right)

        # Status bar
        status = ttk.Frame(self.root, padding=(10, 6))
        status.pack(fill="x")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(status, textvariable=self.status_var).pack(side="left")
        self.error_badge = ttk.Label(status, text="no errors", style="Badge.TLabel")
        self.error_badge.pack(side="left", padx=(12, 0))
        ttk.Frame(status).pack(side="left", expand=True)
        self.loc_var = tk.StringVar(value="LOCCTR —")
        self.file_var = tk.StringVar(value="no file")
        ttk.Label(status, textvariable=self.loc_var).pack(side="left", padx=(0, 12))
        ttk.Label(status, textvariable=self.file_var).pack(side="left")

    def _build_left(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="PROJECT", style="Heading.TLabel").pack(anchor="w")
        self.project_file = tk.StringVar(value="(none)")
        ttk.Label(parent, textvariable=self.project_file, wraplength=190,
                  foreground="#2563eb").pack(anchor="w", pady=(4, 12), fill="x")

        ttk.Label(parent, text="Student name / ID", style="Heading.TLabel").pack(anchor="w")
        self.student_var = tk.StringVar(value="student")
        ttk.Entry(parent, textvariable=self.student_var).pack(fill="x", pady=(4, 16))

        ttk.Label(parent, text="QUICK LOAD + ASSEMBLE", style="Heading.TLabel").pack(anchor="w")
        here = os.path.dirname(os.path.abspath(__file__))
        presets = [
            ("TESTFW.txt", os.path.join(here, "samples", "TESTFW.txt")),
            ("ALLFMT.txt — all formats", os.path.join(here, "tests", "ALLFMT.txt")),
            ("ERRORS.txt — 12 errors", os.path.join(here, "tests", "ERRORS.txt")),
            ("R1_SAFE.txt — R1 move", os.path.join(here, "tests", "R1_SAFE.txt")),
            ("R1_RANGE.txt — range check", os.path.join(here, "tests", "R1_RANGE.txt")),
            ("LONG.txt — long BYTE", os.path.join(here, "tests", "LONG.txt")),
        ]
        for label, path in presets:
            ttk.Button(parent, text=label,
                       command=lambda p=path: self.quick_load(p)).pack(fill="x", pady=2)

        ttk.Label(parent, text="Tip: press F5 to assemble.",
                  foreground="#6b7280", wraplength=190).pack(anchor="w", pady=(18, 0))

    def _build_center(self, parent: tk.PanedWindow) -> None:
        top = ttk.Frame(parent)
        bottom = ttk.Frame(parent)
        parent.add(top)
        parent.add(bottom)
        parent.paneconfigure(top, height=400)
        parent.paneconfigure(bottom, height=200)

        self.source_book = ttk.Notebook(top)
        self.source_book.pack(fill="both", expand=True, padx=4, pady=4)
        self.source_text, self.source_gutter = self._add_code_tab(self.source_book, "Source", True)
        self.rearranged_text, self.rearranged_gutter = self._add_code_tab(
            self.source_book, "Rearranged", False)

        self.output_book = ttk.Notebook(bottom)
        self.output_book.pack(fill="both", expand=True, padx=4, pady=4)
        self.object_text = self._add_output_text(self.output_book, "Object")
        self.trace_text = self._add_output_text(self.output_book, "Trace")
        self.error_text = self._add_output_text(self.output_book, "Errors")
        self.sym_tree = self._add_tree_tab(
            self.output_book, "SYMTAB",
            [("Name", 130), ("Address", 90), ("Status", 90), ("Refs", 160)])
        self.lit_tree = self._add_tree_tab(
            self.output_book, "Literals",
            [("Text", 130), ("Len", 50), ("Address", 90), ("Status", 100), ("Refs", 160)])

        self.source_text.bind("<KeyRelease>", self._on_source_change)

    def _build_right(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="ASSEMBLY SUMMARY", style="Heading.TLabel").pack(anchor="w")
        self.error_var = tk.StringVar(value="0")
        self.length_var = tk.StringVar(value="——")
        self.entry_var = tk.StringVar(value="——")
        self.count_var = tk.StringVar(value="0 / 0")

        for title, var in (("Errors", self.error_var), ("Program length", self.length_var),
                           ("Entry point", self.entry_var), ("Symbols / literals", self.count_var)):
            card = ttk.LabelFrame(parent, text=title, style="Card.TLabelframe")
            card.pack(fill="x", pady=4)
            ttk.Label(card, textvariable=var, font=("Segoe UI", 16, "bold")).pack(anchor="w")

        ttk.Label(parent, text="SYMBOL TABLE", style="Heading.TLabel").pack(anchor="w", pady=(16, 4))
        self.side_sym = self._make_tree(parent,
                                        [("Name", 90), ("Addr", 70), ("Status", 70)])

    def _add_code_tab(self, book: ttk.Notebook, title: str,
                      editable: bool) -> tuple[tk.Text, tk.Text]:
        frame = ttk.Frame(book)
        book.add(frame, text=title)
        gutter = tk.Text(frame, width=4, wrap="none", highlightthickness=0,
                         font=("Consolas", 10), takefocus=0)
        text = tk.Text(frame, wrap="none", undo=editable, font=("Consolas", 10),
                       highlightthickness=0, insertbackground="#2563eb")
        yscroll = ttk.Scrollbar(frame, orient="vertical",
                                command=lambda *a: (text.yview(*a), gutter.yview(*a)))
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=lambda *a: (yscroll.set(*a), gutter.yview_moveto(a[0])),
                       xscrollcommand=xscroll.set)
        gutter.configure(yscrollcommand=yscroll.set)
        gutter.grid(row=0, column=0, sticky="nsew")
        text.grid(row=0, column=1, sticky="nsew")
        yscroll.grid(row=0, column=2, sticky="ns")
        xscroll.grid(row=1, column=1, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        if not editable:
            text.configure(state="disabled")
        return text, gutter

    def _add_output_text(self, book: ttk.Notebook, title: str) -> tk.Text:
        frame = ttk.Frame(book)
        book.add(frame, text=title)
        text = tk.Text(frame, wrap="none", font=("Consolas", 10), highlightthickness=0)
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set, state="disabled")
        text.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return text

    def _add_tree_tab(self, book: ttk.Notebook, title: str,
                      columns: list[tuple[str, int]]) -> ttk.Treeview:
        frame = ttk.Frame(book)
        book.add(frame, text=title)
        tree = self._make_tree(frame, columns)
        tree.pack(fill="both", expand=True)
        return tree

    @staticmethod
    def _make_tree(parent: tk.Widget, columns: list[tuple[str, int]]) -> ttk.Treeview:
        tree = ttk.Treeview(parent, columns=[c[0] for c in columns],
                            show="headings", height=8)
        for name, width in columns:
            tree.heading(name, text=name,
                         command=lambda c=name: AssemblerGUI._sort_tree(tree, c))
            tree.column(name, width=width, anchor="w")
        return tree

    @staticmethod
    def _sort_tree(tree: ttk.Treeview, column: str) -> None:
        rows = [(tree.set(item, column), item) for item in tree.get_children("")]
        rows.sort(key=lambda pair: pair[0].lower())
        for index, (_value, item) in enumerate(rows):
            tree.move(item, "", index)

    # -- text helpers ------------------------------------------------------

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _update_gutter(self, widget: tk.Text, gutter: tk.Text) -> None:
        count = int(widget.index("end-1c").split(".")[0])
        gutter.configure(state="normal")
        gutter.delete("1.0", "end")
        if count:
            gutter.insert("1.0", "\n".join(str(i) for i in range(1, count + 1)) + "\n")
        gutter.configure(state="disabled")
        gutter.yview_moveto(widget.yview()[0])

    def _on_source_change(self, _event: tk.Event) -> None:
        self._update_gutter(self.source_text, self.source_gutter)
        self._highlight_source()

    def _highlight_source(self) -> None:
        text = self.source_text
        for tag in ("lbl", "op", "num", "str", "cmt"):
            text.tag_remove(tag, "1.0", "end")
        lines = text.get("1.0", "end-1c").splitlines()
        for lineno, line in enumerate(lines, 1):
            if not line.strip():
                continue
            start = f"{lineno}.0"
            end = f"{lineno}.end"
            if strip_inline_comment(line.expandtabs(8)).lstrip().startswith("."):
                text.tag_add("cmt", start, end)
                continue

            label, opcode, operand = split_fields(strip_inline_comment(line.expandtabs(8)))
            cursor = 0
            for token, tag in ((label, "lbl"), (opcode, "op")):
                if not token:
                    continue
                found = line.find(token, cursor)
                if found >= 0:
                    text.tag_add(tag, f"{lineno}.{found}", f"{lineno}.{found + len(token)}")
                    cursor = found + len(token)
            for match in re.finditer(r"(?:[CXcx])?'[^']*'|=[CXcx]'[^']*'", operand):
                found = line.find(match.group(0), cursor)
                if found >= 0:
                    text.tag_add("str", f"{lineno}.{found}", f"{lineno}.{found + len(match.group(0))}")
            for match in re.finditer(r"#[0-9A-Fa-f]+|\b[0-9A-Fa-f]{2,}\b", operand):
                found = line.find(match.group(0), cursor)
                if found >= 0:
                    text.tag_add("num", f"{lineno}.{found}", f"{lineno}.{found + len(match.group(0))}")

    # -- actions -----------------------------------------------------------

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
        self.source_text.configure(state="normal")
        self.root.title(f"SIC/XE One-Pass Assembler — {os.path.basename(path)}")
        self.project_file.set(os.path.basename(path))
        self.file_var.set(os.path.basename(path))
        self._update_gutter(self.source_text, self.source_gutter)
        self._highlight_source()
        self.status_var.set(f"Loaded {os.path.basename(path)}")

    def quick_load(self, path: str) -> None:
        if not os.path.exists(path):
            messagebox.showerror("Quick load", f"File not found:\n{path}")
            return
        self._read_file(path)
        self.assemble()

    def open_source(self) -> None:
        path = filedialog.askopenfilename(
            title="Open SIC/XE source",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if path:
            self._read_file(path)

    def assemble(self) -> None:
        source = self.source_text.get("1.0", "end-1c")
        statements, trailing = parse_source(source)
        if not statements:
            messagebox.showwarning("Assemble", "The source contains no statements.")
            return

        try:
            order, report, _original, final_layout = rearrange(statements)
            asm = Assembler(
                order, report, final_layout,
                student=self.student_var.get().strip() or "student",
                source_name=os.path.basename(self.source_path) if self.source_path else "source",
                trailing_comments=trailing,
            )
            asm.run()
        except Exception as exc:
            messagebox.showerror("Assembler error", f"{type(exc).__name__}: {exc}")
            return

        self.assembler = asm
        self._set_text(self.rearranged_text, asm.rearranged_text)
        self._update_gutter(self.rearranged_text, self.rearranged_gutter)
        self._set_text(self.object_text, asm.obj_text)
        self._set_text(self.trace_text, asm.trace_text)
        self._set_text(self.error_text, "\n".join(asm.errors) + "\n" if asm.errors
                       else "(no errors)\n")
        self._fill_tables(asm)

        errors = len(asm.errors)
        self.error_var.set(str(errors))
        self.length_var.set(f"{max(0, asm.loc - asm.start_addr):06X}")
        self.entry_var.set(f"{asm.entry or 0:06X}")
        self.count_var.set(f"{len(asm.symtab)} / {len(asm.littab)}")
        self.loc_var.set(f"LOCCTR {asm.loc:06X}")
        self.error_badge.configure(text=f"{errors} error(s)" if errors else "no errors")
        self.output_book.tab(2, text=f"Errors ({errors})")

        if errors:
            self.status_var.set(f"Assembled with {errors} error(s)")
            self.output_book.select(self.error_text.master)
        else:
            self.status_var.set("Assembled successfully with no errors")
            self.output_book.select(self.object_text.master)

    def _fill_tables(self, asm: Assembler) -> None:
        for tree in (self.sym_tree, self.side_sym):
            for row in tree.get_children(""):
                tree.delete(row)
        for name in sorted(asm.symtab):
            entry = asm.symtab[name]
            addr = f"{entry.address:06X}" if entry.address is not None else "------"
            refs = ", ".join(str(r.stmt.out_line) for r in entry.refs) or "-"
            status = "defined" if entry.defined else "undefined"
            self.sym_tree.insert("", "end", values=(name, addr, status, refs))
            self.side_sym.insert("", "end", values=(name, addr, status))
        for row in self.lit_tree.get_children(""):
            self.lit_tree.delete(row)
        for text in asm.lit_order:
            lit = asm.littab[text]
            addr = f"{lit.address:06X}" if lit.address is not None else "------"
            status = "placed" if lit.placed else "not placed"
            refs = ", ".join(str(r.stmt.out_line) for r in lit.refs) or "-"
            self.lit_tree.insert("", "end",
                                 values=(text, lit.size, addr, status, refs))

    def clear(self) -> None:
        self.source_text.configure(state="normal")
        self.source_text.delete("1.0", "end")
        self.source_text.configure(state="normal")
        self._update_gutter(self.source_text, self.source_gutter)
        for widget in (self.rearranged_text, self.object_text, self.trace_text, self.error_text):
            self._set_text(widget, "")
        self._update_gutter(self.rearranged_text, self.rearranged_gutter)
        for tree in (self.sym_tree, self.lit_tree, self.side_sym):
            for row in tree.get_children(""):
                tree.delete(row)
        self.assembler = None
        self.source_path = None
        self.project_file.set("(none)")
        self.file_var.set("no file")
        self.status_var.set("Ready")
        self.error_badge.configure(text="no errors")
        self.error_var.set("0")
        self.length_var.set("——")
        self.entry_var.set("——")
        self.count_var.set("0 / 0")
        self.loc_var.set("LOCCTR —")
        self.output_book.tab(2, text="Errors")
        self.root.title("SIC/XE One-Pass Assembler")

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
        try:
            for filename, content in files.items():
                with open(os.path.join(outdir, filename), "w", encoding="utf-8",
                          newline="\n") as fh:
                    fh.write(content)
        except OSError as exc:
            messagebox.showerror("Save outputs", str(exc))
            return
        messagebox.showinfo("Save outputs", "Saved:\n" + "\n".join(files))
        self.status_var.set(f"Saved {len(files)} files to {outdir}")

    # -- theme -------------------------------------------------------------

    def toggle_theme(self) -> None:
        self._apply_theme("dark" if self.theme == "light" else "light")

    def _apply_theme(self, name: str) -> None:
        self.theme = name
        c = self.LIGHT if name == "light" else self.DARK
        self.root.configure(bg=c["root"])
        style = ttk.Style()
        style.configure("TFrame", background=c["root"])
        style.configure("TLabel", background=c["root"])
        style.configure("TEntry", fieldbackground=c["field"])
        style.configure("Treeview", background=c["tree_bg"], fieldbackground=c["tree_bg"],
                        foreground=c["text"])
        style.configure("Treeview.Heading", background=c["gutter_bg"], foreground=c["text"])
        style.map("Treeview", background=[("selected", "#2563eb")])
        if name == "dark":
            style.configure("Primary.TButton", background="#2563eb", foreground="#ffffff")
            style.configure("Badge.TLabel", background="#14532d", foreground="#bbf7d0")
        else:
            style.configure("Primary.TButton", background="#2563eb", foreground="#ffffff")
            style.configure("Badge.TLabel", background="#dcfce7", foreground="#166534")
        self.theme_button.configure(text="Light mode" if name == "dark" else "Dark mode")
        for widget in (self.source_text, self.rearranged_text, self.object_text,
                       self.trace_text, self.error_text, self.source_gutter,
                       self.rearranged_gutter):
            widget.configure(background=c["gutter_bg"] if widget in (self.source_gutter,
                             self.rearranged_gutter) else c["text_bg"],
                             foreground=c["gutter_fg"] if widget in (self.source_gutter,
                             self.rearranged_gutter) else c["text"],
                             insertbackground=c["text"])
        self.source_text.tag_config("lbl", foreground="#1d4ed8" if name == "light" else "#93c5fd")
        self.source_text.tag_config("op", foreground="#7c3aed" if name == "light" else "#c4b5fd")
        self.source_text.tag_config("num", foreground="#0f766e" if name == "light" else "#5eead4")
        self.source_text.tag_config("str", foreground="#15803d" if name == "light" else "#86efac")
        self.source_text.tag_config("cmt", foreground="#94a3b8" if name == "light" else "#64748b")
        if self.assembler is not None:
            self._highlight_source()


def main() -> None:
    root = tk.Tk()
    AssemblerGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
