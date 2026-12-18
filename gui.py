"""Tkinter GUI for the one-pass SIC/XE assembler.
Run with:  python gui.py
"""
from __future__ import annotations
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional
from assembler import Assembler, safe_name
from rearrange import parse_source, rearrange, split_fields, strip_inline_comment
class AssemblerGUI:
    LIGHT = dict(
        bg="#eef3fb", card="#ffffff", text="#1f2937", muted="#64748b", accent="#2563eb",
        header="#1e3a5f", header_fg="#ffffff", border="#cbd5e1",
        text_bg="#ffffff", gutter_bg="#f1f5f9", gutter_fg="#94a3b8",
        field="#ffffff", field_fg="#1f2937",
        tab_bg="#dbeafe", tab_fg="#334155", tab_active="#2563eb",
        tree_bg="#ffffff", tree_head="#e8eef8",
        btn_bg="#ffffff", btn_fg="#1f2937", btn_hover="#e2e8f0",
        badge_bg="#dcfce7", badge_fg="#166534",
        err_bg="#dcfce7", err_fg="#166534",
        value_bg="#eef2f7", value_fg="#0f172a",
        scroll="#cbd5e1", trough="#eef3fb",
        syn_lbl="#1d4ed8", syn_op="#7c3aed", syn_num="#0f766e",
        syn_str="#15803d", syn_cmt="#94a3b8",
    )
    DARK = dict(
        bg="#111820", card="#1b2330", text="#e5e7eb", muted="#94a3b8", accent="#3b82f6",
        header="#0f1b2d", header_fg="#e5e7eb", border="#334155",
        text_bg="#151d28", gutter_bg="#1b2432", gutter_fg="#6b7a90",
        field="#243041", field_fg="#e5e7eb",
        tab_bg="#1b2432", tab_fg="#cbd5e1", tab_active="#2563eb",
        tree_bg="#151d28", tree_head="#1f2a3a",
        btn_bg="#243041", btn_fg="#e5e7eb", btn_hover="#2f3d52",
        badge_bg="#14532d", badge_fg="#bbf7d0",
        err_bg="#14532d", err_fg="#86efac",
        value_bg="#243041", value_fg="#f3f4f6",
        scroll="#3b4a5f", trough="#151d28",
        syn_lbl="#93c5fd", syn_op="#c4b5fd", syn_num="#5eead4",
        syn_str="#86efac", syn_cmt="#64748b",
    )
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("SIC/XE One-Pass Assembler")
        self.root.geometry("1240x800")
        self.root.minsize(960, 600)
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.source_path: Optional[str] = None
        self.assembler: Optional[Assembler] = None
        self.theme = "light"
        self._build_ui()
        self._apply_theme("light")
        self._load_default_source()
        self.root.bind("<F5>", lambda _event: self.assemble())
    # -- UI construction ---------------------------------------------------
    @staticmethod
    def _card(parent: tk.Widget, title: str) -> ttk.Frame:
        card = ttk.Frame(parent, style="Card.TFrame", padding=(10, 8))
        card.pack(fill="x", pady=(0, 8))
        ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w")
        return card
    def _build_ui(self) -> None:
        header = ttk.Frame(self.root, style="Header.TFrame", padding=(12, 8))
        header.pack(fill="x")
        ttk.Label(header, text="SIC/XE One-Pass Assembler",
                  style="Title.TLabel").pack(side="left", padx=(0, 18))
        for text, style, command in (
            ("Assemble (F5)", "Primary.TButton", self.assemble),
            ("Open source…", "Soft.TButton", self.open_source),
            ("Save outputs…", "Soft.TButton", self.save_outputs),
            ("Clear", "Soft.TButton", self.clear),
        ):
            ttk.Button(header, text=text, style=style,
                       command=command).pack(side="left", padx=(0, 8))
        ttk.Frame(header, style="Header.TFrame").pack(side="left", expand=True)
        self.theme_button = ttk.Button(header, text="Dark mode", style="Soft.TButton",
                                       command=self.toggle_theme)
        self.theme_button.pack(side="right")
        self._build_status()
        work = ttk.PanedWindow(self.root, orient="horizontal")
        work.pack(fill="both", expand=True, padx=10, pady=8)
        left, right = ttk.Frame(work), ttk.Frame(work)
        center = ttk.PanedWindow(work, orient="vertical")
        work.add(left, weight=0)
        work.add(center, weight=1)
        work.add(right, weight=0)
        self._build_left(left)
        self._build_center(center)
        self._build_right(right)
    def _build_left(self, parent: ttk.Frame) -> None:
        project = self._card(parent, "PROJECT")
        self.project_file = tk.StringVar(value="(none)")
        ttk.Label(project, textvariable=self.project_file,
                  style="Accent.TLabel").pack(anchor="w", pady=(2, 6))
        ttk.Label(project, text="Student name / ID", style="Card.TLabel").pack(anchor="w")
        self.student_var = tk.StringVar(value="student")
        ttk.Entry(project, textvariable=self.student_var,
                  width=22).pack(fill="x", pady=(3, 0))
        quick = self._card(parent, "QUICK LOAD")
        here = os.path.dirname(os.path.abspath(__file__))
        for text, rel in (
            ("TESTFW — sample", ("samples", "TESTFW.txt")),
            ("ALLFMT — all formats", ("tests", "ALLFMT.txt")),
            ("ERRORS — diagnostics", ("tests", "ERRORS.txt")),
            ("R1_SAFE — safe move", ("tests", "R1_SAFE.txt")),
            ("R1_RANGE — range check", ("tests", "R1_RANGE.txt")),
            ("LONG — long BYTE", ("tests", "LONG.txt")),
        ):
            path = os.path.join(here, *rel)
            ttk.Button(quick, text=text, style="Soft.TButton",
                       command=lambda p=path: self.quick_load(p)).pack(fill="x", pady=2)
    def _build_center(self, parent: ttk.PanedWindow) -> None:
        top, bottom = ttk.Frame(parent), ttk.Frame(parent)
        parent.add(top, weight=3)
        parent.add(bottom, weight=2)
        self.source_book = ttk.Notebook(top)
        self.source_book.pack(fill="both", expand=True, pady=(0, 4))
        self.source_text, self.source_gutter = self._code_tab(
            self.source_book, "Source", editable=True)
        self.rearranged_text, self.rearranged_gutter = self._code_tab(
            self.source_book, "Rearranged", editable=False)
        self.output_book = ttk.Notebook(bottom)
        self.output_book.pack(fill="both", expand=True, pady=(4, 0))
        self.object_text = self._text_tab(self.output_book, "Object")
        self.trace_text = self._text_tab(self.output_book, "Trace")
        self.error_text = self._text_tab(self.output_book, "Errors")
        self.sym_tree = self._tree_tab(
            self.output_book, "SYMTAB",
            [("Name", 140), ("Address", 90), ("Status", 90), ("Refs", 140)])
        self.lit_tree = self._tree_tab(
            self.output_book, "Literals",
            [("Text", 130), ("Len", 50), ("Address", 85), ("Status", 90), ("Refs", 120)])
        self.source_text.bind("<KeyRelease>", self._on_source_change)
    def _build_right(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="ASSEMBLY SUMMARY",
                  style="Heading.TLabel").pack(anchor="w", pady=(0, 8))
        self.error_var = tk.StringVar(value="0")
        self.length_var = tk.StringVar(value="—")
        self.entry_var = tk.StringVar(value="—")
        self.count_var = tk.StringVar(value="0 / 0")
        for title, var, style in (
            ("Errors", self.error_var, "ErrValue.TLabel"),
            ("Program length", self.length_var, "Value.TLabel"),
            ("Entry point", self.entry_var, "Value.TLabel"),
            ("Symbols / Literals", self.count_var, "Value.TLabel"),
        ):
            card = self._card(parent, title)
            ttk.Label(card, textvariable=var, style=style).pack(fill="x", pady=(3, 0))
    def _build_status(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 5))
        bar.pack(side="bottom", fill="x")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(bar, textvariable=self.status_var).pack(side="left")
        self.error_badge = ttk.Label(bar, text="no errors", style="Badge.TLabel")
        self.error_badge.pack(side="left", padx=(10, 0))
        ttk.Frame(bar).pack(side="left", expand=True)
        self.loc_var = tk.StringVar(value="LOCCTR —")
        self.file_var = tk.StringVar(value="no file")
        ttk.Label(bar, textvariable=self.loc_var).pack(side="left", padx=(0, 12))
        ttk.Label(bar, textvariable=self.file_var).pack(side="left")
    def _code_tab(self, book: ttk.Notebook, title: str,
                  editable: bool) -> tuple[tk.Text, tk.Text]:
        frame = ttk.Frame(book)
        book.add(frame, text=title)
        gutter = tk.Text(frame, width=4, wrap="none", highlightthickness=0,
                         font=("Consolas", 11), takefocus=0, state="disabled")
        text = tk.Text(frame, width=40, height=14, wrap="none", undo=editable,
                       font=("Consolas", 11), highlightthickness=0)
        yscroll = ttk.Scrollbar(frame, orient="vertical",
                                command=lambda *a: (text.yview(*a), gutter.yview(*a)))
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(
            yscrollcommand=lambda *a: (yscroll.set(*a), gutter.yview_moveto(a[0])),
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
    def _text_tab(self, book: ttk.Notebook, title: str) -> tk.Text:
        frame = ttk.Frame(book)
        book.add(frame, text=title)
        text = tk.Text(frame, width=40, height=10, wrap="none",
                       font=("Consolas", 10), highlightthickness=0, state="disabled")
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        text.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return text
    def _tree_tab(self, book: ttk.Notebook, title: str,
                  columns: list[tuple[str, int]]) -> ttk.Treeview:
        frame = ttk.Frame(book)
        book.add(frame, text=title)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns],
                            show="headings", height=8)
        for name, width in columns:
            tree.heading(name, text=name,
                         command=lambda c=name, t=tree: self._sort_tree(t, c))
            tree.column(name, width=width, anchor="w")
        tree.pack(fill="both", expand=True)
        return tree
    @staticmethod
    def _sort_tree(tree: ttk.Treeview, column: str) -> None:
        rows = [(tree.set(item, column), item) for item in tree.get_children("")]
        rows.sort(key=lambda pair: pair[0].lower())
        for index, (_value, item) in enumerate(rows):
            tree.move(item, "", index)
    # -- text helpers ------------------------------------------------------
    @staticmethod
    def _set_text(widget: tk.Text, value: str, editable: bool = False) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="normal" if editable else "disabled")
    def _update_gutter(self, widget: tk.Text, gutter: tk.Text) -> None:
        content = widget.get("1.0", "end-1c")
        count = content.count("\n") + 1 if content else 0
        gutter.configure(state="normal")
        gutter.delete("1.0", "end")
        if count:
            gutter.insert("1.0", "\n".join(str(i) for i in range(1, count + 1)))
        gutter.configure(state="disabled")
        gutter.yview_moveto(widget.yview()[0])
    def _on_source_change(self, _event: tk.Event) -> None:
        self._update_gutter(self.source_text, self.source_gutter)
        self._highlight_source()
    def _highlight_source(self) -> None:
        text = self.source_text
        for tag in ("lbl", "op", "num", "str", "cmt"):
            text.tag_remove(tag, "1.0", "end")
        for lineno, line in enumerate(text.get("1.0", "end-1c").splitlines(), 1):
            if not line.strip():
                continue
            if strip_inline_comment(line.expandtabs(8)).lstrip().startswith("."):
                text.tag_add("cmt", f"{lineno}.0", f"{lineno}.end")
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
                    text.tag_add("str", f"{lineno}.{found}",
                                 f"{lineno}.{found + len(match.group(0))}")
            for match in re.finditer(r"#[0-9A-Fa-f]+|\b[0-9A-Fa-f]{2,}\b", operand):
                found = line.find(match.group(0), cursor)
                if found >= 0:
                    text.tag_add("num", f"{lineno}.{found}",
                                 f"{lineno}.{found + len(match.group(0))}")
    # -- actions -----------------------------------------------------------
    def _load_default_source(self) -> None:
        default = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "samples", "TESTFW.txt")
        if os.path.exists(default):
            self._read_file(default)
        else:
            self._set_text(self.source_text, "", editable=True)
    def _read_file(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            messagebox.showerror("Open source", str(exc))
            return
        self.clear()
        self.source_path = path
        self.source_text.configure(state="normal")
        self.source_text.delete("1.0", "end")
        self.source_text.insert("1.0", text)
        name = os.path.basename(path)
        self.root.title(f"SIC/XE One-Pass Assembler — {name}")
        self.project_file.set(name)
        self.file_var.set(name)
        self._update_gutter(self.source_text, self.source_gutter)
        self._highlight_source()
        self.status_var.set(f"Loaded {name}")
        if text.strip():
            self.assemble()
    def quick_load(self, path: str) -> None:
        if not os.path.exists(path):
            messagebox.showerror("Quick load", f"File not found:\n{path}")
            return
        self._read_file(path)
    def open_source(self) -> None:
        path = filedialog.askopenfilename(
            title="Open SIC/XE source",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            self._read_file(path)
    def assemble(self) -> None:
        statements, trailing = parse_source(self.source_text.get("1.0", "end-1c"))
        if not statements:
            messagebox.showwarning("Assemble", "The source contains no statements.")
            return
        try:
            order, report, _original, layout = rearrange(statements)
            asm = Assembler(
                order, report, layout,
                student=self.student_var.get().strip() or "student",
                source_name=os.path.basename(self.source_path) if self.source_path else "source",
                trailing_comments=trailing)
            asm.run()
        except Exception as exc:
            messagebox.showerror("Assembler error", f"{type(exc).__name__}: {exc}")
            return
        self.assembler = asm
        self._set_text(self.rearranged_text, asm.rearranged_text)
        self._update_gutter(self.rearranged_text, self.rearranged_gutter)
        self._set_text(self.object_text, asm.obj_text)
        self._set_text(self.trace_text, asm.trace_text)
        self._set_text(self.error_text,
                       "\n".join(asm.errors) + "\n" if asm.errors else "(no errors)\n")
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
        for tree in (self.sym_tree, self.lit_tree):
            for row in tree.get_children(""):
                tree.delete(row)
        for name in sorted(asm.symtab):
            entry = asm.symtab[name]
            addr = f"{entry.address:06X}" if entry.address is not None else "------"
            refs = ", ".join(str(r.stmt.out_line) for r in entry.refs) or "-"
            status = "defined" if entry.defined else "undefined"
            self.sym_tree.insert("", "end", values=(name, addr, status, refs))
        for text in asm.lit_order:
            lit = asm.littab[text]
            addr = f"{lit.address:06X}" if lit.address is not None else "------"
            refs = ", ".join(str(r.stmt.out_line) for r in lit.refs) or "-"
            status = "placed" if lit.placed else "not placed"
            self.lit_tree.insert("", "end", values=(text, lit.size, addr, status, refs))
    def clear(self) -> None:
        self._set_text(self.source_text, "", editable=True)
        self.source_text.focus_set()
        self._update_gutter(self.source_text, self.source_gutter)
        self._set_text(self.rearranged_text, "")
        self._update_gutter(self.rearranged_text, self.rearranged_gutter)
        for widget in (self.object_text, self.trace_text, self.error_text):
            self._set_text(widget, "")
        for tree in (self.sym_tree, self.lit_tree):
            for row in tree.get_children(""):
                tree.delete(row)
        self.assembler = None
        self.source_path = None
        self.project_file.set("(none)")
        self.file_var.set("no file")
        self.status_var.set("Ready")
        self.error_badge.configure(text="no errors")
        self.error_var.set("0")
        self.length_var.set("—")
        self.entry_var.set("—")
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
        name = safe_name((asm.program_name.strip() or "PROGRAM")[:6])
        student = safe_name(asm.student)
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
        s = self.style
        self.root.configure(bg=c["bg"])
        s.configure("TPanedwindow", background=c["bg"])
        s.configure("TFrame", background=c["bg"])
        s.configure("TLabel", background=c["bg"], foreground=c["text"])
        s.configure("Header.TFrame", background=c["header"])
        s.configure("Title.TLabel", background=c["header"], foreground=c["header_fg"],
                    font=("Segoe UI", 12, "bold"))
        s.configure("Heading.TLabel", background=c["bg"], foreground=c["text"],
                    font=("Segoe UI", 10, "bold"))
        s.configure("Card.TFrame", background=c["card"])
        s.configure("Card.TLabel", background=c["card"], foreground=c["muted"],
                    font=("Segoe UI", 9))
        s.configure("CardTitle.TLabel", background=c["card"], foreground=c["muted"],
                    font=("Segoe UI", 9, "bold"))
        s.configure("Accent.TLabel", background=c["card"], foreground=c["accent"],
                    font=("Segoe UI", 11, "bold"))
        s.configure("TEntry", fieldbackground=c["field"], foreground=c["field_fg"],
                    insertcolor=c["field_fg"], bordercolor=c["border"], padding=4)
        s.configure("TButton", background=c["btn_bg"], foreground=c["btn_fg"], padding=(8, 5))
        s.map("TButton", background=[("active", c["btn_hover"])])
        s.configure("Soft.TButton", background=c["btn_bg"], foreground=c["btn_fg"],
                    padding=(10, 6))
        s.map("Soft.TButton",
              background=[("active", c["btn_hover"]), ("pressed", c["btn_hover"])],
              foreground=[("active", c["btn_fg"]), ("pressed", c["btn_fg"])])
        s.configure("Primary.TButton", background=c["accent"], foreground="#ffffff",
                    font=("Segoe UI", 10, "bold"), padding=(12, 6))
        s.map("Primary.TButton", background=[("active", c["accent"]), ("pressed", c["accent"])],
              foreground=[("active", "#ffffff"), ("pressed", "#ffffff")])
        s.configure("TNotebook", background=c["bg"], borderwidth=0)
        s.configure("TNotebook.Tab", background=c["tab_bg"], foreground=c["tab_fg"],
                    font=("Segoe UI", 10, "bold"), padding=(12, 6))
        s.map("TNotebook.Tab", background=[("selected", c["tab_active"])],
              foreground=[("selected", "#ffffff")])
        s.configure("Treeview", background=c["tree_bg"], fieldbackground=c["tree_bg"],
                    foreground=c["text"], rowheight=23, font=("Consolas", 10))
        s.configure("Treeview.Heading", background=c["tree_head"], foreground=c["text"],
                    font=("Segoe UI", 9, "bold"))
        s.map("Treeview", background=[("selected", c["accent"])],
              foreground=[("selected", "#ffffff")])
        s.configure("Badge.TLabel", background=c["badge_bg"], foreground=c["badge_fg"],
                    font=("Segoe UI", 9, "bold"), padding=(6, 2))
        s.configure("ErrValue.TLabel", background=c["err_bg"], foreground=c["err_fg"],
                    font=("Segoe UI", 16, "bold"), padding=(8, 3))
        s.configure("Value.TLabel", background=c["value_bg"], foreground=c["value_fg"],
                    font=("Segoe UI", 16, "bold"), padding=(8, 3))
        for sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            s.configure(sb, background=c["scroll"], troughcolor=c["trough"],
                        bordercolor=c["trough"], arrowcolor=c["muted"],
                        darkcolor=c["scroll"], lightcolor=c["scroll"])
            s.map(sb, background=[("active", c["accent"]), ("pressed", c["accent"])])
        for widget, bg, fg in (
            (self.source_text, c["text_bg"], c["text"]),
            (self.rearranged_text, c["text_bg"], c["text"]),
            (self.object_text, c["text_bg"], c["text"]),
            (self.trace_text, c["text_bg"], c["text"]),
            (self.error_text, c["text_bg"], c["text"]),
            (self.source_gutter, c["gutter_bg"], c["gutter_fg"]),
            (self.rearranged_gutter, c["gutter_bg"], c["gutter_fg"]),
        ):
            widget.configure(background=bg, foreground=fg, insertbackground=c["text"],
                             selectbackground=c["accent"], selectforeground="#ffffff")
        for tag, key in (("lbl", "syn_lbl"), ("op", "syn_op"), ("num", "syn_num"),
                         ("str", "syn_str"), ("cmt", "syn_cmt")):
            self.source_text.tag_configure(tag, foreground=c[key])
        self.theme_button.configure(text="Light mode" if name == "dark" else "Dark mode")
        if self.assembler is not None:
            self._highlight_source()
def main() -> None:
    root = tk.Tk()
    AssemblerGUI(root)
    root.mainloop()
if __name__ == "__main__":
    main()
