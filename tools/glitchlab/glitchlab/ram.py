"""RAM dump layout and the watch list (docs/reverse-engineering.md).

A `--dump-ram` file is 0x8000 bytes of WRAM (C000-CFFF = bank 0 at offset 0, D000-DFFF bank n at n*0x1000),
then 0x7F bytes of HRAM (FF80-FFFE), then the SVBK byte (see tools/ramsearch.py).
"""
from __future__ import annotations

import re

DUMP_SIZE = 0x8000 + 0x7F + 1


def offset(addr: int, bank: int = 1) -> int:
    if 0xC000 <= addr < 0xD000:
        return addr - 0xC000
    if 0xD000 <= addr < 0xE000:
        return bank * 0x1000 + (addr - 0xD000)
    if 0xFF80 <= addr <= 0xFFFE:
        return 0x8000 + addr - 0xFF80
    raise ValueError('not a dumped address: %04X' % addr)


def parse_addr(s: str) -> int:
    """'C174', 'DC00@5' (WRAM bank 5), 'FFA9' -> dump offset."""
    m = re.fullmatch(r'\$?([0-9A-Fa-f]{4})(?:@(\d))?', s.strip())
    if not m:
        raise ValueError('bad address ' + s)
    return offset(int(m.group(1), 16), int(m.group(2) or 1))


# name: (address spec, kind). kinds: u8, s8, u16, s16
WATCH = {
    'x':      ('C780', 's16'),   # player anchor X (centre = x + 33)
    'y':      ('C782', 's16'),   # player anchor Y (feet = y + 48)
    'vy':     ('C792', 's8'),    # vertical speed, down = +
    'st':     ('C794', 'u16'),   # player state routine: 25B0 jump, 2732 fall, 215E stand
    'step':   ('C796', 'u8'),
    'jhold':  ('C12B', 'u8'),
    'energy': ('C04E', 'u8'),
    'inv':    ('C18B', 'u8'),    # post-hit invulnerability
    'coll':   ('C174', 'u8'),    # collectibles picked up
    'quota':  ('C1B3', 'u8'),
    'stage':  ('C1B4', 'u8'),    # stage id used by the quota/handler tables
    'mapbank': ('C1C5', 'u8'),
    'width':  ('FFA9', 'u8'),
    'cam':    ('C117', 'u16'),
    'probe':  ('C239', 'u8'),    # last column-probe cell (lantern handler reads it)
    'result': ('CF8C', 'u8'),    # 2 = stage cleared with quota
    'game':   ('DA2C', 'u8'),    # game state (1D briefing, 07 password, 21 fail)
    'act':    ('DA11', 'u8'),    # activity from the briefing screen
    'lit':    ('DC00@5', 'u8'),  # warehouse lantern list count
}

STATE_NAMES = {0x25B0: 'jump', 0x2732: 'fall', 0x215E: 'stand'}
ACTIVITIES = {0x00: 'final', 0x0F: 'final', 0x01: 'whack-a-mole', 0x02: 'shooting', 0x03: 'big-ben plane',
              0x04: 'minigame', 0x05: 'factory', 0x06: 'fishing', 0x07: 'strength', 0x08: 'temple',
              0x09: 'fish catch', 0x0A: 'jungle', 0x0B: 'basketball', 0x0C: 'tower/rope', 0x0D: 'cave',
              0x0E: 'warehouse'}

_COMPILED = {n: (parse_addr(a), k) for n, (a, k) in WATCH.items()}


def read(d: bytes, off: int, kind: str) -> int:
    if kind == 'u8':
        return d[off]
    if kind == 's8':
        v = d[off]
        return v - 256 if v >= 128 else v
    v = d[off] | (d[off + 1] << 8)
    if kind == 's16' and v >= 0x8000:
        v -= 0x10000
    return v


def sample(d: bytes, frame: int, extra: dict | None = None) -> dict:
    """One row of the per-sample RAM table. `extra` = {name: offset} for campaign-specific counters."""
    s = {'f': frame}
    for n, (off, k) in _COMPILED.items():
        s[n] = read(d, off, k)
    if extra:
        for n, off in extra.items():
            s[n] = d[off]
    s['timer'] = d[0x1D6:0x1DB].decode('latin-1')
    s['d500'] = bytes(d[0x1500:0x1600])   # solidity table (doors change it live)
    s['d600'] = bytes(d[0x1600:0x1700])   # special table (lanterns, ladders, ...)
    return s


def centre(s: dict) -> tuple[int, int]:
    """Body centre X and feet Y in world pixels (same convention as fzan.py and the warp)."""
    return s['x'] + 33, s['y'] + 48
