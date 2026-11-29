#!/usr/bin/env python3
"""RAM search over per-frame dumps written by `RugratsParis_cli --dump-ram PREFIX`.

Each dump: 0x8000 bytes of WRAM (bank 0 = C000, banks 1-7 at D000) + 0x7F HRAM + SVBK byte.

  ramsearch.py PREFIX trend  F0 F1 up|down|same [--word]   values that move that way across frames F0..F1
  ramsearch.py PREFIX value  F  V [--word]                 addresses holding V at frame F
  ramsearch.py PREFIX show   ADDR [F0 F1] [--word]         print an address over time
"""
import glob
import sys


def load(prefix):
    frames = {}
    for p in glob.glob(prefix + '_*.bin'):
        n = int(p.rsplit('_', 1)[1].split('.')[0])
        frames[n] = open(p, 'rb').read()
    return frames


def name(off):
    if off >= 0x8000:
        return 'FF%02X' % (0x80 + off - 0x8000)
    if off < 0x1000:
        return 'C%03X' % off
    return 'D%03X[b%d]' % (off & 0xFFF, off >> 12)


def parse_addr(s):
    s = s.upper()
    a = int(s.split('[')[0], 16)
    if a >= 0xFF80:
        return 0x8000 + a - 0xFF80
    if a < 0xD000:
        return a - 0xC000
    bank = int(s.split('[B')[1].rstrip(']')) if '[B' in s else 1
    return bank * 0x1000 + (a - 0xD000)


def val(d, off, word):
    return d[off] | (d[off + 1] << 8) if word else d[off]


def main():
    a = sys.argv[1:]
    word = '--word' in a
    a = [x for x in a if x != '--word']
    frames = load(a[0])
    cmd = a[1]
    size = len(next(iter(frames.values()))) - 1 - (1 if word else 0)
    if cmd == 'trend':
        f0, f1, how = int(a[2]), int(a[3]), a[4]
        seq = [frames[f] for f in range(f0, f1 + 1) if f in frames]
        hits = []
        for off in range(size):
            vs = [val(d, off, word) for d in seq]
            diffs = [y - x for x, y in zip(vs, vs[1:])]
            if how == 'up' and all(x >= 0 for x in diffs) and vs[-1] > vs[0]:
                hits.append((off, vs))
            elif how == 'down' and all(x <= 0 for x in diffs) and vs[-1] < vs[0]:
                hits.append((off, vs))
            elif how == 'same' and len(set(vs)) == 1:
                hits.append((off, vs))
        for off, vs in hits[:200]:
            print('%-10s %s' % (name(off), ' '.join('%X' % v for v in vs[::max(1, len(vs) // 12)])))
        print('%d hits' % len(hits))
    elif cmd == 'value':
        f, v = int(a[2]), int(a[3], 0)
        print(' '.join(name(o) for o in range(size) if val(frames[f], o, word) == v))
    elif cmd == 'show':
        off = parse_addr(a[2])
        f0 = int(a[3]) if len(a) > 3 else min(frames)
        f1 = int(a[4]) if len(a) > 4 else max(frames)
        print(' '.join('%d:%X' % (f, val(frames[f], off, word)) for f in range(f0, f1 + 1) if f in frames))


if __name__ == '__main__':
    main()
