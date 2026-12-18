"""Source parsing and R1 rearrangement for the one-pass SIC/XE assembler."""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import Optional
from opcodes import OPCODES, DIRECTIVES, UNSUPPORTED_DIRECTIVES
@dataclass(eq=False)
class Statement:
    index: int
    line_no: int
    raw: str
    label: str
    opcode: str
    operand: str
    comments: list[str] = field(default_factory=list)
    out_line: int = 0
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
    addr: dict[int, int]
    lit_addrs: dict[str, int]
    first_exec: Optional[int]
    final_loc: int
    start: int
def strip_inline_comment(line: str) -> str:
    """Drop a trailing '. comment' or '; comment' that is outside quotes."""
    out: list[str] = []
    quote: Optional[str] = None
    for i, ch in enumerate(line):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == ";" or (ch == "." and i > 0 and line[i - 1].isspace()):
            break
        else:
            out.append(ch)
    return "".join(out)
def _looks_like_opcode(text: str) -> bool:
    token = text.lstrip("+&").upper()
    return token in OPCODES or token in DIRECTIVES or token in UNSUPPORTED_DIRECTIVES
def split_fields(line: str) -> tuple[str, str, str]:
    """Split a source line into label / opcode / operand."""
    label, opcode, operand = line[:8].strip(), line[8:16].strip(), line[16:].strip()
    if opcode and _looks_like_opcode(opcode):
        return label, opcode, operand
    if not label and opcode and " " not in opcode:
        return "", opcode, operand
    parts = line.split(None, 1)
    if not parts:
        return "", "", ""
    if _looks_like_opcode(parts[0]):
        return "", parts[0], parts[1].strip() if len(parts) > 1 else ""
    rest = parts[1].split(None, 1) if len(parts) > 1 else []
    # Keep the rest verbatim so spaces inside C'...' operands survive.
    return parts[0], (rest[0] if rest else ""), (rest[1].strip() if len(rest) > 1 else "")
def parse_source(text: str) -> tuple[list[Statement], list[str]]:
    """Parse source text; comment lines attach to the following statement."""
    statements: list[Statement] = []
    pending: list[str] = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.expandtabs(8)
        if not line.strip():
            continue
        if line.lstrip().startswith("."):
            pending.append(raw.rstrip())
            continue
        label, opcode, operand = split_fields(strip_inline_comment(line).rstrip())
        stmt = Statement(len(statements), line_no, raw.rstrip(), label.upper(),
                         opcode.upper(), operand, pending)
        pending = []
        if stmt.opcode or stmt.label: statements.append(stmt)
        if stmt.opcode == "END": break
    return statements, pending
def parse_hex(text: str, default: int = 0) -> int:
    t = text.strip()
    if not re.fullmatch(r"[0-9A-Fa-f]+", t): return default
    v = int(t, 16)
    return v if v <= 0xFFFFFF else default
def is_decimal(text: str) -> bool:
    return bool(re.fullmatch(r"[+-]?\d+", text.strip()))
def is_bare_hex(text: str) -> bool:
    t = text.strip()
    return bool(t) and t[0] in "0123456789" and bool(re.fullmatch(r"[0-9A-Fa-f]+", t))
def parse_byte_operand(text: str) -> tuple[bytes, int, Optional[str]]:
    """Parse C'...' / X'...' operands."""
    text = text.strip()
    m = re.fullmatch(r"([CcXx])'(.*)'", text, re.DOTALL)
    if not m:
        return b"", 0, f"bad operand: {text!r}"
    kind, body = m.group(1).upper(), m.group(2)
    if kind == "C":
        if any(ord(ch) > 0xFF for ch in body): return b"", len(body), f"non-Latin-1 character in C'{body}'"
        data = body.encode("latin-1"); return data, len(data), None
    digits = re.sub(r"\s+", "", body)
    size = (len(digits) + 1) // 2
    if len(digits) % 2:
        return b"", size, f"odd number of hex digits in X'{body}'"
    try:
        data = bytes.fromhex(digits)
    except ValueError:
        return b"", size, f"bad hex constant X'{body}'"
    return data, len(data), None
def parse_literal(text: str) -> tuple[bytes, int, Optional[str]]:
    text = text.strip()
    if not text.startswith("="):
        return b"", 0, f"bad literal: {text!r}"
    return parse_byte_operand(text[1:])
def literal_operand(operand: str) -> Optional[str]:
    token = operand.strip()
    if token.upper().endswith(",X"):
        token = token[:-2].strip()
    if token.startswith(("#", "@")):
        token = token[1:].strip()
    return token if token.startswith("=") else None
def instruction_info(stmt: Statement):
    """Return (mnemonic, opcode, format, prefix, error)."""
    op, prefix = stmt.opcode.strip(), ""
    if op[:1] in ("&", "+"):
        prefix, op = op[0], op[1:]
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
    opcode, base = info
    if prefix in ("&", "+"):
        if base != 3:
            return op, opcode, base, prefix, \
                f"prefix {prefix} is only legal on format 3/4 instructions"
        return op, opcode, 6 if prefix == "&" else 4, prefix, None
    return op, opcode, base, prefix, None
_SIZES = {1: 1, 2: 2, 3: 3, 4: 4, 5: 3, 6: 3}
def fmt_size(fmt: int) -> int:
    return _SIZES[fmt]
def data_size(stmt: Statement) -> int:
    op, operand = stmt.opcode, stmt.operand
    if op in ("RESW", "RESB"):
        default = 3 if op == "RESW" else 1
        if not is_decimal(operand):
            return default
        count = int(operand)
        return (count * 3 if op == "RESW" else count) if count >= 0 else default
    if op == "WORD":
        return 3
    if op == "BYTE":
        return parse_byte_operand(operand)[1]
    return 0
def statement_size(stmt: Statement) -> int:
    if stmt.opcode in ("START", "END", "LTORG"):
        return 0
    if stmt.opcode in ("RESW", "RESB", "WORD", "BYTE"):
        return data_size(stmt)
    fmt = instruction_info(stmt)[2]
    return fmt_size(fmt) if fmt is not None else 3
def compute_layout(statements: list[Statement]) -> Layout:
    """Assign addresses, placing literal pools at LTORG and END."""
    start = next((parse_hex(s.operand) for s in statements if s.opcode == "START"), 0)
    loc, addr, lit_addrs, pending = start, {}, {}, []
    first_exec: Optional[int] = None

    def place_literals() -> None:
        nonlocal loc, pending
        for text in pending:
            _data, size, err = parse_literal(text)
            if err is None:
                lit_addrs[text] = loc
                loc += size
        pending = []

    for stmt in statements:
        addr[id(stmt)] = loc
        if stmt.opcode == "START":
            loc = parse_hex(stmt.operand)
        elif stmt.opcode == "LTORG":
            place_literals()
        elif stmt.opcode == "END":
            place_literals()
            break
        else:
            _, _, fmt, _, err = instruction_info(stmt)
            if stmt.opcode not in DIRECTIVES and fmt is not None and not err and first_exec is None:
                first_exec = loc

            # Only statements that actually register literals at assembly time.
            text = literal_operand(stmt.operand) if stmt.opcode == "WORD" or (fmt is not None and not err) else None
            if text is not None and text not in pending and text not in lit_addrs:
                pending.append(text)
            loc += statement_size(stmt)

    return Layout(addr, lit_addrs, first_exec, loc, start)
def is_variable(stmt: Statement) -> bool:
    if not stmt.label:
        return False
    return stmt.opcode in ("RESW", "RESB", "BYTE") or (
        stmt.opcode == "WORD" and is_decimal(stmt.operand))
def is_move_candidate(stmt: Statement) -> bool:
    return is_variable(stmt) and not (
        stmt.opcode == "WORD" and not is_decimal(stmt.operand))
def _f3_references(statements: list[Statement], name: str) -> list[Statement]:
    refs: list[Statement] = []
    for stmt in statements:
        _, _, fmt, _, err = instruction_info(stmt)
        if err or fmt != 3:
            continue
        token = stmt.operand.strip()
        if token.upper().endswith(",X"):
            token = token[:-2].strip()
        if token.startswith("#"): continue
        if token.startswith("@"): token = token[1:].strip()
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
    return ([start] if start else []) + moved + rest + ([end] if end else [])
def rearrange(statements: list[Statement]):
    """Apply R1; return (order, report, original_layout, final_layout)."""
    original = compute_layout(build_order(statements, set()))
    has_start = any(s.opcode == "START" for s in statements)
    moved: set[Statement] = set(
        s for s in statements if is_move_candidate(s)) if has_start else set()
    prevented: dict[int, tuple[Statement, int]] = {}
    while True:
        layout = compute_layout(build_order(statements, {id(s) for s in moved}))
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
    order = build_order(statements, {id(s) for s in moved})
    final = compute_layout(order)
    report: list[RearrangementReport] = []
    for stmt in statements:
        if not is_variable(stmt):
            continue
        if stmt in moved:
            report.append(RearrangementReport(
                stmt.label, stmt.opcode, stmt.line_no, True, "moved to just after START"))
        elif stmt.opcode == "WORD" and not is_decimal(stmt.operand):
            report.append(RearrangementReport(
                stmt.label, stmt.opcode, stmt.line_no, False, "WORD with a label operand"))
        elif id(stmt) in prevented:
            inst, disp = prevented[id(stmt)]
            report.append(RearrangementReport(
                stmt.label, stmt.opcode, stmt.line_no, False,
                f"would put {inst.opcode} at line {inst.line_no} out of PC-relative "
                f"range (displacement {disp})"))
        else:
            report.append(RearrangementReport(
                stmt.label, stmt.opcode, stmt.line_no, False, "kept in place"))
    return order, report, original, final
