"""One-pass assembler for the modified SIC/XE machine.

Usage:
    python assembler.py samples/TESTFW.txt --student student --outdir output
"""

from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass, field
from typing import Optional

from opcodes import (
    OPCODES, REGISTERS, FORMAT5_REGISTERS,
    FORMAT2_ONE_REG, FORMAT2_SHIFT, FORMAT2_SVC,
)
from rearrange import (
    Statement, RearrangementReport, Layout,
    parse_source, rearrange, compute_layout, instruction_info,
    parse_hex, is_decimal, is_bare_hex, parse_byte_operand, parse_literal,
    literal_operand, fmt_size, data_size, statement_size,
)

MASK_F4 = 0x01F
MASK_F6 = 0x00F
MASK_WORD = 0x03F
MAX_T = 30


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------

def encode_f1(op: int) -> bytes:
    return bytes([op & 0xFF])


def encode_f2(op: int, r1: int, r2: int = 0) -> bytes:
    return bytes([op & 0xFF, ((r1 & 0xF) << 4) | (r2 & 0xF)])


def encode_f3(op: int, n: int, i: int, x: int, b: int, p: int, e: int, disp: int) -> bytes:
    b1 = (op & 0xFC) | ((n & 1) << 1) | (i & 1)
    b2 = ((x & 1) << 7) | ((b & 1) << 6) | ((p & 1) << 5) | ((e & 1) << 4) | ((disp >> 8) & 0xF)
    return bytes([b1, b2, disp & 0xFF])


def encode_f4(op: int, n: int, i: int, x: int, b: int, p: int, e: int, addr: int) -> bytes:
    b1 = (op & 0xFC) | ((n & 1) << 1) | (i & 1)
    b2 = ((x & 1) << 7) | ((b & 1) << 6) | ((p & 1) << 5) | ((e & 1) << 4) | ((addr >> 16) & 0xF)
    return bytes([b1, b2, (addr >> 8) & 0xFF, addr & 0xFF])


def encode_f5(op: int, reg: int, constant: int) -> bytes:
    return bytes([op & 0xFF, (reg & 0xF) << 4, constant & 0xFF])


def encode_f6(op: int, addr: int) -> bytes:
    return bytes([op & 0xFC, (addr >> 8) & 0xFF, addr & 0xFF])


# ---------------------------------------------------------------------------
# Table entries
# ---------------------------------------------------------------------------

@dataclass
class Ref:
    stmt: Statement
    addr: int
    fmt: int          # 3, 4, 6, or 0 for WORD
    op: int
    n: int = 1
    i: int = 1
    x: int = 0
    target: str = ""
    is_literal: bool = False


@dataclass
class SymbolEntry:
    name: str
    address: Optional[int] = None
    defined: bool = False
    def_line: Optional[int] = None
    refs: list[Ref] = field(default_factory=list)


@dataclass
class LiteralEntry:
    text: str
    data: bytes
    size: int
    address: Optional[int] = None
    placed: bool = False
    valid: bool = True
    refs: list[Ref] = field(default_factory=list)


@dataclass
class TRecord:
    start: int
    data: bytes
    mask: int

    def obj_str(self) -> str:
        return f"T{self.start:06X}{len(self.data):02X}{self.mask:03X}{self.data.hex().upper()}"

    def trace_str(self) -> str:
        return (f"T {self.start:06X} {len(self.data):02X} {self.mask:03X} "
                f"{self.data.hex().upper()}")


# ---------------------------------------------------------------------------
# Assembler
# ---------------------------------------------------------------------------

class Assembler:
    def __init__(self, order: list[Statement], report: list[RearrangementReport],
                 layout: Layout, student: str, source_name: str,
                 trailing_comments: Optional[list[str]] = None):
        self.order = order
        self.report = report
        self.layout = layout
        self.student = student
        self.source_name = source_name
        self.trailing_comments = trailing_comments or []

        self.start_addr = layout.start
        self.loc = layout.start
        self.program_name = ""
        self.first_exec: Optional[int] = None
        self.entry: Optional[int] = None

        self.symtab: dict[str, SymbolEntry] = {}
        self.littab: dict[str, LiteralEntry] = {}
        self.lit_order: list[str] = []

        self.records: list[TRecord] = []
        self.open_start: Optional[int] = None
        self.open_data = bytearray()
        self.open_mask = 0

        self.errors: list[str] = []
        self.trace_blocks: list[list[str]] = []
        self.current: Optional[Statement] = None
        self.end_stmt: Optional[Statement] = None
        self.finalized = False

        self._build_rearranged_text()
        self._update_report_lines()

    # -- setup ------------------------------------------------------------

    def _build_rearranged_text(self) -> None:
        lines: list[str] = []
        for stmt in self.order:
            for comment in stmt.comments:
                lines.append(comment)
            stmt.out_line = len(lines) + 1
            lines.append(stmt.raw)
        lines.extend(self.trailing_comments)
        self.rearranged_text = "\n".join(lines) + ("\n" if lines else "")

    def _update_report_lines(self) -> None:
        by_line = {s.line_no: s for s in self.order}
        for rep in self.report:
            stmt = by_line.get(rep.line_no)
            if stmt is not None:
                rep.out_line = stmt.out_line

    # -- errors -----------------------------------------------------------

    def error(self, stmt: Optional[Statement], message: str) -> None:
        if stmt is None:
            self.errors.append(message)
        else:
            self.errors.append(f"Line {stmt.out_line} (orig {stmt.line_no}): {message}")

    # -- T records --------------------------------------------------------

    def flush_open(self) -> None:
        if self.open_start is not None and self.open_data:
            self.records.append(TRecord(self.open_start, bytes(self.open_data), self.open_mask))
        self.open_start = None
        self.open_data = bytearray()
        self.open_mask = 0

    def append_item(self, addr: int, data: bytes, mask: int = 0) -> None:
        if not data:
            return
        # A long BYTE/literal may be larger than one T record.  It has no
        # relocation mask, so it can be split safely; instructions (at most
        # four bytes) and WORDs are never split.
        if len(data) > MAX_T:
            pos = 0
            while pos < len(data):
                chunk = data[pos:pos + MAX_T]
                self.append_item(addr + pos, chunk, 0)
                pos += len(chunk)
            if mask:
                self.open_mask = mask
                self.flush_open()
            return
        if self.open_start is None or addr != self.open_start + len(self.open_data):
            self.flush_open()
            self.open_start = addr
        # Never split one relocatable item across two T records: the mask is
        # attached to the item, so it must stay in one record.
        if len(self.open_data) + len(data) > MAX_T:
            self.flush_open()
            self.open_start = addr
        self.open_data.extend(data)
        if mask:
            self.open_mask = mask
            self.flush_open()

    # -- symbols and literals --------------------------------------------

    def define_symbol(self, name: str, addr: int, stmt: Statement) -> bool:
        """Define a label.  Returns False when it is a duplicate."""
        entry = self.symtab.get(name)
        if entry is None:
            entry = SymbolEntry(name)
            self.symtab[name] = entry
        if entry.defined:
            self.error(stmt, f"duplicate label {name}")
            return False
        entry.address = addr
        entry.defined = True
        entry.def_line = stmt.out_line
        if entry.refs:
            self.flush_open()
            for ref in entry.refs:
                self.write_correction(ref, addr)
            entry.refs.clear()
        return True

    def add_symbol_ref(self, name: str, ref: Ref) -> None:
        entry = self.symtab.get(name)
        if entry is None:
            entry = SymbolEntry(name)
            self.symtab[name] = entry
        entry.refs.append(ref)

    def get_literal(self, text: str) -> LiteralEntry:
        if text in self.littab:
            return self.littab[text]
        data, size, err = parse_literal(text)
        if err:
            self.error(self.current, err)
        entry = LiteralEntry(text=text, data=data, size=size, valid=(err is None))
        self.littab[text] = entry
        self.lit_order.append(text)
        return entry

    def add_literal_ref(self, text: str, ref: Ref) -> None:
        entry = self.get_literal(text)
        entry.refs.append(ref)

    def write_correction(self, ref: Ref, target: int) -> None:
        if ref.fmt == 3:
            if ref.n == 0:          # immediate #value: the value is absolute
                if not 0 <= target <= 0xFFF:
                    self.error(ref.stmt,
                               f"immediate value {target:X} does not fit in 12 bits; "
                               "no correction")
                    return
                data = encode_f3(ref.op, ref.n, ref.i, ref.x, 0, 0, 0, target)
            else:
                disp = target - (ref.addr + 3)
                if not -2048 <= disp <= 2047:
                    self.error(ref.stmt,
                               f"format 3 displacement out of range ({disp}); no correction")
                    return
                data = encode_f3(ref.op, ref.n, ref.i, ref.x, 0, 1, 0, disp & 0xFFF)
            mask = 0
        elif ref.fmt == 4:
            if target > 0xFFFFF:
                self.error(ref.stmt, f"format 4 address {target:X} above FFFFF; no correction")
                return
            data = encode_f4(ref.op, ref.n, ref.i, ref.x, 0, 0, 1, target)
            mask = MASK_F4
        elif ref.fmt == 6:
            if target > 0xFFFF:
                self.error(ref.stmt, f"format 6 address {target:X} above FFFF; no correction")
                return
            data = encode_f6(ref.op, target)
            mask = MASK_F6
        else:  # WORD
            if target > 0xFFFFFF:
                self.error(ref.stmt, "WORD address above FFFFFF; no correction")
                return
            data = target.to_bytes(3, "big")
            mask = MASK_WORD
        self.flush_open()
        self.records.append(TRecord(ref.addr, data, mask))

    def place_literals(self) -> None:
        unplaced = [t for t in self.lit_order
                    if not self.littab[t].placed and self.littab[t].valid]
        if not unplaced:
            return
        for text in unplaced:
            lit = self.littab[text]
            lit.address = self.loc
            lit.placed = True
            if lit.data:
                self.append_item(lit.address, lit.data, 0)
            self.loc += lit.size
        self.flush_open()
        for text in unplaced:
            lit = self.littab[text]
            if lit.valid:
                for ref in lit.refs:
                    self.write_correction(ref, lit.address)
            lit.refs.clear()

    # -- statement processing --------------------------------------------

    def process_statement(self, stmt: Statement, addr: int, emit: bool = True) -> bytes:
        op = stmt.opcode
        if op == "START":
            return self.process_start(stmt)
        if op == "END":
            return self.process_end(stmt)
        if op == "LTORG":
            if emit:
                self.place_literals()
            return b""
        if not emit:
            # Duplicate label: the statement is in error and produces no
            # object code, but LOCCTR still advances by its normal size.
            _, _, fmt, _, err = instruction_info(stmt)
            if fmt is not None and not err and self.first_exec is None:
                self.first_exec = addr
            self.flush_open()
            self.loc += statement_size(stmt)
            return b""
        if op in ("RESW", "RESB", "WORD", "BYTE"):
            return self.process_data(stmt, addr)
        return self.process_instruction(stmt, addr)

    def process_start(self, stmt: Statement) -> bytes:
        self.program_name = stmt.label
        value = parse_hex(stmt.operand, self.start_addr)
        if stmt.operand.strip():
            try:
                value = int(stmt.operand.strip(), 16)
            except ValueError:
                self.error(stmt, f"bad START address {stmt.operand!r}")
                value = self.start_addr
        else:
            self.error(stmt, "START has no address; using 0")
        self.start_addr = value
        self.loc = value
        return b""

    def process_end(self, stmt: Statement) -> bytes:
        self.end_stmt = stmt
        self.place_literals()
        self.flush_open()

        for name, entry in self.symtab.items():
            if not entry.defined:
                refs = ", ".join(str(r.stmt.out_line) for r in entry.refs) or "-"
                self.error(stmt, f"undefined symbol {name} (referenced on line(s) {refs})")

        operand = stmt.operand.strip()
        if not operand:
            self.entry = self.first_exec if self.first_exec is not None else 0
        elif is_decimal(operand) or is_bare_hex(operand):
            self.entry = int(operand, 10) if is_decimal(operand) else int(operand, 16)
            if not 0 <= self.entry <= 0xFFFFFF:
                self.error(stmt, f"bad END address {operand!r}")
                self.entry = 0
        elif operand.upper() in self.symtab and self.symtab[operand.upper()].defined:
            self.entry = self.symtab[operand.upper()].address
        else:
            self.error(stmt, f"undefined entry point {operand}")
            self.entry = 0

        self.finalized = True
        return b""

    def process_data(self, stmt: Statement, addr: int) -> bytes:
        op = stmt.opcode
        if op in ("RESW", "RESB"):
            if not is_decimal(stmt.operand):
                self.error(stmt, f"bad {op} operand {stmt.operand!r}")
                # R8: an error statement still advances LOCCTR by the size
                # it would have had, so later addresses are not affected.
                self.loc += data_size(stmt)
                return b""
            count = int(stmt.operand)
            if count < 0:
                self.error(stmt, f"{op} count must be non-negative")
                self.loc += data_size(stmt)
                return b""
            size = data_size(stmt)
            self.flush_open()
            self.loc += size
            return b""

        if op == "WORD":
            data, ok = self.word_data(stmt, addr)
            if not ok:
                self.loc += 3
                return b""
            self.append_item(addr, data, MASK_WORD if self._word_reloc else 0)
            self.loc += 3
            return data

        if op == "BYTE":
            data, size, err = parse_byte_operand(stmt.operand)
            if err:
                self.error(stmt, err)
                self.loc += size
                return b""
            self.append_item(addr, data, 0)
            self.loc += len(data)
            return data
        return b""

    def word_data(self, stmt: Statement, addr: int) -> tuple[bytes, bool]:
        self._word_reloc = False
        operand = stmt.operand.strip()
        if is_decimal(operand) or is_bare_hex(operand):
            value = int(operand, 10) if is_decimal(operand) else int(operand, 16)
            if not 0 <= value <= 0xFFFFFF:
                self.error(stmt, f"WORD operand {operand!r} outside 0..FFFFFF")
                return b"", False
            return value.to_bytes(3, "big"), True

        text = literal_operand(operand)
        if text is not None:
            lit = self.get_literal(text)
            if not lit.valid:
                return b"", False
            if lit.placed:
                target = int(lit.address or 0)
                if target > 0xFFFFFF:
                    self.error(stmt, f"WORD address {target:X} above FFFFFF")
                    return b"", False
                self._word_reloc = True
                return target.to_bytes(3, "big"), True
            self.add_literal_ref(text, Ref(stmt=stmt, addr=addr, fmt=0, op=0,
                                           target=text, is_literal=True))
            return b"\x00\x00\x00", True

        token = operand.lstrip("#@").strip().upper()
        if not token or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", token):
            self.error(stmt, f"bad WORD operand {operand!r}")
            return b"", False

        entry = self.symtab.get(token)
        if entry is not None and entry.defined:
            target = int(entry.address or 0)
            if target > 0xFFFFFF:
                self.error(stmt, f"WORD address {target:X} above FFFFFF")
                return b"", False
            self._word_reloc = True
            return target.to_bytes(3, "big"), True
        self.add_symbol_ref(token, Ref(stmt=stmt, addr=addr, fmt=0, op=0, target=token))
        return b"\x00\x00\x00", True

    def process_instruction(self, stmt: Statement, addr: int) -> bytes:
        mnemonic, opcode, fmt, prefix, err = instruction_info(stmt)
        if err:
            self.error(stmt, err)
            self.loc += fmt_size(fmt) if fmt else 3
            return b""

        if fmt is not None and self.first_exec is None:
            self.first_exec = addr

        if fmt == 1:
            if stmt.operand.strip():
                self.error(stmt, f"{mnemonic} takes no operand")
                self.loc += 1
                return b""
            data = encode_f1(opcode)
            self.append_item(addr, data, 0)
            self.loc += 1
            return data

        if fmt == 2:
            data = self.encode_format2(stmt, mnemonic, opcode)
            if data is None:
                self.loc += 2
                return b""
            self.append_item(addr, data, 0)
            self.loc += 2
            return data

        if fmt == 5:
            data = self.encode_format5(stmt, mnemonic, opcode)
            if data is None:
                self.loc += 3
                return b""
            self.append_item(addr, data, 0)
            self.loc += 3
            return data

        # formats 3, 4, 6
        size = fmt_size(fmt)
        if mnemonic == "RSUB":
            if stmt.operand.strip():
                self.error(stmt, "RSUB takes no operand")
                self.loc += size
                return b""
            if fmt == 6:
                self.error(stmt, "RSUB cannot use the & prefix")
                self.loc += size
                return b""
            # RSUB is a format 3/4 instruction.  The project forbids the
            # SIC-compatible n = i = 0 form, so n = i = 1 (4F 00 00).
            if fmt == 4:
                data = encode_f4(opcode, 1, 1, 0, 0, 0, 1, 0)
            else:
                data = encode_f3(opcode, 1, 1, 0, 0, 0, 0, 0)
            self.append_item(addr, data, 0)
            self.loc += size
            return data

        data, mask = self.encode_format3(stmt, addr, mnemonic, opcode, fmt)
        if data is None:
            self.loc += size
            return b""
        self.append_item(addr, data, mask)
        self.loc += size
        return data

    # -- format 2 / 5 -----------------------------------------------------

    def encode_format2(self, stmt: Statement, mnemonic: str, opcode: int) -> Optional[bytes]:
        operand = stmt.operand.strip()
        if mnemonic in FORMAT2_SVC:
            if not is_decimal(operand) or not 0 <= int(operand) <= 15:
                self.error(stmt, f"bad SVC operand {operand!r} (0..15)")
                return None
            return encode_f2(opcode, int(operand), 0)

        parts = [p.strip().upper() for p in operand.split(",") if p.strip()]
        if mnemonic in FORMAT2_ONE_REG:
            if len(parts) != 1 or parts[0] not in REGISTERS:
                self.error(stmt, f"bad {mnemonic} operand {operand!r}")
                return None
            return encode_f2(opcode, REGISTERS[parts[0]], 0)

        if mnemonic in FORMAT2_SHIFT:
            if len(parts) != 2 or parts[0] not in REGISTERS or not is_decimal(parts[1]):
                self.error(stmt, f"bad {mnemonic} operand {operand!r}")
                return None
            n = int(parts[1])
            if not 1 <= n <= 16:
                self.error(stmt, f"{mnemonic} shift count must be 1..16")
                return None
            return encode_f2(opcode, REGISTERS[parts[0]], (n - 1) & 0xF)

        if len(parts) != 2 or parts[0] not in REGISTERS or parts[1] not in REGISTERS:
            self.error(stmt, f"bad {mnemonic} operand {operand!r}")
            return None
        return encode_f2(opcode, REGISTERS[parts[0]], REGISTERS[parts[1]])

    def encode_format5(self, stmt: Statement, mnemonic: str, opcode: int) -> Optional[bytes]:
        parts = [p.strip().upper() for p in stmt.operand.split(",") if p.strip()]
        if len(parts) != 2:
            self.error(stmt, f"bad {mnemonic} operand {stmt.operand!r}")
            return None
        reg, const = parts
        if reg not in FORMAT5_REGISTERS:
            self.error(stmt, f"bad {mnemonic} register {reg!r}")
            return None
        if not is_decimal(const) or not 0 <= int(const) <= 255:
            self.error(stmt, f"{mnemonic} constant must be 0..255")
            return None
        return encode_f5(opcode, REGISTERS[reg], int(const))

    # -- formats 3 / 4 / 6 ------------------------------------------------

    def encode_format3(self, stmt: Statement, addr: int, mnemonic: str,
                       opcode: int, fmt: int) -> tuple[Optional[bytes], int]:
        operand = stmt.operand.strip()
        if not operand:
            self.error(stmt, f"{mnemonic} needs an operand")
            return None, 0

        indexed = False
        if operand.upper().endswith(",X"):
            indexed = True
            operand = operand[:-2].strip()
        mode = "simple"
        if operand.startswith("#"):
            mode = "immediate"
            operand = operand[1:].strip()
        elif operand.startswith("@"):
            mode = "indirect"
            operand = operand[1:].strip()

        if fmt == 6 and (indexed or mode != "simple"):
            self.error(stmt, "format 6 does not allow ,X, # or @")
            return None, 0

        n = 0 if mode == "immediate" else 1
        i = 0 if mode == "indirect" else 1
        x = 1 if indexed else 0

        if not operand:
            self.error(stmt, "missing operand")
            return None, 0

        # Numeric constant: not PC-relative.  Digit-only operands and operands
        # starting with a digit are hex; an immediate #n with only digits is
        # decimal (see README for the full numeric-operand rules).
        if is_decimal(operand) or is_bare_hex(operand):
            value = (int(operand, 10) if mode == "immediate" and is_decimal(operand)
                     else int(operand, 16))
            if fmt == 3:
                if not 0 <= value <= 4095:
                    self.error(stmt, f"constant {value} does not fit in 12 bits")
                    return None, 0
                return encode_f3(opcode, n, i, x, 0, 0, 0, value), 0
            if fmt == 4:
                if not 0 <= value <= 0xFFFFF:
                    self.error(stmt, f"address {value:X} does not fit in 20 bits")
                    return None, 0
                return encode_f4(opcode, n, i, x, 0, 0, 1, value), 0
            if not 0 <= value <= 0xFFFF:
                self.error(stmt, f"address {value:X} above FFFF")
                return None, 0
            return encode_f6(opcode, value), 0

        literal = literal_operand(operand)
        if literal is not None:
            lit = self.get_literal(literal)
            if not lit.valid:
                return None, 0
            if not lit.placed:
                data = self._dummy(fmt, opcode, n, i, x)
                self.add_literal_ref(literal, Ref(stmt=stmt, addr=addr, fmt=fmt, op=opcode,
                                                  n=n, i=i, x=x, target=literal,
                                                  is_literal=True))
                return data, 0
            target = int(lit.address or 0)
            return self._encode_resolved(fmt, opcode, n, i, x, addr, target, stmt)

        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", operand):
            self.error(stmt, f"bad or unsupported operand {operand!r}")
            return None, 0

        operand = operand.upper()
        entry = self.symtab.get(operand)
        if entry is not None and entry.defined:
            target = int(entry.address or 0)
            return self._encode_resolved(fmt, opcode, n, i, x, addr, target, stmt)

        data = self._dummy(fmt, opcode, n, i, x)
        self.add_symbol_ref(operand, Ref(stmt=stmt, addr=addr, fmt=fmt, op=opcode,
                                         n=n, i=i, x=x, target=operand))
        return data, 0

    def _dummy(self, fmt: int, opcode: int, n: int, i: int, x: int) -> bytes:
        if fmt == 3:
            return encode_f3(opcode, n, i, x, 0, 1, 0, 0)
        if fmt == 4:
            return encode_f4(opcode, n, i, x, 0, 0, 1, 0)
        return encode_f6(opcode, 0)

    def _encode_resolved(self, fmt: int, opcode: int, n: int, i: int, x: int,
                         addr: int, target: int, stmt: Statement) -> tuple[Optional[bytes], int]:
        if fmt == 3:
            if n == 0:              # immediate #value: the value is absolute
                if not 0 <= target <= 0xFFF:
                    self.error(stmt, f"immediate value {target:X} does not fit in 12 bits")
                    return None, 0
                return encode_f3(opcode, n, i, x, 0, 0, 0, target), 0
            disp = target - (addr + 3)
            if not -2048 <= disp <= 2047:
                self.error(stmt, f"format 3 displacement out of range ({disp})")
                return None, 0
            return encode_f3(opcode, n, i, x, 0, 1, 0, disp & 0xFFF), 0
        if fmt == 4:
            if target > 0xFFFFF:
                self.error(stmt, f"format 4 address {target:X} above FFFFF")
                return None, 0
            return encode_f4(opcode, n, i, x, 0, 0, 1, target), MASK_F4
        if target > 0xFFFF:
            self.error(stmt, f"format 6 address {target:X} above FFFF")
            return None, 0
        return encode_f6(opcode, target), MASK_F6

    # -- trace ------------------------------------------------------------

    def format_symtab(self) -> list[str]:
        if not self.symtab:
            return ["    (empty)"]
        lines = ["    NAME      ADDR    STATUS      PENDING REFS"]
        for name in sorted(self.symtab):
            e = self.symtab[name]
            addr = f"{e.address:06X}" if e.address is not None else "------"
            status = "defined" if e.defined else "undefined"
            refs = ", ".join(str(r.stmt.out_line) for r in e.refs) or "-"
            lines.append(f"    {name:<8}  {addr}  {status:<10}  {refs}")
        return lines

    def format_littab(self) -> list[str]:
        if not self.littab:
            return ["    (empty)"]
        lines = ["    TEXT          LEN  ADDR    STATUS       REFS"]
        for text in self.lit_order:
            lit = self.littab[text]
            addr = f"{lit.address:06X}" if lit.address is not None else "------"
            status = "placed" if lit.placed else "not placed"
            refs = ", ".join(str(r.stmt.out_line) for r in lit.refs) or "-"
            lines.append(f"    {text:<12}  {lit.size:<3}  {addr}  {status:<11}  {refs}")
        return lines

    def format_records(self, final: bool = False) -> list[str]:
        name = self.program_name[:6]
        length = (self.loc - self.start_addr) if final else 0
        lines = [f"    H {name:<6} {self.start_addr:06X} {length:06X}"]
        for rec in self.records:
            lines.append("    " + rec.trace_str())
        if self.open_start is not None and self.open_data:
            rec = TRecord(self.open_start, bytes(self.open_data), self.open_mask)
            lines.append("    " + rec.trace_str() + "  [open]")
        if final and self.entry is not None:
            lines.append(f"    E {self.entry:06X}")
        return lines

    def make_trace_block(self, stmt: Statement, addr: int, new_loc: int,
                         code: bytes, final: bool = False) -> list[str]:
        lines = ["-" * 78]
        lines.append(f"Line {stmt.out_line} (orig {stmt.line_no})   "
                     f"LOCCTR {addr:06X} -> {new_loc:06X}")
        lines.append(f"  {stmt.raw.rstrip()}")
        if code:
            lines.append("  Object code: " + " ".join(f"{b:02X}" for b in code))
        elif stmt.opcode in ("RESW", "RESB"):
            lines.append(f"  Object code: (reserved {data_size(stmt)} bytes)")
        else:
            lines.append("  Object code: (none)")
        lines.append("  SYMTAB:")
        lines.extend(self.format_symtab())
        lines.append("  LITTAB:")
        lines.extend(self.format_littab())
        lines.append("  H/T RECORDS:")
        lines.extend(self.format_records(final))
        return lines

    # -- run --------------------------------------------------------------

    def run(self) -> "Assembler":
        if not any(stmt.opcode == "START" for stmt in self.order):
            first = self.order[0] if self.order else None
            self.error(first, "missing START statement")
        for stmt in self.order:
            self.current = stmt
            addr = self.loc
            emit = True
            if stmt.label and stmt.opcode not in ("START", "END"):
                emit = self.define_symbol(stmt.label, addr, stmt)
            code = self.process_statement(stmt, addr, emit)
            if stmt.opcode == "START" and stmt.label:
                # The START label is the program name and is also a defined symbol.
                self.define_symbol(stmt.label, self.start_addr, stmt)
            self.trace_blocks.append(
                self.make_trace_block(stmt, addr, self.loc, code,
                                      final=(stmt.opcode == "END")))
        if not self.program_name.strip():
            # No START line: derive a valid 6-character H-record name from
            # the source file name instead of leaving the name field blank.
            stem = os.path.splitext(os.path.basename(self.source_name or ""))[0]
            self.program_name = (re.sub(r"[^A-Za-z0-9]", "", stem).upper()[:6]
                                 or "PROGRAM")
        if not self.finalized:
            self.finalize()
        self.build_outputs()
        return self

    def finalize(self) -> None:
        """Fallback when the source has no END statement."""
        self.place_literals()
        self.flush_open()
        self.entry = self.first_exec if self.first_exec is not None else 0
        self.finalized = True

    def build_outputs(self) -> None:
        length = max(0, self.loc - self.start_addr)
        name = self.program_name[:6]
        obj = [f"H{name:<6}{self.start_addr:06X}{length:06X}"]
        for rec in self.records:
            obj.append(rec.obj_str())
        obj.append(f"E{int(self.entry or 0):06X}")
        self.obj_text = "\n".join(obj) + "\n"

        trace: list[str] = []
        trace.append("=" * 78)
        trace.append("SIC/XE ONE-PASS ASSEMBLER - TRACE")
        trace.append(f"Program : {self.program_name or '(unnamed)'}")
        trace.append(f"Source  : {self.source_name}")
        trace.append(f"Student : {self.student}")
        trace.append("=" * 78)
        trace.append("REARRANGEMENT REPORT")
        if not self.report:
            trace.append("  (no variable definitions)")
        else:
            for rep in self.report:
                state = "moved" if rep.moved else "not moved"
                extra = "" if rep.moved else f"  ({rep.reason})"
                trace.append(f"  {rep.label:<8} {rep.opcode:<6} orig line {rep.line_no:<3} "
                             f"-> line {rep.out_line:<3} {state}{extra}")
        trace.append("")
        for block in self.trace_blocks:
            trace.extend(block)
        trace.append("")
        trace.append("ERRORS")
        if self.errors:
            for err in self.errors:
                trace.append("  " + err)
        else:
            trace.append("  (none)")
        trace.append("")
        self.trace_text = "\n".join(trace) + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "student"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="SIC/XE one-pass assembler")
    parser.add_argument("source", help="source file (e.g. samples/TESTFW.txt)")
    parser.add_argument("--student", default="student", help="student name/ID for output files")
    parser.add_argument("--outdir", default=None, help="output directory (default: source directory)")
    args = parser.parse_args(argv)

    with open(args.source, "r", encoding="utf-8", errors="replace") as fh:
        source_text = fh.read()

    statements, trailing = parse_source(source_text)
    if not statements:
        print("No statements found.")
        return 1

    order, report, _orig, final_layout = rearrange(statements)
    asm = Assembler(order, report, final_layout, args.student,
                    os.path.basename(args.source), trailing)
    asm.run()

    program = asm.program_name.strip() or os.path.splitext(os.path.basename(args.source))[0]
    student = safe_name(args.student)
    outdir = args.outdir or os.path.dirname(os.path.abspath(args.source)) or "."
    os.makedirs(outdir, exist_ok=True)

    base = f"{safe_name(program)}_{student}"
    obj_path = os.path.join(outdir, base + "_obj.txt")
    trace_path = os.path.join(outdir, base + "_trace.txt")
    rearranged_path = os.path.join(outdir, base + "_rearranged.txt")

    with open(obj_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(asm.obj_text)
    with open(trace_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(asm.trace_text)
    with open(rearranged_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(asm.rearranged_text)

    print(f"Object file      : {obj_path}")
    print(f"Trace file       : {trace_path}")
    print(f"Rearranged source: {rearranged_path}")
    print()
    if asm.errors:
        print(f"{len(asm.errors)} error(s):")
        for err in asm.errors:
            print("  " + err)
        return 1
    print("No errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
