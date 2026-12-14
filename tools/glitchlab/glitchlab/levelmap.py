"""Collision grid decoded from a RAM dump plus the ROM, the same way runtime/tools.c level_info() does:
C1C5 = ROM bank of the map, FFA9 = width in 16x16 metatiles, D300/D400[row+1] = row pointer lo/hi,
D500[metatile] = solidity type (01 solid, 07 one-way, 0E-11 slopes), D600[metatile] = special type."""
from __future__ import annotations

from collections import deque

from . import ram

SOLID = 0x01
ONEWAY = 0x07
SLOPES = (0x0E, 0x0F, 0x10, 0x11)

# Body test points relative to the anchor (fzan.py): feet, middle, left, right.
BODY = {'f': (33, 44), 'm': (33, 32), 'l': (29, 38), 'r': (38, 38)}


class LevelMap:
    def __init__(self, dump: bytes, rom: bytes):
        self.valid = False
        self.bank = dump[ram.offset(0xC1C5)]
        self.width = dump[ram.offset(0xFFA9)]
        self.d500 = bytes(dump[0x1500:0x1600])
        self.d600 = bytes(dump[0x1600:0x1700])
        self.rows = 0
        self.grid: list[bytes] = []
        if not (1 <= self.bank < 64 and 10 <= self.width <= 128):
            return
        lo, hi = 0x1301, 0x1401
        row0 = dump[lo] | (dump[hi] << 8)
        if not (0x4000 <= row0 < 0x8000):
            return
        # The row table is always filled to 255 entries, so the real height isn't stored there; the most a
        # map can have is what fits in its ROM bank (factory: 211 real rows, 254 decoded, the rest is other data).
        limit = min(254, (0x8000 - row0) // self.width)
        rows = 1
        while rows < limit:
            p = dump[lo + rows] | (dump[hi + rows] << 8)
            if p != (row0 + rows * self.width) & 0xFFFF:
                break
            rows += 1
        if rows < 9:
            return
        self.rows = rows
        base = self.bank * 0x4000 + (row0 - 0x4000)
        for r in range(rows):
            a = base + r * self.width
            self.grid.append(bytes(rom[a:a + self.width]))
        self.valid = True

    # --- cell queries -------------------------------------------------------------
    def inside(self, col: int, row: int) -> bool:
        return 0 <= col < self.width and 0 <= row < self.rows

    def mt(self, col: int, row: int) -> int:
        return self.grid[row][col] if self.inside(col, row) else -1

    def solid_type(self, col: int, row: int, d500: bytes | None = None) -> int:
        m = self.mt(col, row)
        if m < 0:
            return -1
        return (d500 or self.d500)[m]

    def special(self, col: int, row: int, d600: bytes | None = None) -> int:
        m = self.mt(col, row)
        return -1 if m < 0 else (d600 or self.d600)[m]

    def is_solid(self, col: int, row: int, d500: bytes | None = None) -> bool:
        t = self.solid_type(col, row, d500)
        return t == SOLID

    def is_floorish(self, col: int, row: int, d500: bytes | None = None) -> bool:
        t = self.solid_type(col, row, d500)
        return t == SOLID or t == ONEWAY or t in SLOPES

    def body_in_wall(self, x: int, y: int, d500: bytes | None = None) -> str:
        """Which body points sit in a solid cell (or outside the map): '' when none."""
        hit = ''
        for name, (dx, dy) in BODY.items():
            c, r = (x + dx) >> 4, (y + dy) >> 4
            if not self.inside(c, r) or self.is_solid(c, r, d500):
                hit += name
        return hit

    # --- reachability ---------------------------------------------------------------
    def air_region(self, start: tuple[int, int], d500: bytes | None = None) -> set[tuple[int, int]]:
        """4-connected non-solid cells reachable from `start` (col, row). Cells outside this set are pockets
        the player cannot get to without passing through a solid cell."""
        c0, r0 = start
        if not self.inside(c0, r0) or self.is_solid(c0, r0, d500):
            # start in a wall: use the nearest open cell
            best = None
            for dr in range(-3, 4):
                for dc in range(-3, 4):
                    c, r = c0 + dc, r0 + dr
                    if self.inside(c, r) and not self.is_solid(c, r, d500):
                        d = abs(dc) + abs(dr)
                        if best is None or d < best[0]:
                            best = (d, (c, r))
            if not best:
                return set()
            c0, r0 = best[1]
        seen = {(c0, r0)}
        q = deque([(c0, r0)])
        while q:
            c, r = q.popleft()
            for nc, nr in ((c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)):
                if (nc, nr) not in seen and self.inside(nc, nr) and not self.is_solid(nc, nr, d500):
                    seen.add((nc, nr))
                    q.append((nc, nr))
        return seen

    def standable(self, region: set[tuple[int, int]], d500: bytes | None = None) -> list[tuple[int, int]]:
        """Open cells in `region` with a floor (solid, one-way or slope) directly below."""
        return sorted((c, r) for (c, r) in region if self.is_floorish(c, r + 1, d500)
                      and not self.is_floorish(c, r, d500))

    # --- text -----------------------------------------------------------------------
    def ascii(self, rows: range | None = None, mark: dict | None = None) -> str:
        """# solid, = one-way, / \\ slopes, L ladder, * special, . metatile with no collision, ' ' empty."""
        out = []
        rows = rows or range(self.rows)
        for r in rows:
            line = []
            for c in range(self.width):
                if mark and (c, r) in mark:
                    line.append(mark[(c, r)])
                    continue
                t, s = self.solid_type(c, r), self.special(c, r)
                if t == SOLID:
                    ch = '#'
                elif t == ONEWAY:
                    ch = '='
                elif t in (0x0E, 0x10):
                    ch = '/'
                elif t in (0x0F, 0x11):
                    ch = '\\'
                elif s == 2:
                    ch = 'L'
                elif s > 0:
                    ch = '*'
                elif self.mt(c, r) != 0:
                    ch = '.'
                else:
                    ch = ' '
                line.append(ch)
            out.append('%3d %s' % (r, ''.join(line)))
        return '\n'.join(out)
