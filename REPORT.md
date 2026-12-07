# Project Report: One-Pass SIC/XE Assembler

**Project:** One-Pass SIC/XE Assembler  
**Course:** Systems Programming / SIC/XE Assembler Project  
**Student:** _[your name and ID]_  
**Language:** Python 3  
**Delivery:** 8 December 2026 (early-delivery bonus)

---

## 1. Abstract

This report describes a complete one-pass assembler for the modified SIC/XE
machine specified in `Project_ONE_PASS.pdf`.  The assembler first rearranges the
source (R1), then reads the rearranged source exactly once.  It supports
instruction formats 1, 2, 3, 4, 5 and 6; the `START`, `END`, `LTORG`, `RESW`,
`RESB`, `WORD` and `BYTE` directives; literals `=C'...'` and `=X'...'`; forward
references with dummy zeros and correction T records; relocation masks in
half-byte units; a full trace; and the required error diagnostics.

The implementation is written in pure Python with no third-party packages.
A Tkinter graphical interface is included as the bonus.

The generated object program for the supplied `TESTFW.txt` is byte-for-byte
identical to the supplied `TESTFW_obj.txt`.

---

## 2. Requirements and environment

* Python 3.9 or newer; the implementation was tested with Python 3.14 on
  Windows.
* `tkinter` for the optional GUI; it is part of the standard Windows Python
  installation.
* No build step and no external libraries.

Running the command-line assembler:

```bash
python assembler.py samples/TESTFW.txt --student student --outdir .
```

This writes:

```
TESTFW_student_obj.txt
TESTFW_student_trace.txt
TESTFW_student_rearranged.txt
```

Running the GUI:

```bash
python gui.py
```

---

## 3. Deliverables

| Deliverable | File |
| --- | --- |
| Source code and README | `assembler.py`, `opcodes.py`, `rearrange.py`, `README.md` |
| Object file for `TESTFW.txt` | `TESTFW_student_obj.txt` |
| Trace file for `TESTFW.txt` | `TESTFW_student_trace.txt` |
| Rearranged source for `TESTFW.txt` | `TESTFW_student_rearranged.txt` |
| Report | `REPORT.md` |
| Bonus: GUI | `gui.py` |
| Regression tests | `tests/run_tests.py` |

---

## 4. Architecture

The assembler is split into three modules.

### 4.1 `opcodes.py`

Contains:

* the opcode/format table (standard SIC/XE Appendix A without `SIO`, `HIO`,
  `TIO`, plus `ADDK = F8` and `SUBK = F9`);
* the register table `A=0, X=1, L=2, B=3, S=4, T=5`;
* the set of supported directives and the explicitly unsupported directives.

### 4.2 `rearrange.py`

Contains:

* the fixed-column parser (`label`, `opcode`, `operand`) with a free-format
  fallback for hand-written tests;
* inline and whole-line comment handling;
* `BYTE` and literal operand parsing;
* the layout engine used by R1 and by the trace;
* the R1 implementation.

### 4.3 `assembler.py`

Contains:

* the encoders for formats 1, 2, 3, 4, 5 and 6;
* the symbol table and literal table;
* the T-record builder, cutting rules and relocation masks;
* the one-pass processor;
* the trace generator and the command-line interface.

`gui.py` is a thin Tkinter front end over the same classes.

---

## 5. Source language and instruction formats

The parser uses the course's fixed columns:

| Columns | Field |
| --- | --- |
| 1-8 | label (optional) |
| 9-16 | opcode or directive |
| 17-end | operand |

A whitespace fallback is used when the fixed columns do not contain a
recognisable opcode.  This fallback keeps the assembler usable with simple
free-format test files without changing the required layout.

The six formats are encoded as follows.

| Format | Size | First byte | Remaining bytes |
| --- | --- | --- | --- |
| 1 | 1 | opcode (8) | - |
| 2 | 2 | opcode (8) | `r1` (4), `r2` (4) |
| 3 | 3 | opcode (6), `n i x b p e` (6) | displacement (12) |
| 4 | 4 | opcode (6), `n i x b p e` (6, `e=1`) | address (20) |
| 5 | 3 | opcode (8) | register (4), `0000`, constant (8) |
| 6 | 3 | opcode with `n=i=0` (6), `00` | address (16) |

Format 6 is written with `&`; format 4 is written with `+`; format 5 is
recognised from the instruction itself and takes no prefix.  A prefix on a
format 1, 2, or 5 instruction, or on a directive, is an error.

### 5.1 `RSUB`

The project statement forbids the SIC-compatible `n = i = 0` form of format 3,
so every format 3/4 instruction has at least one of `n` and `i` set.  `RSUB`
is therefore encoded as

```
4F 00 00
```

with `n = i = 1`, rather than the classic SIC/XE `4C 00 00`.  This also
matches the supplied `TESTFW_obj.txt`.  `+RSUB` is four bytes, `4F 00 00 01`.

### 5.2 Immediate addressing to a symbol

`LDA #LABEL` means "load the address of `LABEL`".  The address is an absolute
12-bit value, so the instruction is encoded with `p = 0`:

```
01 00 <address>
```

with `n=0, i=1`.  The same rule is used in forward-reference correction
records.  For a numeric immediate operand (`LDA #5`) the operand is decimal;
a bare address operand is interpreted as hexadecimal.

---

## 6. R1: source rearrangement

### 6.1 Rules implemented

The implementation follows R1 literally:

1. `START` is first and `END` is last.  Executable instructions and `LTORG`
   keep their original relative order.
2. A variable is a labelled `RESW`, `RESB`, `WORD` with a decimal constant, or
   `BYTE`.  Variables are moved to just after `START`, preserving their
   original relative order.  A `WORD` whose operand is a label is not a
   variable and is not moved; unlabelled data stays where it is.
3. A variable is moved only if no format 3 instruction that refers to it
   changes from in-range to out-of-range.  The check is repeated until no more
   variables need to be removed from the move set.  Instructions are never
   changed to another format to make a move possible.
4. The `E` entry is the address of the `END` operand, or the first executable
   instruction if `END` has no operand.
5. The rearranged source is written to a file.  The trace begins with a report
   for every variable: moved or not, and, when not, the preventing instruction.

### 6.2 Algorithm

```
original_layout = layout(source)
moved = { all variable definitions }
repeat:
    order  = START + moved + remaining statements + END
    layout = layout(order)
    for each variable v in moved:
        for each format 3 instruction r that refers to v:
            if r was in range in original_layout and is out of range in layout:
                remove v from moved
                record the preventing instruction r
until no variable is removed
```

Each iteration is linear in the number of statements.  The number of
iterations is bounded by the number of variables (in practice one or two).

### 6.3 Result for `TESTFW.txt`

`MSG` and `RESULT` are already immediately after `START`, so moving them does
not change the visible order.  `PTR` is a `WORD` with a label operand
(`RESULT`), so it is not a variable and stays in place.  The rearranged source
is therefore identical to the input:

```
TESTFW  START   0
MSG     BYTE    C'OK'
RESULT  RESW    1
PTR     WORD    RESULT
FIRST   LDA     #5
        +STA    RESULT
        &LDA    RESULT
        &STA    DONE
        ADD     =X'01'
        JEQ     DONE
PTR2    WORD    DONE
        FLOAT
        CLEAR   X
        ADDK    X,5
DONE    RSUB
        LTORG
        END     FIRST
```

The trace report shows `MSG` and `RESULT` as moved (to their original
positions, immediately after `START`).  `PTR` and `PTR2` are not variables and
are not listed.

### 6.4 Layout

| Line | Statement | Address | Size |
| --- | --- | --- | --- |
| 1 | `TESTFW START 0` | `000000` | 0 |
| 2 | `MSG BYTE C'OK'` | `000000` | 2 |
| 3 | `RESULT RESW 1` | `000002` | 3 |
| 4 | `PTR WORD RESULT` | `000005` | 3 |
| 5 | `FIRST LDA #5` | `000008` | 3 |
| 6 | `+STA RESULT` | `00000B` | 4 |
| 7 | `&LDA RESULT` | `00000F` | 3 |
| 8 | `&STA DONE` | `000012` | 3 |
| 9 | `ADD =X'01'` | `000015` | 3 |
| 10 | `JEQ DONE` | `000018` | 3 |
| 11 | `PTR2 WORD DONE` | `00001B` | 3 |
| 12 | `FLOAT` | `00001E` | 1 |
| 13 | `CLEAR X` | `00001F` | 2 |
| 14 | `ADDK X,5` | `000021` | 3 |
| 15 | `DONE RSUB` | `000024` | 3 |
| 16 | `LTORG` | `000027` | 1 |
| 17 | `END FIRST` | `000028` | 0 |

Program length: `000028`.  Entry: `FIRST = 000008`.

---

## 7. One-pass assembly

The assembler reads the rearranged source exactly once.  The main state is:

* `LOCCTR`;
* `SYMTAB`: name, address, defined flag, forward-reference list;
* literal table: text, length, address, placed flag, forward-reference list;
* the list of completed T records and the current open T record;
* the error list and the trace blocks.

For each statement:

1. If it has a label, define the symbol **before** assembling the statement.
   Defining a symbol flushes the open T record and writes one correction record
   for each pending reference, in list order.
2. Assemble the statement:
   * `START` sets `LOCCTR`;
   * `END` places the literal pool, flushes the open record, checks for
     undefined symbols, and computes the entry;
   * `LTORG` places the literal pool;
   * `RESW`/`RESB` advance `LOCCTR`;
   * `WORD`/`BYTE` emit data;
   * instructions are encoded directly, or as dummy zeros plus a forward
     reference.
3. Append a trace block showing the new state.

If a statement has an error, it emits no code but `LOCCTR` still advances by
the size the statement would have had.  A duplicate label is reported and the
duplicate statement is suppressed, but its size is still counted.

### 7.1 Forward references and corrections

A symbol used before its definition is written as a dummy instruction:

* format 3: opcode, `n/i/x`, `p=1`, zero displacement;
* format 4: opcode, `n/i/x`, `e=1`, zero address;
* format 6: opcode with `n=i=0`, zero address;
* `WORD`: `00 00 00`.

The instruction address and its `n/i/x` bits are saved in the symbol's
reference list.  When the symbol is defined, the assembler writes the whole
instruction again as a separate correction T record, with the correct
displacement/address and the mask required by R6.  A format 3 correction has
mask `000`; a format 4 correction has `01F`; a format 6 correction has `00F`;
a `WORD` correction has `03F`.

If a forward reference cannot be corrected (format 3 displacement out of
range, format 6 address above `FFFF`, format 4 address above `FFFFF`, or a
`WORD` address above `FFFFFF`), an error is reported and no correction is
written.  The dummy bytes remain in the object program, as required by the
assemble-and-load style.

### 7.2 Literals

Literals are parsed as `=C'...'` or `=X'...'`.  The literal table is ordered by
first use; identical text is one entry.  A literal reference before the pool
is placed is a forward reference: the instruction is written with dummy zeros
and the reference is appended to the literal's list.  When the pool is placed:

1. the literal bytes are appended to the open T record with relocation bit 0;
2. the open record is flushed;
3. correction records are written literal by literal in pool order, and for
   each literal in reference order.

A reference after the pool has been placed is a backward reference and is
encoded directly.

---

## 8. Object records and relocation masks

The object file contains H, T, and E records:

```
H<name 6><start 6><length 6>
T<start 6><length 2><mask 3><object code>
E<entry 6>
```

The T record is flushed:

* immediately after any item with relocation bit 1;
* on an address gap (`RESW`/`RESB`, suppressed statements);
* before correction records;
* before adding an item that would make the record longer than 30 bytes.  An
  instruction is never split across two T records.

The mask is three hex digits and counts from the end of the record, one bit per
hex digit of the address:

| Item | Mask |
| --- | --- |
| Format 4 address | `01F` |
| Format 6 address | `00F` |
| `WORD` holding an address | `03F` |
| Everything else | `000` |

The last mask bit aligns with the last hex digit of the record.  For example,
if a record ends with a format 4 instruction whose address is `01000` and whose
address must be relocated, the last five hex digits are marked:

```
object code: ... 0 1 0 0 0
mask 01F:        1 1 1 1 1
```

A format 4/6 instruction or `WORD` written with dummy zeros has mask `000` in
its dummy form; the later correction record carries the non-zero mask.

### 8.1 `TESTFW` object program

```
HTESTFW000000000028
T000000020004F4B
T0000050303F000002
T0000080701F0100050F100002
T00000F0300F000002
T000012120000C00001B2000332000000000C0B410F81005
T0000120300F0C0024
T00001803000332009
T00001B0303F000024
T000024040004F000001
T000015030001B200F
E000008
```

The records are:

| Record | Meaning |
| --- | --- |
| `H...0028` | Program `TESTFW`, start 0, length 0x28 |
| `T000000 02 000 4F4B` | `MSG BYTE C'OK'` |
| `T000005 03 03F 000002` | `PTR WORD RESULT`, address `RESULT = 2`, mask `03F`, cut |
| `T000008 07 01F 010005 0F100002` | `LDA #5` and `+STA RESULT`; the format 4 address needs relocation |
| `T00000F 03 00F 000002` | `&LDA RESULT`, format 6 address, mask `00F`, cut |
| `T000012 12 000 ...` | `&STA DONE`, `ADD =X'01'`, `JEQ DONE`, `PTR2 WORD DONE`, `FLOAT`, `CLEAR X`, `ADDK X,5`; all forward references are dummy zeros |
| `T000012 03 00F 0C0024` | Correction for `&STA DONE` (format 6, mask `00F`) |
| `T000018 03 000 332009` | Correction for `JEQ DONE` (format 3, mask `000`, displacement 9) |
| `T00001B 03 03F 000024` | Correction for `PTR2 WORD DONE` (mask `03F`) |
| `T000024 04 000 4F000001` | `DONE RSUB` (`4F 00 00`) followed by the literal `01` at `0027` |
| `T000015 03 000 1B200F` | Correction for `ADD =X'01'` (displacement 0x0F) |
| `E000008` | Entry point `FIRST` |

The correction records are produced in the order required by R4/R5: the
corrections for `DONE` are written when `DONE` is defined (before the `RSUB`
statement is assembled), and the literal correction is written when the pool is
placed at `LTORG`.

The generated file is **byte-for-byte identical** to the supplied
`TESTFW_obj.txt`.

---

## 9. Trace file

Every trace block contains:

* the rearranged line number (`Line 5`), the original line number (`orig 5`),
  and the `LOCCTR` before and after the statement;
* the statement text;
* the object code produced by the statement (or `(none)` / `(reserved N
  bytes)`);
* the full symbol table: name, address, `defined`/`undefined`, pending
  reference line numbers;
* the full literal table: text, length, address, `placed`/`not placed`,
  pending references;
* every H/T record produced so far, with the open record marked `[open]`, and
  the `E` record at `END`.

The report at the top lists every R1 variable and whether it was moved.  Until
`END`, the H length is shown as `000000`, as allowed by R7.

---

## 10. Errors

The assembler reports the following, with line numbers, in both the console and
the trace:

* duplicate label;
* unknown instruction or unsupported directive;
* bad operand;
* undefined symbol at `END`;
* format 3 displacement outside `-2048 .. +2047`;
* format 5 bad register or constant outside `0 .. 255`;
* format 6 address above `FFFF`, or `,X`, `#`, `@` on a format 6 statement;
* wrong prefix, including a prefix on a directive or a format 1/2/5
  instruction;
* odd number of hex digits in `X'...'`;
* negative `RESW`/`RESB` count;
* out-of-range format 4/`WORD` address where applicable.

A statement with an error produces no code but still advances `LOCCTR` by its
normal size.  A duplicate label is reported and the duplicate statement is
suppressed, but its size is still counted.

---

## 11. Testing and validation

The regression suite is run with:

```bash
python tests/run_tests.py
```

It covers:

1. **`TESTFW.txt`** — exact object program, exact match with
   `TESTFW_obj.txt`, entry `000008`, `PTR` at `000005`, literal at `000027`.
2. **R1 move** — a labelled `WORD` moved from after the code to address 0,
   with the entry updated to the new first executable address.
3. **R1 range prevention** — `BIG RESB 3000` is kept in place because moving
   it would make `LDA BIG` out of PC-relative range; the trace reports the
   preventing instruction; program length is `000BBB`.
4. **All formats** — formats 1, 2, 3, 4, 5 and 6; `ADDK`, `SUBK`; all
   directives; literals in `ADD`, `+LDA`, `&LDA`; a forward `&STA`, `+LDA`,
   `@`, `,X`, `#`, and `WORD`; no errors.
5. **Errors** — twelve diagnostics: duplicate label, unknown instruction,
   12-bit and 20-bit range errors, format 6 `#`/`,X`, format 5 register and
   constant errors, odd hex digits, prefix on a directive, and two undefined
   symbols at `END`.
6. **Immediate forward reference** — `LDA #DONE` is corrected with `p=0` and
   the absolute address; `+LDA #DONE`, `&STA DONE`, and `WORD DONE` are
   corrected with the right masks.
7. **`RSUB`** — `4F 00 00`.

All tests pass.

---

## 12. Bonus: GUI

`gui.py` provides a Tkinter interface with:

* an editable source tab;
* `Open source...`, `Assemble`, and `Save outputs...` buttons;
* a student-name field;
* tabs for the rearranged source, object program, trace, and errors;
* a status line with the number of errors.

The GUI uses the same assembler classes as the command-line version, so its
results are identical.

---

## 13. Complexity and limitations

* The one-pass assembly is `O(n)` in the number of statements.
* R1 recomputes the layout for each iteration; with `v` variables and `n`
  statements the worst case is `O(v * n)`, but in practice one or two
  iterations are enough.
* The assembler is intentionally limited to the project's source language:
  no `EQU`, `ORG`, `USE`, `BASE`, `NOBASE`, `CSECT`, or expressions.
* Only the directives and instruction formats listed in the project statement
  are supported.
* The GUI is a bonus and assumes a desktop environment with Tk available.

---

## 14. Conclusion

The project implements every required part of the one-pass SIC/XE assembler:
R1 rearrangement, the six instruction formats, the seven directives, literals,
forward references and corrections, relocation masks in half-byte units,
the H/T/E object format, a complete trace, and all required error reports.
The generated object program for `TESTFW.txt` matches the supplied
`TESTFW_obj.txt` exactly, and the regression suite covers the main behaviours
and edge cases.  The Tkinter GUI provides the bonus interface.
