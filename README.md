# One-Pass SIC/XE Assembler

A complete one-pass assembler for the modified SIC/XE machine described in
`Project_ONE_PASS.pdf`.  The assembler performs the required source
rearrangement (R1), reads the rearranged source once, and produces an object
program (H/T/E records) and a line-by-line trace.

The implementation is pure Python and has no third-party dependencies.  A
Tkinter GUI is included as the bonus.

---

## 1. Files

| File | Purpose |
| --- | --- |
| `assembler.py` | Assembler core, object/trace generation, command-line interface |
| `opcodes.py` | Instruction table, register table, directives |
| `rearrange.py` | Source parser, layout engine, R1 rearrangement |
| `gui.py` | Tkinter GUI (bonus) |
| `samples/TESTFW.txt` | Required course input |
| `tests/run_tests.py` | Regression tests |
| `tests/TESTFW_sample_obj.txt` | Copy of the supplied `TESTFW_obj.txt`, used as a golden file |
| `TESTFW_student_obj.txt` | Required object file for `TESTFW.txt` |
| `TESTFW_student_trace.txt` | Required trace file for `TESTFW.txt` |
| `TESTFW_student_rearranged.txt` | Required rearranged source |

The three `TESTFW_student_*` files are already generated and are included in
the project root.

---

## 2. Requirements and build

* Python 3.9 or newer (tested with Python 3.14 on Windows).
* No `pip install` is needed.  The GUI uses `tkinter`, which is part of the
  standard Python distribution on Windows.

There is no build step.  Run the assembler directly:

```bash
python assembler.py samples/TESTFW.txt --student student --outdir .
```

On Windows, if `python` is not on `PATH`, use the full interpreter path, for
example:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe" assembler.py `
  samples/TESTFW.txt --student student --outdir .
```

### Command-line options

| Option | Meaning |
| --- | --- |
| `source` | Input source file (positional) |
| `--student NAME` | Student name/ID used in output names (default: `student`) |
| `--outdir DIR` | Output directory (default: the source file's directory) |

The output base name is `PROGRAM_STUDENT`, where `PROGRAM` is the six-character
program name from the `START` line.  For `TESTFW.txt` and `--student student`
the three files are:

* `TESTFW_student_obj.txt`
* `TESTFW_student_trace.txt`
* `TESTFW_student_rearranged.txt`

Exit status is `0` when there are no errors and `1` when at least one error was
reported.  Errors are printed to the console with their rearranged line number
and original line number, and are also written to the trace.

---

## 3. GUI 

```bash
python gui.py
```

The GUI loads `samples/TESTFW.txt` by default and has tabs for the source, the
rearranged source, the object program, the trace, and the error list.  It can
open any source file, assemble it, and save the three output files.

![GUI screenshot](gui_screenshot.png)

---

## 4. Input language

The source layout is the fixed-column layout used by `TESTFW.txt`:

| Columns | Field |
| --- | --- |
| 1-8 | Label (optional) |
| 9-16 | Opcode / directive |
| 17-end | Operand |

A whitespace fallback is also supported for hand-written test files.  Comment
lines start with `.`; a trailing `.` or `;` comment is also accepted.

Supported directives: `START`, `END`, `LTORG`, `RESW`, `RESB`, `WORD`, `BYTE`.
`BASE`, `NOBASE`, `EQU`, `ORG`, `USE`, `CSECT` and expressions are not
supported, as required by the project statement.

A source file with no `START` line is an error: the assembler reports
`missing START statement` (with the line number) and exits with status 1.  The
trace and object are still produced for diagnosis: the start address is `0`,
the H-record program name is taken from the source file name (first six
alphanumeric characters, uppercased), and R1 does not move variables because
there is no `START` line to anchor them.

### Instruction formats

| Format | Size | Written as | Encoding |
| --- | --- | --- | --- |
| 1 | 1 | `INSTRUCTION` | 8-bit opcode |
| 2 | 2 | `INSTRUCTION` | opcode, `r1` (4), `r2` (4) |
| 3 | 3 | `INSTRUCTION` | opcode (6), `n i x b p e` (6), disp (12) |
| 4 | 4 | `+INSTRUCTION` | opcode (6), `n i x b p e` (6, `e=1`), address (20) |
| 5 | 3 | `ADDK` / `SUBK` | full opcode (8), register (4), `0000`, constant (8) |
| 6 | 3 | `&INSTRUCTION` | opcode with `n=i=0` (6), `00`, address (16) |

Format 6 is the project's 16-bit direct-addressing form.  It reuses the format
3/4 opcodes and therefore has no `,X`, `#`, or `@` forms.  A prefix on a
format 1, 2, or 5 instruction, or on a directive, is an error.

Because the project forbids the SIC-compatible `n = i = 0` form of format 3,
`RSUB` is encoded as

```
4F 00 00
```

(`n = i = 1`), not the classic SIC/XE `4C 00 00`.  This matches the supplied
`TESTFW_obj.txt` and the rule in section 2 of the project statement.  `+RSUB`
is four bytes, `4F 10 00 00` (the `e` bit is in the second byte).

Numeric operands use these rules: an immediate operand such as `#5` is decimal;
a bare instruction operand made only of digits is a hexadecimal address (so
`10` means `0010`); a bare operand that starts with a digit and contains A-F is
also hexadecimal (`0A` means `000A`).  Symbols always begin with a letter, so
names such as `ADD` or `VALUE` are never mistaken for numbers.  A numeric `END`
operand written with decimal digits is decimal (`END 10` gives entry `00000A`);
one containing A-F is hexadecimal (`END 1F` gives `00001F`).  `WORD` constants
are decimal when written with digits, hexadecimal when they start with a digit
and contain A-F, and must fit in 24 bits.

Labels are case-insensitive.  The `START` label is both the program name and a
defined symbol.  An instruction with an invalid literal or an out-of-range
`WORD` reports an error and emits no code, but LOCCTR still advances.

### Opcode table

`opcodes.py` contains the standard SIC/XE Appendix A table without `SIO`,
`HIO`, and `TIO`, plus `ADDK = F8` and `SUBK = F9` as format 5.  Registers are
`A=0, X=1, L=2, B=3, S=4, T=5`.

---

## 5. R1: source rearrangement

R1 is implemented in `rearrange.py`:

1. `START` is placed first and `END` last.  Executable instructions and
   `LTORG` keep their original relative order.
2. A *variable definition* is a labelled `RESW`, `RESB`, `WORD` with a decimal
   constant, or `BYTE`.  Variables are moved to just after `START`, preserving
   their original relative order.  A `WORD` whose operand is a label is not a
   variable and is not moved, because moving it could turn a backward reference
   into a forward one.  Unlabelled data stays where it is.
3. A variable is not moved if doing so would put a format 3 instruction that
   refers to it outside the PC-relative range `-2048 .. +2047`, when that
   instruction was in range before the move.  The check is repeated until a
   fixed point is reached.  The assembler never changes an instruction to
   another format to make a move possible.
4. The entry point in the `E` record is the address of the `END` operand, or
   the first executable instruction if `END` has no operand.
5. The rearranged source is written to `*_rearranged.txt`.  The trace begins
   with a report listing every variable: whether it moved, and, when it did
   not, the instruction that prevented the move.

For the supplied `TESTFW.txt`, `MSG` and `RESULT` are already immediately after
`START`; `PTR` is a `WORD` with a label operand and is not moved.  R1 therefore
leaves the source order unchanged.  The addresses are:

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
| 16 | `LTORG` | `000027` | 1 (literal `=X'01'`) |
| 17 | `END FIRST` | `000028` | 0 |

Program length is `000028`; the entry point is `FIRST = 000008`.

---

## 6. One-pass assembly

`Assembler.run()` walks the rearranged source once:

* `LOCCTR` starts at the `START` operand.
* Each label is entered in `SYMTAB` with its address and a `defined` flag.
  The full table, including each undefined symbol's forward-reference list, is
  printed in every trace block.
* Format 1, 2, 3, 4, 5 and 6 instructions are encoded directly.
* A reference to an undefined symbol is written as a dummy instruction with
  zero displacement/address (`p=1` for format 3, `e=1` for format 4).  A
  correction record is written when the symbol is defined.
* `WORD` with a label operand and literals use the same forward-reference
  mechanism.
* `RESW` and `RESB` reserve space and are not emitted as data.
* `BYTE C'...'` / `X'...'` emit their bytes; `WORD` emits three bytes.
* Every error statement still advances `LOCCTR` by the size it would have had,
  so later addresses are not disturbed.  A statement with an error emits no
  code.  A duplicate label is reported and the duplicate statement is
  suppressed, but its size is still counted.

### Literal pool

Literals `=C'...'` and `=X'...'` are kept in a literal table in order of first
use; identical text is one entry.  The pool is placed at `LTORG` and at `END`:

1. Pool bytes are appended like ordinary items with relocation bit 0.
2. The open T record is flushed.
3. Correction records are written literal by literal in pool order, and for
   each literal in reference order.

A reference to a literal whose pool has already been placed is a backward
reference and is encoded directly.

### T records, cutting, and relocation masks

The open T record is flushed:

* immediately after an item whose relocation bit is 1;
* when the next item is not contiguous with the current record (for example
  after `RESW`/`RESB`);
* before correction records are written;
* when adding the next item would exceed 30 bytes.  An instruction is never
  split between two T records.

The mask has three hex digits and counts from the end of the record, one bit
per hex digit of the address:

| Item type | Mask |
| --- | --- |
| Format 4 instruction address (5 hex digits) | `01F` |
| Format 6 instruction address (4 hex digits) | `00F` |
| `WORD` holding an address (6 hex digits) | `03F` |
| Everything else (formats 1/2/3/5, constants, `BYTE`, literal bytes, format 3 corrections) | `000` |

A format 4, format 6, or `WORD` item whose address is still a forward
reference has relocation bit 0 in its dummy form; the later correction record
carries `01F`, `00F`, or `03F`.  A format 3 correction always has mask `000`.

The object file order is `H`, T records in production order, then `E`.

---

## 7. Trace file

`*_trace.txt` starts with the R1 report and then shows, after every line of the
rearranged source:

* the rearranged line number, original line number, `LOCCTR` before and after,
  and the statement;
* the object code produced by that statement;
* the complete `SYMTAB` (name, address, defined/undefined, pending references);
* the complete literal table (text, length, address, placed/not placed,
  pending references);
* all H/T records produced so far, with the open T record marked `[open]`, and
  the `E` record at `END`.

Until `END`, the H length is shown as `000000`, as allowed by R7.

---

## 8. Errors

The assembler reports, with the rearranged and original line number:

* duplicate label;
* unknown instruction / unsupported directive;
* bad operand;
* undefined symbol at `END`;
* format 3 displacement outside `-2048 .. +2047`;
* format 5 register or constant outside `0 .. 255`;
* format 6 address above `FFFF`, or `,X`, `#`, `@` on a format 6 statement;
* wrong prefix (including a prefix on a directive or format 1/2/5);
* odd number of hex digits in `X'...'`;
* negative `RESW`/`RESB` count;
* `WORD`/format 4 address out of range where applicable.

---

## 9. Tests

```bash
python tests/run_tests.py
```

The suite checks:

* the exact object program for `TESTFW.txt` (including a byte-for-byte
  comparison with the supplied `TESTFW_obj.txt`);
* the R1 move and the R1 range-prevention case;
* all six instruction formats, all directives, and all literal kinds;
* twelve error diagnostics;
* immediate addressing to a forward label (absolute, `p=0`);
* the `4F 00 00` RSUB encoding.

All tests pass.

---

## 10. Notes and limitations

* Expressions and the unsupported directives are rejected; there is no
  `EQU`, `ORG`, `USE`, `BASE`, `NOBASE`, or `CSECT`.
* The assembler is one-pass: it does not make a second pass to resolve forward
  references.  It uses dummy zeros and correction T records, as required.
* Format 6 is a project extension; it is written with `&` and has no indexed,
  immediate, or indirect form.
* The sample `TESTFW_obj.txt` supplied with the assignment is reproduced
  exactly by this implementation.
