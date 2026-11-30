#!/usr/bin/env python3
"""SM83 (Game Boy / Game Boy Color CPU) -> C static recompiler.

Reads YOUR OWN ROM plus coverage files written by the runtime (--coverage),
finds code by recursive descent from those seeds, and writes C into an output
folder (git-ignored; it contains the game's code and must not be published).

Each emitted block is a C function translating the ROM bytes at (bank, addr).
Because ROM is immutable, every block is a correct translation of its bytes no
matter how it was discovered; discovery only decides coverage. Anything not
recompiled runs in SameBoy's interpreter (and gets logged for the next build).

The one exception to "ROM bytes become C constants" is LIVE_IMM below: a short
list of operand bytes that a cheat can change while the game runs. For those the
generated code reads a runtime variable whose default is the ROM value, so an
unmodified run is still identical to the interpreter.

usage: recomp.py ROM OUTDIR [coverage files...] [--report FILE]
"""
import hashlib
import os
import sys
from collections import defaultdict

R8 = ['b', 'c', 'd', 'e', 'h', 'l', None, 'a']           # None = (hl)
R16 = ['bc', 'de', 'hl', 'sp']
R16_PUSH = ['bc', 'de', 'hl', 'af']
CC = ['!(R->af & FZ)', '(R->af & FZ)', '!(R->af & FC)', '(R->af & FC)']
ALU = ['op_add', 'op_adc', 'op_sub', 'op_sbc', 'op_and', 'op_xor', 'op_or', 'op_cp']
CBOPS = ['op_rlc', 'op_rrc', 'op_rl', 'op_rr', 'op_sla', 'op_sra', 'op_swap', 'op_srl']
ILLEGAL = {0xD3, 0xDB, 0xDD, 0xE3, 0xE4, 0xEB, 0xEC, 0xED, 0xF4, 0xFC, 0xFD}

OP_LEN = [
    1,3,1,1,1,1,2,1,3,1,1,1,1,1,2,1, 2,3,1,1,1,1,2,1,2,1,1,1,1,1,2,1,
    2,3,1,1,1,1,2,1,2,1,1,1,1,1,2,1, 2,3,1,1,1,1,2,1,2,1,1,1,1,1,2,1,
] + [1] * 128 + [
    1,1,3,3,3,1,2,1,1,1,3,2,3,3,2,1, 1,1,3,1,3,1,2,1,1,1,3,1,3,1,2,1,
    2,1,1,1,1,1,2,1,2,1,3,1,1,1,2,1, 2,1,1,1,1,1,2,1,2,1,3,1,1,1,2,1,
]

MAX_BLOCK_INSNS = 400

# Live immediates: operand bytes the runtime may change (cheats). Patching ROM bytes at
# run time does nothing for code that is already C, so for these operands the generated
# code uses a C expression instead of the constant. Each expression must evaluate to the
# ROM value by default (runtime/rc_runtime.h). The interpreter gets the same values
# through a read hook (runtime/tools.c, tools_read_filter); keep the two lists in step.
#   (bank, operand address): (opcode, ROM value, C expression)
LIVE_IMM = {
    # Tommy's walking speed (docs/reverse-engineering.md, "Walking speed")
    (0, 0x2302): (0xC6, 0x03, 'RC_WALK_POS'),   # add a,$03   ground, right
    (0, 0x2357): (0xC6, 0xFD, 'RC_WALK_NEG'),   # add a,$FD   ground, left (low byte of -3)
    (0, 0x26EC): (0xC6, 0x03, 'RC_WALK_AIR'),   # add a,$03   air, right
    (0, 0x2725): (0xD6, 0x03, 'RC_WALK_AIR'),   # sub $03     air, left (a subtract, so +3)
}
ALU_IMM_OPS = (0xC6, 0xCE, 0xD6, 0xDE, 0xE6, 0xEE, 0xF6, 0xFE)


class Rom:
    def __init__(self, data):
        self.data = data
        self.nbanks = len(data) // 0x4000

    def byte(self, bank, addr):
        if addr < 0x4000:
            return self.data[addr]
        return self.data[(bank % self.nbanks) * 0x4000 + (addr - 0x4000)]


def key(bank, addr):
    """Normalise a code location: bank 0 region ignores the switchable bank."""
    return (0, addr) if addr < 0x4000 else (bank, addr)


def region_end(addr):
    return 0x4000 if addr < 0x4000 else 0x8000


def s8(v):
    return v - 256 if v & 0x80 else v


class Insn:
    __slots__ = ('addr', 'op', 'b1', 'b2', 'cb', 'len', 'ei_handoff')

    def __init__(self, rom, bank, addr):
        self.addr = addr
        self.op = rom.byte(bank, addr)
        self.len = OP_LEN[self.op]
        self.b1 = rom.byte(bank, addr + 1) if self.len > 1 or self.op == 0xCB else 0
        self.b2 = rom.byte(bank, addr + 2) if self.len > 2 else 0
        self.cb = self.op == 0xCB
        self.ei_handoff = False

    @property
    def nn(self):
        return self.b1 | (self.b2 << 8)

    @property
    def next(self):
        return self.addr + self.len

    def branch_target(self):
        op = self.op
        if op in (0x18, 0x20, 0x28, 0x30, 0x38):
            return (self.next + s8(self.b1)) & 0xFFFF
        if op in (0xC2, 0xC3, 0xCA, 0xD2, 0xDA, 0xC4, 0xCC, 0xD4, 0xDC, 0xCD):
            return self.nn
        if op & 0xC7 == 0xC7:
            return op & 0x38
        return None

    def is_call(self):
        return self.op in (0xC4, 0xCC, 0xD4, 0xDC, 0xCD) or (self.op & 0xC7 == 0xC7)

    def ends_block(self):
        op = self.op
        return op in (0x18, 0xC3, 0xCD, 0xC9, 0xD9, 0xE9, 0x76, 0x10) or (op == 0xFB and self.ei_handoff) or \
            (op & 0xC7 == 0xC7) or op in ILLEGAL


class Recompiler:
    def __init__(self, rom):
        self.rom = rom
        self.seeds = set()
        self.blocks = {}          # key -> list of Insn
        self.speculative = set()
        self.live_emitted = set() # LIVE_IMM keys that ended up in generated code
        # a live immediate only applies when the ROM really has that instruction there
        # (another revision of the game would have other code at these addresses)
        self.live = {}
        for (bank, addr), (opc, val, expr) in LIVE_IMM.items():
            if opc in ALU_IMM_OPS and rom.byte(bank, addr - 1) == opc and rom.byte(bank, addr) == val:
                self.live[key(bank, addr)] = expr

    # ---------------- discovery ----------------
    def target_key(self, cur_bank, cur_addr, target, known_bank=None):
        if target < 0x4000:
            return (0, target)
        if target < 0x8000:
            if cur_addr >= 0x4000:
                return (cur_bank, target)
            if known_bank is not None:
                return (known_bank % self.rom.nbanks, target)
        return None

    def decode_block(self, k):
        bank, start = k
        insns = []
        addr = start
        known_a = None
        known_bank = None
        after_ei = False
        while len(insns) < MAX_BLOCK_INSNS or after_ei:
            if addr >= region_end(start):
                break
            ins = Insn(self.rom, bank, addr)
            if ins.next > region_end(start):
                break                      # straddles a region boundary -> interpreter
            if ins.op == 0xFB:
                # EI is compiled natively only if the next instruction can be compiled in
                # this block (its 1-instruction delay must not cross a dispatcher boundary)
                nx = ins.next
                if nx >= region_end(start) or Insn(self.rom, bank, nx).next > region_end(start) or \
                        Insn(self.rom, bank, nx).op in (0x76, 0x10, 0xFB) or Insn(self.rom, bank, nx).op in ILLEGAL or \
                        len(insns) + 2 > MAX_BLOCK_INSNS + 1:
                    ins.ei_handoff = True
            insns.append(ins)
            was_ei = ins.op == 0xFB and not ins.ei_handoff
            # crude constant tracking of A, to follow `ld a,N / ld (2000),a` bank switches
            op = ins.op
            if op == 0x3E:
                known_a = ins.b1
            elif op == 0xEA and 0x2000 <= ins.nn < 0x3000 and known_a is not None:
                known_bank = known_a
            elif op == 0xAF:
                known_a = 0
            elif not ins.cb and (op in (0x0A, 0x1A, 0x2A, 0x3A, 0xF0, 0xF2, 0xFA, 0xF1, 0x3C, 0x3D, 0x07, 0x0F,
                                       0x17, 0x1F, 0x27, 0x2F) or 0x78 <= op <= 0x7F or 0x80 <= op <= 0xBF or
                                 op in (0xC6, 0xCE, 0xD6, 0xDE, 0xE6, 0xEE, 0xF6)):
                known_a = None
            elif ins.cb:
                known_a = None
            elif op in (0xC4, 0xCC, 0xD4, 0xDC, 0xCD) or op & 0xC7 == 0xC7:
                known_a = None
            t = ins.branch_target()
            if t is not None:
                tk = self.target_key(bank, start, t, known_bank)
                if tk:
                    self.add_seed(tk, speculative=True)
            if ins.is_call() and not ins.ends_block() or op == 0xCD or op & 0xC7 == 0xC7:
                pass
            if op in (0xC4, 0xCC, 0xD4, 0xDC, 0xCD):
                rk = key(bank, ins.next)
                if ins.next < region_end(start):
                    self.add_seed(rk, speculative=True)
            if ins.ends_block():
                break
            addr = ins.next
            after_ei = was_ei
            if not after_ei and key(bank, addr) in self.seeds and key(bank, addr) != k:
                break                      # fall into another block
        return insns

    def add_seed(self, k, speculative=False):
        if k[1] >= 0x8000:
            return
        if k not in self.seeds:
            self.seeds.add(k)
            self.work.append(k)
            if speculative:
                self.speculative.add(k)

    def discover(self, seeds):
        self.work = []
        for k in seeds:
            self.add_seed(k)
        # first pass registers all seeds before decoding so blocks split at them
        changed = True
        while changed:
            changed = False
            while self.work:
                k = self.work.pop()
                self.blocks[k] = None
            for k in list(self.blocks):
                if self.blocks[k] is None:
                    self.blocks[k] = self.decode_block(k)
                    changed = True
            # blocks decoded before later seeds appeared may run past them; re-split
        for k in self.blocks:
            self.blocks[k] = self.decode_block(k)
        while self.work:   # seeds created by the final pass
            k = self.work.pop()
            self.blocks[k] = self.decode_block(k)

    # ---------------- code generation ----------------
    def gen_block(self, k, insns):
        bank, start = k
        banked = start >= 0x4000
        name = 'b%02X_%04X' % (bank, start)
        out = ['void %s(void)' % name, '{']
        if any(self.is_self_loop(i, start) for i in insns):
            out.append('top:')
        n = len(insns)
        for idx, ins in enumerate(insns):
            last = idx == n - 1
            body, term, wrote_dyn = self.gen_insn(ins, bank, start, banked)
            out.append('    /* %04X */' % ins.addr)
            out.extend('    ' + l for l in body)
            if not term and ins.op == 0xFB:
                pass                              # no IRQ check between EI and the next instruction
            elif not term:
                out.append('    FLUSH();')
                if last:
                    out.append('    R->pc = 0x%04X; return;' % ins.next)
                else:
                    if banked and wrote_dyn:
                        out.append('    if (unlikely(BANK_NOW() != %d)) { R->pc = 0x%04X; return; }' % (bank, ins.next))
                    out.append('    if (unlikely(IRQ_PENDING())) { R->pc = 0x%04X; return; }' % ins.next)
        if insns and not self.terminates(insns[-1]) and False:
            pass
        if not insns:
            out.append('    rc_force_interp = 1; return;')
        out.append('}')
        return name, out

    def terminates(self, ins):
        return ins.ends_block()

    def is_self_loop(self, ins, start):
        t = ins.branch_target()
        return t == start and not ins.is_call()

    def jump(self, target, start):
        if target == start:
            return ['FLUSH();',
                    'if (unlikely(R->vblank_just_occured || IRQ_PENDING())) { R->pc = 0x%04X; return; }' % target,
                    'goto top;']
        return ['R->pc = 0x%04X; FLUSH(); return;' % target]

    def gen_insn(self, ins, bank, start, banked):
        """Returns (lines, terminates, wrote_to_possible_mbc_address)."""
        op, a, b1, nn = ins.op, ins.addr, ins.b1, ins.nn
        nxt = ins.next
        L = []
        dyn = False

        def handoff():
            return ['R->pc = 0x%04X; rc_force_interp = 1; return;' % a]

        if op in ILLEGAL or op in (0x76, 0x10) or (op == 0xFB and ins.ei_handoff):
            return handoff(), True, False
        if op == 0xFB:
            # ime_toggle is never set while compiled code runs, so EI = "IME on after the
            # next instruction starts"; the dispatcher/IRQ check is skipped for one instruction
            # (if IME was already on, EI is a no-op and interrupts are taken right after it)
            return ['FETCH(0x%04X, 0xFB);' % a, 'FLUSH();',
                    'if (R->ime) { if (unlikely(IRQ_PENDING())) { R->pc = 0x%04X; return; } }' % nxt,
                    'R->ime = true;'], False, False

        # operand as a C expression: the ROM byte, or a runtime variable for a live immediate
        imm8 = '0x%02X' % b1
        if op in ALU_IMM_OPS and key(bank, a + 1) in self.live:
            imm8 = self.live[key(bank, a + 1)]
            self.live_emitted.add(key(bank, a + 1))

        L.append('FETCH(0x%04X, 0x%02X);' % (a, op))
        if ins.len >= 2 and not ins.cb:
            L.append('IMM(0x%04X, %s);' % (a + 1, imm8))
        if ins.len >= 3:
            L.append('IMM(0x%04X, 0x%02X);' % (a + 2, ins.b2))

        def src8(i):
            return 'RD(R->hl)' if R8[i] is None else 'R->%s' % R8[i]

        if op == 0x00:
            pass
        elif op & 0xCF == 0x01:
            L.append('R->%s = 0x%04X;' % (R16[op >> 4], nn))
        elif op in (0x02, 0x12):
            L.append('WR(R->%s, R->a);' % R16[op >> 4]); dyn = True
        elif op & 0xCF == 0x03:
            r = R16[op >> 4]; L.append('TICK(R->%s); R->%s++;' % (r, r))
        elif op & 0xCF == 0x0B:
            r = R16[op >> 4]; L.append('TICK(R->%s); R->%s--;' % (r, r))
        elif op & 0xC7 == 0x04:
            r = R8[(op >> 3) & 7]
            if r is None:
                L.append('{ uint8_t v = RD(R->hl); v = op_inc8(v); WR(R->hl, v); }'); dyn = True
            else:
                L.append('R->%s = op_inc8(R->%s);' % (r, r))
        elif op & 0xC7 == 0x05:
            r = R8[(op >> 3) & 7]
            if r is None:
                L.append('{ uint8_t v = RD(R->hl); v = op_dec8(v); WR(R->hl, v); }'); dyn = True
            else:
                L.append('R->%s = op_dec8(R->%s);' % (r, r))
        elif op & 0xC7 == 0x06:
            r = R8[(op >> 3) & 7]
            if r is None:
                L.append('WR(R->hl, 0x%02X);' % b1); dyn = True
            else:
                L.append('R->%s = 0x%02X;' % (r, b1))
        elif op == 0x07: L.append('op_rlca();')
        elif op == 0x0F: L.append('op_rrca();')
        elif op == 0x17: L.append('op_rla();')
        elif op == 0x1F: L.append('op_rra();')
        elif op == 0x08:
            L.append('WR(0x%04X, R->sp & 0xFF); WR(0x%04X, R->sp >> 8);' % (nn, (nn + 1) & 0xFFFF))
            dyn = nn < 0x8000
        elif op & 0xCF == 0x09:
            L.append('NOACC(); op_add_hl(R->%s);' % R16[op >> 4])
        elif op in (0x0A, 0x1A):
            L.append('R->a = RD(R->%s);' % R16[op >> 4])
        elif op == 0x22:
            L.append('{ uint16_t t = R->hl++; WR(t, R->a); }'); dyn = True
        elif op == 0x32:
            L.append('{ uint16_t t = R->hl--; WR(t, R->a); }'); dyn = True
        elif op == 0x2A:
            L.append('{ uint16_t t = R->hl++; R->a = RD(t); }')
        elif op == 0x3A:
            L.append('{ uint16_t t = R->hl--; R->a = RD(t); }')
        elif op == 0x27: L.append('op_daa();')
        elif op == 0x2F: L.append('op_cpl();')
        elif op == 0x37: L.append('op_scf();')
        elif op == 0x3F: L.append('op_ccf();')
        elif op == 0x18:
            t = (nxt + s8(b1)) & 0xFFFF
            L.append('TICK(0x%04X);' % nxt)
            L += self.jump(t, start)
            return L, True, False
        elif op in (0x20, 0x28, 0x30, 0x38):
            t = (nxt + s8(b1)) & 0xFFFF
            L.append('if (%s) {' % CC[(op >> 3) & 3])
            L.append('    TICK(0x%04X);' % t)
            L += ['    ' + x for x in self.jump(t, start)]
            L.append('}')
        elif 0x40 <= op <= 0x7F:
            d, s = (op >> 3) & 7, op & 7
            if R8[d] is None:
                L.append('WR(R->hl, %s);' % src8(s)); dyn = True
            elif d != s:
                L.append('R->%s = %s;' % (R8[d], src8(s)))
        elif 0x80 <= op <= 0xBF:
            L.append('%s(%s);' % (ALU[(op >> 3) & 7], src8(op & 7)))
        elif op in (0xC0, 0xC8, 0xD0, 0xD8):
            L.append('NOACC();')
            L.append('if (%s) {' % CC[(op >> 3) & 3])
            L.append('    { uint16_t lo = RD(R->sp++); uint16_t hi = RD(R->sp++); R->pc = lo | (hi << 8); }')
            L.append('    NOACC(); FLUSH(); return;')
            L.append('}')
        elif op in (0xC9, 0xD9):
            L.append('{ uint16_t lo = RD(R->sp++); uint16_t hi = RD(R->sp++); R->pc = lo | (hi << 8); }')
            L.append('NOACC();')
            if op == 0xD9:
                L.append('R->ime = true;')
            L.append('FLUSH(); return;')
            return L, True, False
        elif op & 0xCF == 0xC1:
            L.append('{ uint16_t v = RD(R->sp++); v |= RD(R->sp++) << 8; R->%s = v; R->af &= 0xFFF0; }'
                     % R16_PUSH[(op >> 4) & 3])
        elif op in (0xC2, 0xCA, 0xD2, 0xDA):
            L.append('if (%s) {' % CC[(op >> 3) & 3])
            L.append('    NOACC();')
            L += ['    ' + x for x in self.jump(nn, start)]
            L.append('}')
        elif op == 0xC3:
            L.append('NOACC();')
            L += self.jump(nn, start)
            return L, True, False
        elif op in (0xC4, 0xCC, 0xD4, 0xDC):
            L.append('if (%s) {' % CC[(op >> 3) & 3])
            L.append('    TICK(R->sp); R->sp--; WR(R->sp, 0x%02X); R->sp--; WR(R->sp, 0x%02X);' % (nxt >> 8, nxt & 0xFF))
            L.append('    R->pc = 0x%04X; FLUSH(); return;' % nn)
            L.append('}')
        elif op == 0xCD:
            L.append('TICK(R->sp); R->sp--; WR(R->sp, 0x%02X); R->sp--; WR(R->sp, 0x%02X);' % (nxt >> 8, nxt & 0xFF))
            L.append('R->pc = 0x%04X; FLUSH(); return;' % nn)
            return L, True, False
        elif op & 0xC7 == 0xC7:
            L.append('TICK(R->sp); R->sp--; WR(R->sp, 0x%02X); R->sp--; WR(R->sp, 0x%02X);' % (nxt >> 8, nxt & 0xFF))
            L.append('R->pc = 0x%04X; FLUSH(); return;' % (op & 0x38))
            return L, True, False
        elif op & 0xCF == 0xC5:
            r = R16_PUSH[(op >> 4) & 3]
            L.append('TICK(R->sp); R->sp--; WR(R->sp, R->%s >> 8); R->sp--; WR(R->sp, R->%s & 0xFF);' % (r, r))
        elif op in ALU_IMM_OPS:
            L.append('%s(%s);' % (ALU[(op >> 3) & 7], imm8))
        elif op == 0xCB:
            cb = b1
            L.append('IMM(0x%04X, 0x%02X);' % (a + 1, cb))
            r = R8[cb & 7]
            grp = cb >> 6
            bit = (cb >> 3) & 7
            if grp == 0:
                fn = CBOPS[bit]
                if r is None:
                    L.append('{ uint8_t v = RD(R->hl); v = %s(v); WR(R->hl, v); }' % fn); dyn = True
                else:
                    L.append('R->%s = %s(R->%s);' % (r, fn, r))
            elif grp == 1:
                L.append('op_bit(%s, 0x%02X);' % (src8(cb & 7), 1 << bit))
            else:
                expr = ('v & 0x%02X' % (~(1 << bit) & 0xFF)) if grp == 2 else ('v | 0x%02X' % (1 << bit))
                if r is None:
                    L.append('{ uint8_t v = RD(R->hl); WR(R->hl, %s); }' % expr); dyn = True
                else:
                    L.append('{ uint8_t v = R->%s; R->%s = %s; }' % (r, r, expr))
        elif op == 0xE0:
            L.append('WR(0xFF%02X, R->a);' % b1)
        elif op == 0xF0:
            L.append('R->a = RD(0xFF%02X);' % b1)
        elif op == 0xE2:
            L.append('WR(0xFF00 + R->c, R->a);')
        elif op == 0xF2:
            L.append('R->a = RD(0xFF00 + R->c);')
        elif op == 0xE8:
            L.append('NOACC(); NOACC();')
            L.append('{ uint16_t sp = R->sp; R->sp += (int8_t)0x%02X; op_sp_flags(sp, (int8_t)0x%02X); }' % (b1, b1))
        elif op == 0xF8:
            L.append('NOACC();')
            L.append('{ R->hl = R->sp + (int8_t)0x%02X; op_sp_flags(R->sp, (int8_t)0x%02X); }' % (b1, b1))
        elif op == 0xE9:
            L.append('R->pc = R->hl; FLUSH(); return;')
            return L, True, False
        elif op == 0xEA:
            L.append('WR(0x%04X, R->a);' % nn); dyn = nn < 0x8000
        elif op == 0xFA:
            L.append('R->a = RD(0x%04X);' % nn)
        elif op == 0xF3:
            L.append('R->ime = false;')
        elif op == 0xF9:
            L.append('R->sp = R->hl; TICK(R->hl);')
        else:
            raise ValueError('unhandled opcode %02X at %04X' % (op, a))
        return L, False, dyn


def load_coverage(paths):
    entries, executed = set(), set()
    for p in paths:
        with open(p) as f:
            for line in f:
                if line.startswith('#'):
                    continue
                parts = line.split()
                if len(parts) != 3:
                    continue
                kind, bank, addr = parts[0], int(parts[1]), int(parts[2], 16)
                k = key(bank, addr)
                executed.add(k)
                if kind == 'E':
                    entries.add(k)
    return entries, executed


def main():
    args = [a for a in sys.argv[1:]]
    report = None
    if '--report' in args:
        i = args.index('--report'); report = args[i + 1]; del args[i:i + 2]
    if len(args) < 2:
        print(__doc__); sys.exit(1)
    rom_path, outdir, covs = args[0], args[1], args[2:]
    data = open(rom_path, 'rb').read()
    sha1 = hashlib.sha1(data).hexdigest()
    rom = Rom(data)
    entries, executed = load_coverage(covs)

    seeds = {(0, 0x100)} | {(0, v) for v in (0x40, 0x48, 0x50, 0x58, 0x60)} | \
            {(0, v) for v in range(0, 0x40, 8)} | entries
    rc = Recompiler(rom)
    rc.discover(sorted(seeds))

    os.makedirs(outdir, exist_ok=True)
    for f in os.listdir(outdir):
        if f.endswith('.c'):
            os.remove(os.path.join(outdir, f))
    by_bank = defaultdict(list)
    for k in sorted(rc.blocks):
        by_bank[k[0]].append(k)
    names = []
    covered = set()
    total_insns = 0
    for bank, keys in sorted(by_bank.items()):
        lines = ['/* generated by tools/recomp.py from the user\'s ROM - do not distribute */',
                 '#include "rc_runtime.h"', '']
        for k in keys:
            insns = rc.blocks[k]
            name, body = rc.gen_block(k, insns)
            names.append((k, name))
            lines += body + ['']
            total_insns += len(insns)
            for ins in insns:
                covered.add(key(k[0], ins.addr))
        with open(os.path.join(outdir, 'bank_%02X.c' % bank), 'w', newline='\n') as f:
            f.write('\n'.join(lines))
    tl = ['/* generated by tools/recomp.py - do not distribute */', '#include "rc_runtime.h"', '']
    tl += ['void %s(void);' % n for _, n in names]
    tl += ['', 'const rc_block_entry rc_blocks[] = {']
    tl += ['    {%d, 0x%04X, %s},' % (k[0], k[1], n) for k, n in names]
    tl += ['};', 'const unsigned rc_block_count = %d;' % len(names), 'const char rc_rom_sha1[] = "%s";' % sha1, '']
    with open(os.path.join(outdir, 'table.c'), 'w', newline='\n') as f:
        f.write('\n'.join(tl))

    traced_covered = len(executed & covered)
    msg = ('ROM %s\nblocks: %d (%d from coverage seeds, %d found statically)\n'
           'instructions recompiled: %d (unique addresses %d)\n'
           'traced instruction addresses: %d, of which recompiled: %d (%.2f%%)\n'
           'live immediates (cheat-adjustable operands): %d of %d found in this ROM, %d recompiled\n'
           % (sha1, len(rc.blocks), len(entries), len(rc.blocks) - len(entries & set(rc.blocks)),
              total_insns, len(covered), len(executed), traced_covered,
              100.0 * traced_covered / max(1, len(executed)),
              len(rc.live), len(LIVE_IMM), len(rc.live_emitted)))
    sys.stdout.write(msg)
    if report:
        with open(report, 'w') as f:
            f.write(msg)


if __name__ == '__main__':
    main()
