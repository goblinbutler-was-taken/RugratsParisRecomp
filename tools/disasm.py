#!/usr/bin/env python3
"""Minimal SM83 disassembler for reverse engineering.  disasm.py ROM BANK START [COUNT]"""
import sys

R = ['b', 'c', 'd', 'e', 'h', 'l', '(hl)', 'a']
RP = ['bc', 'de', 'hl', 'sp']
RP2 = ['bc', 'de', 'hl', 'af']
CC = ['nz', 'z', 'nc', 'c']
ALU = ['add a,', 'adc a,', 'sub ', 'sbc a,', 'and ', 'xor ', 'or ', 'cp ']
ROT = ['rlc', 'rrc', 'rl', 'rr', 'sla', 'sra', 'swap', 'srl']


def dis(rom, bank, addr):
    def b(o):
        a = addr + o
        return rom[a] if a < 0x4000 else rom[bank * 0x4000 + a - 0x4000]
    op = b(0)
    n = b(1)
    nn = b(1) | (b(2) << 8)
    x, y, z, p, q = op >> 6, (op >> 3) & 7, op & 7, (op >> 4) & 3, (op >> 3) & 1
    e = (n - 256 if n & 0x80 else n)
    if op == 0xCB:
        x, y, z = n >> 6, (n >> 3) & 7, n & 7
        if x == 0:
            return '%s %s' % (ROT[y], R[z]), 2
        return '%s %d,%s' % (['', 'bit', 'res', 'set'][x], y, R[z]), 2
    table = {0x00: ('nop', 1), 0x08: ('ld ($%04X),sp' % nn, 3), 0x10: ('stop', 2), 0x18: ('jr $%04X' % (addr + 2 + e), 2),
             0x07: ('rlca', 1), 0x0F: ('rrca', 1), 0x17: ('rla', 1), 0x1F: ('rra', 1), 0x27: ('daa', 1), 0x2F: ('cpl', 1),
             0x37: ('scf', 1), 0x3F: ('ccf', 1), 0x76: ('halt', 1), 0xC3: ('jp $%04X' % nn, 3), 0xC9: ('ret', 1),
             0xD9: ('reti', 1), 0xCD: ('call $%04X' % nn, 3), 0xE0: ('ldh ($FF%02X),a' % n, 2), 0xF0: ('ldh a,($FF%02X)' % n, 2),
             0xE2: ('ld ($FF00+c),a', 1), 0xF2: ('ld a,($FF00+c)', 1), 0xE8: ('add sp,%d' % e, 2), 0xF8: ('ld hl,sp%+d' % e, 2),
             0xE9: ('jp hl', 1), 0xF9: ('ld sp,hl', 1), 0xEA: ('ld ($%04X),a' % nn, 3), 0xFA: ('ld a,($%04X)' % nn, 3),
             0xF3: ('di', 1), 0xFB: ('ei', 1), 0x02: ('ld (bc),a', 1), 0x12: ('ld (de),a', 1), 0x22: ('ld (hl+),a', 1),
             0x32: ('ld (hl-),a', 1), 0x0A: ('ld a,(bc)', 1), 0x1A: ('ld a,(de)', 1), 0x2A: ('ld a,(hl+)', 1), 0x3A: ('ld a,(hl-)', 1)}
    if op in table:
        return table[op]
    if x == 0:
        if op & 0xE7 == 0x20:
            return 'jr %s,$%04X' % (CC[y - 4], addr + 2 + e), 2
        if z == 1:
            return ('ld %s,$%04X' % (RP[p], nn), 3) if q == 0 else ('add hl,%s' % RP[p], 1)
        if z == 3:
            return ('inc ' if q == 0 else 'dec ') + RP[p], 1
        if z == 4:
            return 'inc ' + R[y], 1
        if z == 5:
            return 'dec ' + R[y], 1
        if z == 6:
            return 'ld %s,$%02X' % (R[y], n), 2
    if x == 1:
        return 'ld %s,%s' % (R[y], R[z]), 1
    if x == 2:
        return ALU[y] + R[z], 1
    if z == 0 and y < 4:
        return 'ret ' + CC[y], 1
    if z == 1 and q == 0:
        return 'pop ' + RP2[p], 1
    if z == 2 and y < 4:
        return 'jp %s,$%04X' % (CC[y], nn), 3
    if z == 4 and y < 4:
        return 'call %s,$%04X' % (CC[y], nn), 3
    if z == 5 and q == 0:
        return 'push ' + RP2[p], 1
    if z == 6:
        return ALU[y] + '$%02X' % n, 2
    if z == 7:
        return 'rst $%02X' % (y * 8), 1
    return 'db $%02X' % op, 1


def main():
    rom = open(sys.argv[1], 'rb').read()
    bank, addr = int(sys.argv[2], 16), int(sys.argv[3], 16)
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 40
    for _ in range(count):
        text, ln = dis(rom, bank, addr)
        raw = ' '.join('%02X' % (rom[a] if a < 0x4000 else rom[bank * 0x4000 + a - 0x4000]) for a in range(addr, addr + ln))
        print('%02X:%04X  %-9s %s' % (bank, addr, raw, text))
        addr += ln


if __name__ == '__main__':
    main()
