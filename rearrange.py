"""Parsing and R1 source-rearrangement for the SIC/XE one-pass assembler."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from opcodes import OPCODES, DIRECTIVES, UNSUPPORTED_DIRECTIVES


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass(eq=False)
class Statement:
    index: int                    # position in the original file (0 based)
    line_no: int                  # 1-based original line number
    raw: str                      # original text (used for the rearranged file)
    label: str
    opcode: str
    operand: str
    comments: list[str] = field(default_factory=list)  # comment lines above it
    out_line: int = 0             # line number in the rearranged file


@dataclass
class RearrangementReport:
    label: str
    opcode: str
    line_no: int
    moved: bool
    reason: str
    out_line: int = 0


@dataclass
class Layout:
    addr: dict[int, int]          # id(statement) -> address
    lit_addrs: dict[str, int]     # literal text -> address
    first_exec: Optional[int]
    final_loc: int
    start: int


# ---------------------------------------------------------------------------
# Low-level parsing helpers
# ---------------------------------------------------------------------------

def strip_inline_comment(line: str) -> str:
    """Remove a trailing '. comment' / '; comment' that is outside quotes."""
    out: list[str] = []
    quote: Optional[str] = None
    for i, ch in enumerate(line):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch in ".;" and i > 0 and line[i - 1].isspace():
            break
        else:
            out.append(ch)
    return "".join(out)


def _looks_like_opcode(text: str) -> bool:
    token = text.lstrip("+&").upper()
    return token in OPCODES or token in DIRECTIVES or token in UNSUPPORTED_DIRECTIVES


def split_fields(line: str) -> tuple[str, str, str]:
    """Split a source line into label / opcode / operand.

    The course layout is fixed columns (1-8 label, 9-16 opcode, 17+ operand),
    but a whitespace fallback keeps hand-written test files usable.
    """
    label = line[:8].strip()
    opcode = line[8:16].strip()
    operand = line[16:].strip()
    if opcode and _looks_like_opcode(opcode):
        return label, opcode, operand

    # Fixed-column line with no label: trust columns 9-16 even when the
    # mnemonic is unknown, so that the error names the real opcode.  If the
    # field contains a space it is probably a free-format line whose operand
    # happens to start before column 17, so fall through to tokenisation.
    if not label and opcode and " " not in opcode:
        return "", opcode, operand

    parts = line.split()
    if not parts:
        return "", "", ""
    if _looks_like_opcode(parts[0]):
        return "", parts[0], " ".join(parts[1:])
    if len(parts) >= 2:
        return parts[0], parts[1], " ".join(parts[2:])
    return parts[0], "", ""


def parse_source(text: str) -> tuple[list[Statement], list[str]]:
    """Parse a source file into statements (comments are attached to statements)."""
    statements: list[Statement] = []
    pending_comments: list[str] = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.expandtabs(8)
        if not line.strip():
            continue
        if line.lstrip().startswith("."):
            pending_comments.append(raw.rstrip())
            continue

        clean = strip_inline_comment(line).rstrip()
        label, opcode, operand = split_fields(clean)
        stmt = Statement(
            index=len(statements),
            line_no=line_no,
            raw=raw.rstrip(),
            label=label,
            opcode=opcode.upper(),
            operand=operand,
            comments=pending_comments,
        )
        stmt.label = stmt.label.upper()  # SIC/XE labels are case-insensitive
        pending_comments = []
        if stmt.opcode or stmt.label:
            statements.append(stmt)
    return statements, pending_comments


def parse_hex(text: str, default: int = 0) -> int:
    text = text.strip()
    if not text:
        return default
    try:
        return int(text, 16)
    except ValueError:
        return default


def is_decimal(text: str) -> bool:
    return bool(re.fullmatch(r"[+-]?\d+", text.strip()))


def is_bare_hex(text: str) -> bool:
    """Hex digits that start with a digit, e.g. 0A or 1F.

    Starting with a digit keeps symbolic names such as ADD or FACE unambiguous.
    """
    t = text.strip()
    return bool(t) and t[0] in "0123456789" and bool(re.fullmatch(r"[0-9A-Fa-f]+", t))


def parse_byte_operand(text: str) -> tuple[bytes, int, Optional[str]]:
    """Parse C'...' / X'...' (used by BYTE and by literals without '=')."""
    text = text.strip()
    m = re.fullmatch(r"([CcXx])'(.*)'", text, re.DOTALL)
    if not m:
        return b"", 0, f"bad operand: {text!r}"
    kind, body = m.group(1).upper(), m.group(2)
    if kind == "C":
        data = body.encode("latin-1", "replace")
        return data, len(data), None

    digits = re.sub(r"\s+", "", body)
    if len(digits) % 2 != 0:
        size = (len(digits) + 1) // 2
        return b"", size, f"odd number of hex digits in X'{body}'"
    try:
        data = bytes.fromhex(digits)
    except ValueError:
        return b"", (len(digits) + 1) // 2, f"bad hex constant X'{body}'"
    return data, len(data), None


def parse_literal(text: str) -> tuple[bytes, int, Optional[str]]:
    text = text.strip()
    if not text.startswith("="):
        return b"", 0, f"bad literal: {text!r}"
    return parse_byte_operand(text[1:])


def literal_operand(operand: str) -> Optional[str]:
    """Return the literal text (e.g. '=X\\'01\\'') if the operand is a literal."""
    token = operand.strip()
    if token.upper().endswith(",X"):
        token = token[:-2].strip()
    if token.startswith(("#", "@")):
        token = token[1:].strip()
    if token.startswith("="):
        return token
    return None


def instruction_info(stmt: Statement):
    """Return (mnemonic, opcode, format, prefix, error)."""
    op = stmt.opcode.strip()
    prefix = ""
    if op.startswith("&"):
        prefix, op = "&", op[1:]
    elif op.startswith("+"):
        prefix, op = "+", op[1:]
    op = op.upper()

    if op in UNSUPPORTED_DIRECTIVES:
        return op, None, None, prefix, f"unsupported directive {op}"
    if op in DIRECTIVES:
        if prefix:
            return op, None, None, prefix, f"prefix {prefix} is not allowed on a directive"
        return op, None, None, prefix, None

    info = OPCODES.get(op)
    if info is None:
        return op, None, None, prefix, f"unknown instruction {op}"

    opcode, base_format = info
    if prefix == "&":
        if base_format != 3:
            return op, opcode, base_format, prefix, \
                "prefix & is only legal on format 3/4 instructions"
        return op, opcode, 6, prefix, None
    if prefix == "+":
        if base_format != 3:
            return op, opcode, base_format, prefix, \
                "prefix + is only legal on format 3/4 instructions"
        return op, opcode, 4, prefix, None
    return op, opcode, base_format, prefix, None


def fmt_size(fmt: int) -> int:
    return {1: 1, 2: 2, 3: 3, 4: 4, 5: 3, 6: 3}[fmt]


def data_size(stmt: Statement) -> int:
    op = stmt.opcode
    if op == "RESW":
        if not is_decimal(stmt.operand):
            return 3
        count = int(stmt.operand)
        return 3 * count if count >= 0 else 3
    if op == "RESB":
        if not is_decimal(stmt.operand):
            return 1
        count = int(stmt.operand)
        return count if count >= 0 else 1
    if op == "WORD":
        return 3
    if op == "BYTE":
        _, size, _ = parse_byte_operand(stmt.operand)
        return size
    return 0


def statement_size(stmt: Statement) -> int:
    if stmt.opcode in ("START", "END", "LTORG"):
        return 0
    if stmt.opcode in ("RESW", "RESB", "WORD", "BYTE"):
        return data_size(stmt)
    _, _, fmt, _, _err = instruction_info(stmt)
    if fmt is None:
        return 3
    return fmt_size(fmt)


# ---------------------------------------------------------------------------
# Layout (used by R1 and by the trace)
# ---------------------------------------------------------------------------

def _collect_literals(statements: list[Statement]) -> dict[str, int]:
    """Literal text -> size, in order of first use."""
    seen: dict[str, int] = {}
    for stmt in statements:
        # WORD can hold a literal; the other directives cannot.
        if stmt.opcode in ("START", "END", "LTORG", "RESW", "RESB", "BYTE"):
            continue
        text = literal_operand(stmt.operand)
        if text is not None and text not in seen:
            _, size, _ = parse_literal(text)
            seen[text] = size
    return seen


def compute_layout(statements: list[Statement]) -> Layout:
    """Assign addresses, placing literal pools at LTORG and END.

    Invalid statements are given the size they would have had; errors are
    reported later by the assembler, not here.
    """
    start = 0
    for stmt in statements:
        if stmt.opcode == "START":
            start = parse_hex(stmt.operand)
            break

    loc = start
    addr: dict[int, int] = {}
    lit_addrs: dict[str, int] = {}
    lit_order = _collect_literals(statements)
    first_exec: Optional[int] = None

    for stmt in statements:
        addr[id(stmt)] = loc
        if stmt.opcode == "START":
            loc = parse_hex(stmt.operand)
        elif stmt.opcode == "LTORG":
            for text, size in lit_order.items():
                if text not in lit_addrs:
                    lit_addrs[text] = loc
                    loc += size
        elif stmt.opcode == "END":
            for text, size in lit_order.items():
                if text not in lit_addrs:
                    lit_addrs[text] = loc
                    loc += size
            break
        else:
            _, _, fmt, _, err = instruction_info(stmt)
            if stmt.opcode not in DIRECTIVES and fmt is not None and not err:
                if first_exec is None:
                    first_exec = loc
            loc += statement_size(stmt)

    return Layout(addr=addr, lit_addrs=lit_addrs, first_exec=first_exec,
                  final_loc=loc, start=start)


# ---------------------------------------------------------------------------
# R1: source rearrangement
# ---------------------------------------------------------------------------

def is_variable(stmt: Statement) -> bool:
    """A labeled data definition (a 'variable' in the project statement)."""
    if not stmt.label:
        return False
    if stmt.opcode in ("RESW", "RESB", "BYTE"):
        return True
    return stmt.opcode == "WORD" and is_decimal(stmt.operand)


def is_move_candidate(stmt: Statement) -> bool:
    if not is_variable(stmt):
        return False
    # A WORD whose operand is a label is a variable definition but must not move.
    if stmt.opcode == "WORD" and not is_decimal(stmt.operand):
        return False
    return True


def _f3_references(statements: list[Statement], name: str) -> list[Statement]:
    """Format 3 instructions that refer to symbol `name`."""
    refs: list[Statement] = []
    for stmt in statements:
        mnemonic, _, fmt, prefix, err = instruction_info(stmt)
        if err or fmt != 3:
            continue
        token = stmt.operand.strip()
        if token.upper().endswith(",X"):
            token = token[:-2].strip()
        if token.startswith(("#", "@")):
            token = token[1:].strip()
        token = token.strip()
        if (token and not token.startswith("=") and not is_decimal(token)
                and not is_bare_hex(token) and token.upper() == name):
            refs.append(stmt)
    return refs


def _in_range(disp: int) -> bool:
    return -2048 <= disp <= 2047


def build_order(statements: list[Statement], moved_ids: set[int]) -> list[Statement]:
    start = next((s for s in statements if s.opcode == "START"), None)
    end = next((s for s in statements if s.opcode == "END"), None)
    moved = [s for s in statements if id(s) in moved_ids]
    rest = [s for s in statements
            if s is not start and s is not end and id(s) not in moved_ids]
    order: list[Statement] = []
    if start is not None:
        order.append(start)
    order.extend(moved)
    order.extend(rest)
    if end is not None:
        order.append(end)
    return order


def rearrange(statements: list[Statement]) -> tuple[list[Statement], list[RearrangementReport], Layout, Layout]:
    """Apply R1 and return (order, report, original_layout, final_layout)."""
    original_order = build_order(statements, set())
    original = compute_layout(original_order)

    # R1 anchors moved variables just after START.  Without a START line
    # there is no such anchor, so keep the source order unchanged.
    has_start = any(s.opcode == "START" for s in statements)
    candidates = [s for s in statements if is_move_candidate(s)] if has_start else []
    moved: set[Statement] = set(candidates)
    prevented: dict[int, tuple[Statement, int]] = {}

    while True:
        order = build_order(statements, {id(s) for s in moved})
        layout = compute_layout(order)
        changed = False
        for var in list(moved):
            for inst in _f3_references(statements, var.label):
                disp0 = original.addr[id(var)] - (original.addr[id(inst)] + 3)
                disp1 = layout.addr[id(var)] - (layout.addr[id(inst)] + 3)
                if _in_range(disp0) and not _in_range(disp1):
                    moved.discard(var)
                    prevented[id(var)] = (inst, disp1)
                    changed = True
                    break
        if not changed:
            break

    final_order = build_order(statements, {id(s) for s in moved})
    final = compute_layout(final_order)

    report: list[RearrangementReport] = []
    for stmt in statements:
        if not is_variable(stmt):
            continue
        if stmt in moved:
            report.append(RearrangementReport(stmt.label, stmt.opcode, stmt.line_no,
                                              True, "moved to just after START"))
        elif stmt.opcode == "WORD" and not is_decimal(stmt.operand):
            report.append(RearrangementReport(stmt.label, stmt.opcode, stmt.line_no,
                                              False, "WORD with a label operand"))
        elif id(stmt) in prevented:
            inst, disp = prevented[id(stmt)]
            report.append(RearrangementReport(
                stmt.label, stmt.opcode, stmt.line_no, False,
                f"would put {inst.opcode} at line {inst.line_no} out of PC-relative "
                f"range (displacement {disp})"))
        else:
            report.append(RearrangementReport(stmt.label, stmt.opcode, stmt.line_no,
                                              False, "kept in place"))
    return final_order, report, original, final
