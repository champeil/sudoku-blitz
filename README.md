# Sudoku Blitz — fast exact solver

![Sudoku Blitz](docs/intro.png)

A reusable, exact 9x9 Sudoku solver in one Python file (standard library
only), built to the make.fun "Sudoku Blitz: Fastest Solver Wins" brief.
Built and verified locally; not submitted to make.fun.

## I/O contract

`main.py` runs once per test case. It reads the single `.in` file in the
input directory and writes the matching `.out` file in the output
directory (directories from `MAKEFUN_INPUT_DIR` / `MAKEFUN_OUTPUT_DIR`
when set, else `/input` and `/output`):

- Input: first line `T`, then `T` lines of 81 characters — digits `1`-`9`
  for clues, `.` for empty cells, row-major. Hidden batches run from
  `T = 1` to `T = 248` (about 20 KB), each case capped at 0.9 s wall
  time including interpreter start.
- Output: `T` lines of 81 digits, the solved grid of each puzzle in
  order. Every puzzle in the brief has exactly one solution; complete
  grids and repeated puzzles may appear.

`solve(puzzle: bytes) -> bytes | None` is also importable for reuse: it
returns one solution, or `None` when the puzzle has none (contradictory
clues or no completion). Duplicate puzzles in a batch are solved once
and reused, and complete grids are validated and passed through.

## Algorithm

Candidate bitmasks (9 bits per cell) with singles propagation and
depth-first search:

- **Naked singles**: a cell reduced to one candidate is assigned, and
  that digit is eliminated from its 20 peers.
- **Hidden singles**: for every unit (row/column/box) and digit, a 9-bit
  mask records where the digit can still go. Eliminations update these
  place-masks incrementally, so a digit reduced to one place is queued
  the moment it happens — no rescanning units. The place-masks are built
  lazily, only once naked singles stall, so trivial puzzles never pay
  for them.
- **Guessing**: when singles stall, branch on the unassigned cell with
  the fewest candidates (MRV), breaking ties toward the cell with the
  most unassigned peers (degree), and try digits in order of increasing
  total place-mask population across the cell's three units. State
  (81 candidate masks, 243 place-masks) is copied per branch. The
  tie-break and digit order cut search nodes from 676 to 358 on the
  practice batch and from 868 to 169 on the hard batch versus plain
  MRV in first-found order.

This is the reference approach named in the brief (singles, then an MRV
guess over 9-bit candidate masks), with hidden-single detection made
incremental instead of scan-based. In local A/B tests that change alone
was about 3.5x faster on the 88-puzzle practice batch and about 5x on
the 11-hard batch than rescanning all units for hidden singles, and
hidden singles cut the search tree roughly tenfold versus naked singles
alone (676 vs 7,424 search nodes on the practice batch).

## Verification

- **grade-local** (kit process driver, Python 3.12 shim for 3.13):
  score 100, 4/4 public examples (`ex1-brief`, `ex2-mixed`,
  `p1-practice` 88 puzzles, `p2-hard` 11 hard puzzles), L1 regrade
  reproduced byte for byte.
- **Differential tests** against an independent reference solver (plain
  MRV backtracking over row/column/box masks, counting solutions up to
  2): 582 puzzles, all agreeing — generated puzzles at 60/45/35/28/24/20
  clues kept (460), 12 greedily-minimized unique puzzles, edges (empty
  grid, complete valid/invalid, one dot, one row of clues, duplicate
  clue, unsolvable), and all 103 public-example puzzles. Unique puzzles
  must match the reference solution exactly; multi-solution puzzles must
  return a valid completion respecting the clues; unsolvable ones must
  return `None`. A further 58 wrong-clue variants of a unique puzzle
  all correctly return `None`.
- **I/O test**: a 95-line batch (practice batch plus duplicates, a
  complete grid and a one-dot grid) through the real file contract,
  output matching line for line.

## Benchmark

Solve-only, best of repeated runs, local Python 3.12 on a heavily loaded
shared machine (absolute numbers are inflated; the brief's reference
solver takes 0.03-0.05 s CPU per hidden-size batch on a fast laptop and
0.15-0.19 s wall on the 88-puzzle practice batch on make.fun's graders,
against a 0.9 s per-case cap):

| batch | puzzles | best ms/batch | ms/puzzle |
|---|---|---|---|
| ex1-brief | 1 | 0.12 | 0.12 |
| ex2-mixed | 3 | 1.4 | 0.46 |
| p1-practice | 88 | ~58-73 | ~0.7-0.8 |
| p2-hard | 11 | ~13-25 | ~1.2-2.3 |

(Ranges span runs at different machine load; interleaved A/B against
the previous version on the same loaded machine measured roughly
1.3x faster on practice, 3x on hard, 3.5x on ex2-mixed.)

## Files

- `main.py` — the solver (entrypoint).
- `LICENSE` — MIT.
- `.makefun/owner.json` — make.fun wallet claim file.
