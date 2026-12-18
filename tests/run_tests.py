"""Small regression suite for the one-pass assembler.

Run from the project directory:
    python tests/run_tests.py
"""

from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from assembler import Assembler          # noqa: E402
from rearrange import parse_source, rearrange  # noqa: E402

FAILURES: list[str] = []


def read(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def assemble(text: str, name: str = "TEST") -> Assembler:
    statements, trailing = parse_source(text)
    assert statements, "source produced no statements"
    order, report, _original, layout = rearrange(statements)
    asm = Assembler(order, report, layout, "test", name, trailing)
    asm.run()
    return asm


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"PASS  {name}")
    else:
        FAILURES.append(name)
        print(f"FAIL  {name}" + (f"\n      {detail}" if detail else ""))


def obj_lines(asm: Assembler) -> list[str]:
    return asm.obj_text.strip().splitlines()


def main() -> int:
    # 1. The required input, with its current R1 layout.
    testfw = read(os.path.join(ROOT, "samples", "TESTFW.txt"))
    asm = assemble(testfw, "TESTFW.txt")
    expected_current = [
        "HTESTFW000000000028",
        "T000000020004F4B",
        "T0000050303F000002",
        "T0000080701F0100050F100002",
        "T00000F0300F000002",
        "T000012120000C00001B2000332000000000C0B410F81005",
        "T0000120300F0C0024",
        "T00001803000332009",
        "T00001B0303F000024",
        "T000024040004F000001",
        "T000015030001B200F",
        "E000008",
    ]
    check("TESTFW: no errors", not asm.errors, "; ".join(asm.errors))
    check("TESTFW: object program", obj_lines(asm) == expected_current,
          "\n      ".join(obj_lines(asm)))
    check("TESTFW: object matches supplied TESTFW_obj.txt",
          obj_lines(asm) ==
          read(os.path.join(HERE, "TESTFW_sample_obj.txt")).strip().splitlines(),
          "\n      ".join(obj_lines(asm)))
    check("TESTFW: entry point (END FIRST)", asm.entry == 0x08, str(asm.entry))
    check("TESTFW: R1 keeps PTR in place",
          bool(re.search(r"PTR\s+000005\s+defined", asm.trace_text)),
          asm.trace_text)
    check("TESTFW: literal pool address", "000027  placed" in asm.trace_text)

    # 3. R1 moves a variable that is safe to move.
    asm = assemble(read(os.path.join(HERE, "R1_SAFE.txt")), "R1_SAFE.txt")
    check("R1 safe: VAR moved to address 0",
          "VAR       000000  defined" in asm.trace_text)
    check("R1 safe: entry is LDA", asm.entry == 0x03, str(asm.entry))
    check("R1 safe: no errors", not asm.errors, "; ".join(asm.errors))

    # 4. R1 refuses a move that would put a format 3 reference out of range.
    asm = assemble(read(os.path.join(HERE, "R1_RANGE.txt")), "R1_RANGE.txt")
    check("R1 range: BIG kept in place",
          asm.rearranged_text.splitlines()[2].lstrip().startswith("BIG"),
          asm.rearranged_text)
    check("R1 range: prevented move is reported",
          "out of PC-relative range" in asm.trace_text)
    check("R1 range: program length 0xBBB",
          "H R1RANG 000000 000BBB" in asm.trace_text)
    check("R1 range: no errors", not asm.errors, "; ".join(asm.errors))

    # 5. Every instruction format, all directives and all literal kinds.
    asm = assemble(read(os.path.join(HERE, "ALLFMT.txt")), "ALLFMT.txt")
    check("all formats: no errors", not asm.errors, "; ".join(asm.errors))
    check("all formats: entry 0x56", asm.entry == 0x56, str(asm.entry))
    check("all formats: length 0x59",
          "H ALLFMT 000000 000059" in asm.trace_text)
    check("all formats: ADDK X,5 = F8 10 05",
          "Object code: F8 10 05" in asm.trace_text)
    check("all formats: SUBK A,255 = F9 00 FF",
          "Object code: F9 00 FF" in asm.trace_text)
    check("all formats: RSUB = 4F 00 00",
          "Object code: 4F 00 00" in asm.trace_text)
    check("all formats: literal pool bytes",
          "T 000053 03 000 015A02" in asm.trace_text)

    # 6. A BYTE longer than 30 bytes is split across T records.
    asm = assemble(read(os.path.join(HERE, "LONG.txt")), "LONG.txt")
    lines = obj_lines(asm)
    check("long BYTE: no errors", not asm.errors, "; ".join(asm.errors))
    check("long BYTE: split into 30 + 10 bytes",
          len(lines) == 4
          and lines[1].startswith("T0000001E")
          and lines[2].startswith("T00001E0A"),
          "\n      ".join(lines))

    # 7. Error diagnostics.
    asm = assemble(read(os.path.join(HERE, "ERRORS.txt")), "ERRORS.txt")
    joined = "\n".join(asm.errors)
    check("errors: twelve diagnostics", len(asm.errors) == 12, joined)
    for needle in ("duplicate label DUP", "unknown instruction BADOP",
                   "does not fit in 12 bits", "does not fit in 20 bits",
                   "format 6 does not allow", "bad ADDK register",
                   "constant must be 0..255", "odd number of hex digits",
                   "prefix + is not allowed", "undefined symbol RESULT",
                   "undefined symbol LATER"):
        check(f"errors: {needle}", needle in joined, joined)

    # 7. Immediate addressing to a forward label is absolute (p = 0).
    imm = """IMM     START   0
        LDA     #DONE
        +LDA    #DONE
        &STA    DONE
        WORD    DONE
DONE    RSUB
        END     DONE
"""
    asm = assemble(imm, "IMM.txt")
    check("immediate forward: no errors", not asm.errors, "; ".join(asm.errors))
    check("immediate forward: LDA #DONE correction",
          "T 000000 03 000 01000D" in asm.trace_text, asm.trace_text)
    check("immediate forward: +LDA #DONE correction",
          "T 000003 04 01F 0110000D" in asm.trace_text, asm.trace_text)
    check("immediate forward: &STA DONE correction",
          "T 000007 03 00F 0C000D" in asm.trace_text, asm.trace_text)
    check("immediate forward: WORD DONE correction",
          "T 00000A 03 03F 00000D" in asm.trace_text, asm.trace_text)
    check("immediate forward: RSUB has n = i = 1",
          "Object code: 4F 00 00" in asm.trace_text, asm.trace_text)

    # 8. Regressions for fixed bugs.
    asm = assemble("""CASE    START   0
        LDA     value
value   WORD    5
        END
""", "CASE.txt")
    check("labels: case-insensitive", not asm.errors, "; ".join(asm.errors))
    check("labels: single SYMTAB entry",
          "VALUE" in asm.symtab and "value" not in asm.symtab, str(list(asm.symtab)))

    asm = assemble("""PROG    START   0
        LDA     PROG
        END
""", "PROG.txt")
    check("START label: defined", not asm.errors, "; ".join(asm.errors))

    asm = assemble("""HEX     START   0
        LDA     0A
        +LDA    1F
        WORD    0A
        END     10
""", "HEX.txt")
    check("hex operands: A-F accepted", not asm.errors, "; ".join(asm.errors))
    check("hex operands: LDA 0A encodes 000A",
          "T0000000A00003000A0310001F00000A" in obj_lines(asm), "\n".join(obj_lines(asm)))
    check("END numeric: decimal digits mean decimal", asm.entry == 10, str(asm.entry))
    check("END numeric: 1F means hex", assemble("""EHEX    START   0
        END     1F
""", "EHEX.txt").entry == 0x1F)

    asm = assemble("""BAD     START   0
        WORD    16777216
        END
""", "BAD.txt")
    check("WORD overflow: reported",
          any("outside 0..FFFFFF" in e for e in asm.errors), "; ".join(asm.errors))
    check("WORD overflow: no code emitted", len(obj_lines(asm)) == 2,
          "\n".join(obj_lines(asm)))

    asm = assemble("""BADLIT  START   0
        LDA     =X'0'
        WORD    =X'0'
        END
""", "BADLIT.txt")
    check("bad literal: reported",
          any("odd number of hex digits" in e for e in asm.errors), "; ".join(asm.errors))
    check("bad literal: no code emitted", len(obj_lines(asm)) == 2,
          "\n".join(obj_lines(asm)))
    check("bad literal: trace shows no code", "Object code: (none)" in asm.trace_text)

    asm = assemble("""RSUB4   START   0
        +RSUB
        END
""", "RSUB4.txt")
    check("+RSUB encodes 4F 10 00 00",
          "T000000040004F100000" in obj_lines(asm), "\n".join(obj_lines(asm)))

    # A bad RESW/RESB operand is an error, but LOCCTR must still advance by
    # the size the statement would have had (R8).
    asm = assemble("""BADRES  START   0
        RESW    X
        LDA     #1
        RESB    -2
        LDA     #2
        END
""", "BADRES.txt")
    check("bad RESW/RESB: two errors", len(asm.errors) == 2, "; ".join(asm.errors))
    check("bad RESW/RESB: LOCCTR advances",
          "H BADRES 000000 00000A" in asm.trace_text, asm.trace_text)
    check("bad RESW/RESB: later instructions do not overlap",
          "Object code: 01 00 01" in asm.trace_text
          and "Object code: 01 00 02" in asm.trace_text, asm.trace_text)

    # A source without START must report an explicit error, but the trace
    # and object are still produced: the H name comes from the file name,
    # variables stay in source order, and execution starts at 0.
    asm = assemble("""FIRST   LDA     #5
        STA     X
X       RESW    1
        END     FIRST
""", "NOSTART.txt")
    check("no START: explicit error",
          any("missing START statement" in e for e in asm.errors),
          "; ".join(asm.errors))
    check("no START: exactly one error", len(asm.errors) == 1,
          "; ".join(asm.errors))
    check("no START: name from source file",
          obj_lines(asm)[0] == "HNOSTAR000000000009", "\n".join(obj_lines(asm)))
    check("no START: code starts at 0",
          asm.symtab["FIRST"].address == 0, str(asm.symtab["FIRST"].address))
    check("no START: variable not moved",
          asm.symtab["X"].address == 6, str(asm.symtab["X"].address))
    check("no START: entry 0", asm.entry == 0, str(asm.entry))

    print()
    if FAILURES:
        print(f"{len(FAILURES)} test(s) failed: {', '.join(FAILURES)}")
        return 1
    print("All tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
