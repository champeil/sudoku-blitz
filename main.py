#!/usr/bin/env python3
"""Fast exact 9x9 Sudoku solver (Python standard library only).

Reads a batch from the single file in the input directory and writes the
solutions to the matching file in the output directory, following the
make.fun Sudoku Blitz brief:

  input : first line T, then T lines of 81 characters ('1'-'9' clues,
          '.' for empty cells), row-major.
  output: T lines of 81 digits, the solved grid for each puzzle, in order.

Input/output directories come from MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR
when set (local grading), falling back to /input and /output (the grader).

Algorithm: candidate bitmasks (9 bits per cell) with naked-single and
hidden-single propagation, then depth-first search.  Hidden singles are
tracked incrementally: for every unit (row/column/box) and digit we keep
a 9-bit mask of the positions where that digit can still go, so a digit
reduced to one position is queued immediately.  Those masks are built
lazily, only once naked singles stall, so trivial puzzles never pay for
them.  Guessing picks the cell with the fewest candidates (MRV),
breaking ties toward the cell with the most unassigned peers (degree),
and tries digits in order of increasing total place-mask population
across the cell's three units; together these cut the search tree
several-fold on hard batches versus plain MRV.  Duplicate puzzles in a
batch are solved once and reused.
"""

import os

FULL = 0x3FE  # bits 1..9 set

ROW = [i // 9 for i in range(81)]
COL = [i % 9 for i in range(81)]
BOX = [(i // 27) * 3 + (i % 9) // 3 for i in range(81)]
RCB = tuple(zip(ROW, COL, BOX))

UNITS = tuple(
    [tuple(r * 9 + c for c in range(9)) for r in range(9)]
    + [tuple(r * 9 + c for r in range(9)) for c in range(9)]
    + [
        tuple((br + r) * 9 + bc + c for r in range(3) for c in range(3))
        for br in (0, 3, 6)
        for bc in (0, 3, 6)
    ]
)

PEERS = []
for _i in range(81):
    _s = set()
    for _u in UNITS:
        if _i in _u:
            _s.update(_u)
    _s.discard(_i)
    PEERS.append(tuple(_s))
PEERS = tuple(PEERS)

# For each cell, its three units as (mask-index base, position bit) pairs.
# The place-mask for digit d in unit u lives at masks[u * 9 + d - 1], and
# bit p of it says the cell at position p in the unit can still hold d.
CELL_BP = tuple(
    (
        ROW[i] * 9 - 1, 1 << COL[i],
        (9 + COL[i]) * 9 - 1, 1 << ROW[i],
        (18 + BOX[i]) * 9 - 1, 1 << ((ROW[i] % 3) * 3 + COL[i] % 3),
    )
    for i in range(81)
)

# Per cell: ((base, posbit, unit), ...) for its three units, prebuilt so
# the propagation loop never constructs tuples.
CELL_PAIRS = tuple(
    (
        (ROW[i] * 9 - 1, 1 << COL[i], UNITS[ROW[i]]),
        ((9 + COL[i]) * 9 - 1, 1 << ROW[i], UNITS[9 + COL[i]]),
        ((18 + BOX[i]) * 9 - 1, 1 << ((ROW[i] % 3) * 3 + COL[i] % 3), UNITS[18 + BOX[i]]),
    )
    for i in range(81)
)

# For each cell, its peers with the two place-mask entries an elimination
# of the assigned digit must update.  The third unit (the one shared with
# the assigned cell) is handled by setting its mask to the assigned cell
# alone, so peer eliminations never touch it.
PEER_UPD = []
for _i in range(81):
    _entries = []
    for _peer in PEERS[_i]:
        _pairs = CELL_PAIRS[_peer]
        if ROW[_peer] == ROW[_i]:
            _entries.append((_peer, (_pairs[1], _pairs[2])))
        elif COL[_peer] == COL[_i]:
            _entries.append((_peer, (_pairs[0], _pairs[2])))
        else:  # same box only
            _entries.append((_peer, (_pairs[0], _pairs[1])))
    PEER_UPD.append(tuple(_entries))
PEER_UPD = tuple(PEER_UPD)

# Digits present in each 9-bit candidate mask.
BITS = [tuple(d for d in range(1, 10) if m >> d & 1) for m in range(1024)]

# Digit / position of a single-bit mask, by table instead of bit_length().
DIGIT_OF_BIT = [0] * 1024
for _d in range(1, 10):
    DIGIT_OF_BIT[1 << _d] = _d
POS_OF_BIT = [0] * 512
for _p in range(9):
    POS_OF_BIT[1 << _p] = _p
# Output byte for a solved cell's single-bit candidate mask.
DIGIT_BYTE = [0] * 1024
for _d in range(1, 10):
    DIGIT_BYTE[1 << _d] = 48 + _d
POPCOUNT = [bin(_m).count("1") for _m in range(1024)]


def _build_masks(cand):
    """Place-masks for every (unit, digit), from current candidates."""
    masks = [0] * 243
    bits = BITS
    for m, (b0, p0, b1, p1, b2, p2) in zip(cand, CELL_BP):
        for d in bits[m]:
            masks[b0 + d] |= p0
            masks[b1 + d] |= p1
            masks[b2 + d] |= p2
    return masks


def _search(cand, assigned, masks, queue, remaining):
    """Propagate singles; guess MRV when stuck.  Returns cand or None.

    cand:     list of 81 candidate bitmasks (assigned cells hold one bit)
    assigned: bytearray of 81 flags
    masks:    place-masks list of 243 ints, or None until first needed
    queue:    pending assignments encoded as cell * 16 + digit
    remaining: number of unassigned cells
    """
    peers = PEER_UPD
    units = UNITS
    cell_bp = CELL_BP
    cell_pairs = CELL_PAIRS
    bits = BITS
    digit_of = DIGIT_OF_BIT
    pos_of = POS_OF_BIT
    qpop = queue.pop
    qappend = queue.append
    while True:
        while queue:
            code = qpop()
            i = code >> 4
            d = code & 15
            bit = 1 << d
            if assigned[i]:
                if cand[i] != bit:
                    return None
                continue
            old = cand[i]
            if not old & bit:
                return None
            cand[i] = bit
            assigned[i] = 1
            remaining -= 1
            if masks is not None:
                b0, p0, b1, p1, b2, p2 = cell_bp[i]
                # The assigned digit now has exactly one place per unit.
                masks[b0 + d] = p0
                masks[b1 + d] = p1
                masks[b2 + d] = p2
                # The other digits of this cell lose this place.
                for od in bits[old & ~bit]:
                    obit = 1 << od
                    for base, posbit, unit in cell_pairs[i]:
                        idx = base + od
                        om = masks[idx]
                        nm = om & ~posbit
                        if nm != om:
                            if not nm:
                                return None
                            masks[idx] = nm
                            if nm & (nm - 1) == 0:
                                sole = unit[pos_of[nm]]
                                if not assigned[sole] and cand[sole] != obit:
                                    qappend(sole * 16 + od)
            for peer, pairs in peers[i]:
                if not assigned[peer]:
                    m = cand[peer]
                    if m & bit:
                        m &= ~bit
                        if not m:
                            return None
                        cand[peer] = m
                        if m & (m - 1) == 0:
                            qappend(peer * 16 + digit_of[m])
                        if masks is not None:
                            for base, posbit, unit in pairs:
                                idx = base + d
                                om = masks[idx]
                                nm = om & ~posbit
                                if nm != om:
                                    if not nm:
                                        return None
                                    masks[idx] = nm
                                    if nm & (nm - 1) == 0:
                                        sole = unit[pos_of[nm]]
                                        if not assigned[sole] and cand[sole] != bit:
                                            qappend(sole * 16 + d)
        if not remaining:
            return cand
        if masks is None:
            # Naked singles stalled: build place-masks and harvest the
            # hidden singles they reveal before guessing anything.
            masks = _build_masks(cand)
            for ui, unit in enumerate(units):
                base = ui * 9 - 1
                for d in range(1, 10):
                    nm = masks[base + d]
                    if not nm:
                        return None
                    if nm & (nm - 1) == 0:
                        sole = unit[pos_of[nm]]
                        if not assigned[sole] and cand[sole] != 1 << d:
                            qappend(sole * 16 + d)
            if queue:
                continue
        break

    # Guess: fewest candidates (MRV), ties broken by most unassigned
    # peers (degree).  The degree scan only runs for tied cells.
    best = -1
    bestm = 0
    bestn = 10
    bestdeg = -1
    for i, m in enumerate(cand):
        if not assigned[i]:
            n = POPCOUNT[m]
            if n < bestn:
                bestn = n
                best = i
                bestm = m
                bestdeg = -1
            elif n == bestn:
                deg = 20 - sum(map(assigned.__getitem__, PEERS[i]))
                if bestdeg < 0:
                    bestdeg = 20 - sum(map(assigned.__getitem__, PEERS[best]))
                if deg > bestdeg:
                    best = i
                    bestm = m
                    bestdeg = deg
    # Try digits whose total place-mask population is smallest first.
    _b0, _p0, _b1, _p1, _b2, _p2 = cell_bp[best]
    _pc = POPCOUNT
    _digits = bits[bestm]
    if bestn == 2:
        _d1, _d2 = _digits
        if (_pc[masks[_b0 + _d1]] + _pc[masks[_b1 + _d1]] + _pc[masks[_b2 + _d1]]
                > _pc[masks[_b0 + _d2]] + _pc[masks[_b1 + _d2]] + _pc[masks[_b2 + _d2]]):
            _digits = (_d2, _d1)
    else:
        _digits = sorted(_digits, key=lambda d: (_pc[masks[_b0 + d]] + _pc[masks[_b1 + d]] + _pc[masks[_b2 + d]]))
    for d in _digits:
        result = _search(
            cand.copy(), assigned.copy(), masks.copy(), [best * 16 + d], remaining
        )
        if result is not None:
            return result
    return None


def solve(puzzle):
    """Solve one 81-byte puzzle; return the 81-byte solution or None.

    None means the puzzle has no solution (contradictory clues, or no
    completion exists).  If several solutions exist, one of them is
    returned.
    """
    if len(puzzle) != 81:
        return None
    if b"." not in puzzle:
        # Already complete: valid iff no unit repeats a digit.
        seen = [0] * 27
        for i, ch in enumerate(puzzle):
            d = ch - 48
            if not 1 <= d <= 9:
                return None
            bit = 1 << d
            b0, _, b1, _, b2, _ = CELL_BP[i]
            for base in (b0, b1, b2):
                u = (base + 1) // 9
                if seen[u] & bit:
                    return None
                seen[u] |= bit
        return bytes(puzzle)

    cand = [0] * 81
    rows = [0] * 9
    cols = [0] * 9
    boxes = [0] * 9
    assigned = bytearray(81)
    remaining = 81
    for i, (ch, (r, c, b)) in enumerate(zip(puzzle, RCB)):
        if ch != 46:  # not '.'
            d = ch - 48
            if not 1 <= d <= 9:
                return None
            bit = 1 << d
            if (rows[r] | cols[c] | boxes[b]) & bit:
                return None
            rows[r] |= bit
            cols[c] |= bit
            boxes[b] |= bit
            cand[i] = bit
            assigned[i] = 1
            remaining -= 1
    queue = []
    for i, (r, c, b) in enumerate(RCB):
        if not assigned[i]:
            m = FULL & ~(rows[r] | cols[c] | boxes[b])
            if not m:
                return None
            cand[i] = m
            if m & (m - 1) == 0:
                queue.append(i * 16 + DIGIT_OF_BIT[m])
    result = _search(cand, assigned, None, queue, remaining)
    if result is None:
        return None
    return bytes(map(DIGIT_BYTE.__getitem__, result))


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    name = sorted(n for n in os.listdir(in_dir) if n.endswith(".in"))[0]
    with open(os.path.join(in_dir, name), "rb") as f:
        tokens = f.read().split()
    puzzles = tokens[1:]
    cache = {}
    out = []
    for puzzle in puzzles:
        solution = cache.get(puzzle)
        if solution is None:
            solution = solve(puzzle)
            if solution is None:
                solution = b"0" * 81
            cache[puzzle] = solution
        out.append(solution)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, name[:-3] + ".out"), "wb") as f:
        f.write(b"\n".join(out) + b"\n")


if __name__ == "__main__":
    main()
