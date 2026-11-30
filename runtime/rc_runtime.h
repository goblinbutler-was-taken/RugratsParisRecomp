/* rc_runtime.h - helpers used by recompiled (generated) SM83 code.
 *
 * Every helper mirrors the equivalent code path in SameBoy's sm83_cpu.c so a
 * recompiled instruction performs the same bus accesses at the same T-cycle
 * offsets as SameBoy's interpreter. That keeps PPU/APU/timer behaviour
 * identical, and lets us diff recompiled runs against interpreted runs. */
#pragma once
#ifndef GB_INTERNAL
#define GB_INTERNAL
#endif
#include "gb.h"

extern GB_gameboy_t rc_gb;
#define R (&rc_gb)

typedef void (*rc_block_fn)(void);
typedef struct { uint8_t bank; uint16_t addr; rc_block_fn fn; } rc_block_entry;

/* Provided by generated code (or gen_empty.c for the tracer build). */
extern const rc_block_entry rc_blocks[];
extern const unsigned rc_block_count;
extern const char rc_rom_sha1[];      /* SHA-1 of the ROM the code was generated from */

/* bridge (rc_bridge.c) */
void rc_cycle_write(uint16_t addr, uint8_t value);
void rc_interp_step(void);

/* dispatcher flag: run the next instruction in the interpreter */
extern int rc_force_interp;

/* Live immediates (tools/recomp.py, LIVE_IMM): operands a cheat can change while the
   game runs. The generated code reads these instead of the ROM constant; with the
   default value they are the ROM bytes, so an unmodified run matches the interpreter.
   Tommy's walking speed in px per step: `add a,$03` at 00:2301 (ground, right),
   `add a,$FD` at 00:2356 (ground, left), `add a,$03` at 00:26EB (air, right) and
   `sub $03` at 00:2724 (air, left). */
#define RC_WALK_DEFAULT 3
extern uint8_t rc_walk_speed;
#define RC_WALK_POS rc_walk_speed
#define RC_WALK_NEG ((uint8_t)(0u - rc_walk_speed))
/* In the air the game adds the conveyor momentum C045 (0, +2 or -2) to the operand with
   8-bit maths that only works while the sum still points the way the player pushes;
   the original 3 just satisfies that. Below 3 it would wrap X by 256 px, so a slow
   speed falls back to 3 for as long as Tommy carries momentum. */
#define RC_WALK_AIR ((uint8_t)(rc_walk_speed < RC_WALK_DEFAULT && rc_gb.ram[0x045] ? RC_WALK_DEFAULT : rc_walk_speed))

#define FZ GB_ZERO_FLAG
#define FN GB_SUBTRACT_FLAG
#define FH GB_HALF_CARRY_FLAG
#define FC GB_CARRY_FLAG

#define RC_ROM_BANKS 64
#define RC_BANK_MASK (RC_ROM_BANKS - 1)

static inline void rc_adv(void)
{
    if (R->pending_cycles) GB_advance_cycles(R, R->pending_cycles);
}

/* the CPU put a byte from the cartridge bus on the data bus (open-bus model) */
static inline void rc_bus(uint8_t v)
{
    if (unlikely(R->returned_open_bus)) R->returned_open_bus = false;
    else {
        R->data_bus = v;
        R->data_bus_decay_countdown = R->data_bus_decay;
    }
}

/* opcode fetch: pending_cycles is always 0 at an instruction boundary */
static inline void FETCH(uint16_t a, uint8_t v)
{
    R->address_bus = a;
    rc_bus(v);
    R->pending_cycles = 4;
    if (unlikely(R->hdma_on)) GB_hdma_run(R);
}

/* operand byte fetch from ROM (value known at recompile time) */
static inline void IMM(uint16_t a, uint8_t v)
{
    rc_adv();
    R->address_bus = a;
    rc_bus(v);
    R->pending_cycles = 4;
}

static inline uint8_t RD(uint16_t addr)
{
    rc_adv();
    R->address_bus = addr;
    uint8_t ret = GB_read_memory(R, addr);
    R->pending_cycles = 4;
    return ret;
}

#define WR(addr, v) rc_cycle_write((uint16_t)(addr), (uint8_t)(v))

static inline void NOACC(void) { R->pending_cycles += 4; }

/* internal M-cycle that only puts a 16-bit register on the address bus
   (SameBoy's cycle_oam_bug; the OAM bug itself does not exist on CGB) */
static inline void TICK(uint16_t a)
{
    rc_adv();
    R->address_bus = a;
    R->pending_cycles = 4;
}

static inline void FLUSH(void)
{
    rc_adv();
    R->pending_cycles = 0;
}

#define IRQ_PENDING() (R->ime && (R->interrupt_enable & R->io_registers[GB_IO_IF] & 0x1F))
#define BANK_NOW() (R->mbc_rom_bank & RC_BANK_MASK)

/* ---------- ALU (copied semantics from sm83_cpu.c) ---------- */
static inline void op_add(uint8_t value)
{
    uint8_t a = R->af >> 8;
    R->af = (a + value) << 8;
    if ((uint8_t)(a + value) == 0) R->af |= FZ;
    if ((a & 0xF) + (value & 0xF) > 0x0F) R->af |= FH;
    if (((unsigned)a) + ((unsigned)value) > 0xFF) R->af |= FC;
}
static inline void op_adc(uint8_t value)
{
    uint8_t a = R->af >> 8, carry = (R->af & FC) != 0;
    R->af = (a + value + carry) << 8;
    if ((uint8_t)(a + value + carry) == 0) R->af |= FZ;
    if ((a & 0xF) + (value & 0xF) + carry > 0x0F) R->af |= FH;
    if (((unsigned)a) + ((unsigned)value) + carry > 0xFF) R->af |= FC;
}
static inline void op_sub(uint8_t value)
{
    uint8_t a = R->af >> 8;
    R->af = ((a - value) << 8) | FN;
    if (a == value) R->af |= FZ;
    if ((a & 0xF) < (value & 0xF)) R->af |= FH;
    if (a < value) R->af |= FC;
}
static inline void op_sbc(uint8_t value)
{
    uint8_t a = R->af >> 8, carry = (R->af & FC) != 0;
    R->af = (((uint8_t)(a - value - carry)) << 8) | FN;
    if ((uint8_t)(a - value - carry) == 0) R->af |= FZ;
    if ((a & 0xF) < (value & 0xF) + carry) R->af |= FH;
    if (((unsigned)a) - ((unsigned)value) - carry > 0xFF) R->af |= FC;
}
static inline void op_and(uint8_t value)
{
    uint8_t a = R->af >> 8;
    R->af = ((a & value) << 8) | FH;
    if ((a & value) == 0) R->af |= FZ;
}
static inline void op_xor(uint8_t value)
{
    uint8_t a = R->af >> 8;
    R->af = (a ^ value) << 8;
    if ((a ^ value) == 0) R->af |= FZ;
}
static inline void op_or(uint8_t value)
{
    uint8_t a = R->af >> 8;
    R->af = (a | value) << 8;
    if ((a | value) == 0) R->af |= FZ;
}
static inline void op_cp(uint8_t value)
{
    uint8_t a = R->af >> 8;
    R->af &= 0xFF00;
    R->af |= FN;
    if (a == value) R->af |= FZ;
    if ((a & 0xF) < (value & 0xF)) R->af |= FH;
    if (a < value) R->af |= FC;
}
static inline uint8_t op_inc8(uint8_t v)
{
    v++;
    R->af &= ~(FN | FZ | FH);
    if ((v & 0x0F) == 0) R->af |= FH;
    if (v == 0) R->af |= FZ;
    return v;
}
static inline uint8_t op_dec8(uint8_t v)
{
    v--;
    R->af &= ~(FZ | FH);
    R->af |= FN;
    if ((v & 0x0F) == 0x0F) R->af |= FH;
    if (v == 0) R->af |= FZ;
    return v;
}
static inline void op_add_hl(uint16_t rr)
{
    uint16_t hl = R->hl;
    R->hl = hl + rr;
    R->af &= ~(FN | FC | FH);
    if (((hl & 0xFFF) + (rr & 0xFFF)) & 0x1000) R->af |= FH;
    if (((unsigned)hl + (unsigned)rr) & 0x10000) R->af |= FC;
}
static inline void op_rlca(void)
{
    bool carry = (R->af & 0x8000) != 0;
    R->af = (R->af & 0xFF00) << 1;
    if (carry) R->af |= FC | 0x0100;
}
static inline void op_rla(void)
{
    bool bit7 = (R->af & 0x8000) != 0, carry = (R->af & FC) != 0;
    R->af = (R->af & 0xFF00) << 1;
    if (carry) R->af |= 0x0100;
    if (bit7) R->af |= FC;
}
static inline void op_rrca(void)
{
    bool carry = (R->af & 0x100) != 0;
    R->af = (R->af >> 1) & 0xFF00;
    if (carry) R->af |= FC | 0x8000;
}
static inline void op_rra(void)
{
    bool bit1 = (R->af & 0x0100) != 0, carry = (R->af & FC) != 0;
    R->af = (R->af >> 1) & 0xFF00;
    if (carry) R->af |= 0x8000;
    if (bit1) R->af |= FC;
}
static inline void op_daa(void)
{
    int16_t result = R->af >> 8;
    R->af &= ~(0xFF00 | FZ);
    if (R->af & FN) {
        if (R->af & FH) result = (result - 0x06) & 0xFF;
        if (R->af & FC) result -= 0x60;
    }
    else {
        if ((R->af & FH) || (result & 0x0F) > 0x09) result += 0x06;
        if ((R->af & FC) || result > 0x9F) result += 0x60;
    }
    if ((result & 0xFF) == 0) R->af |= FZ;
    if ((result & 0x100) == 0x100) R->af |= FC;
    R->af &= ~FH;
    R->af |= result << 8;
}
static inline void op_cpl(void) { R->af ^= 0xFF00; R->af |= FH | FN; }
static inline void op_scf(void) { R->af |= FC; R->af &= ~(FH | FN); }
static inline void op_ccf(void) { R->af ^= FC; R->af &= ~(FH | FN); }

/* CB-prefixed rotate/shift: return result, set flags (Z from result, N=H=0) */
static inline uint8_t cb_fin(uint8_t res, bool carry)
{
    R->af &= 0xFF00;
    if (carry) R->af |= FC;
    if (res == 0) R->af |= FZ;
    return res;
}
static inline uint8_t op_rlc(uint8_t v) { return cb_fin((uint8_t)((v << 1) | (v >> 7)), v & 0x80); }
static inline uint8_t op_rrc(uint8_t v) { return cb_fin((uint8_t)((v >> 1) | (v << 7)), v & 1); }
static inline uint8_t op_rl(uint8_t v)  { bool c = (R->af & FC) != 0; return cb_fin((uint8_t)((v << 1) | c), v & 0x80); }
static inline uint8_t op_rr(uint8_t v)  { bool c = (R->af & FC) != 0; return cb_fin((uint8_t)((v >> 1) | (c << 7)), v & 1); }
static inline uint8_t op_sla(uint8_t v) { return cb_fin((uint8_t)(v << 1), v & 0x80); }
static inline uint8_t op_sra(uint8_t v) { return cb_fin((uint8_t)((v >> 1) | (v & 0x80)), v & 1); }
static inline uint8_t op_srl(uint8_t v) { return cb_fin((uint8_t)(v >> 1), v & 1); }
static inline uint8_t op_swap(uint8_t v){ return cb_fin((uint8_t)((v >> 4) | (v << 4)), false); }
static inline void op_bit(uint8_t v, uint8_t mask)
{
    R->af &= 0xFF00 | FC;
    R->af |= FH;
    if (!(mask & v)) R->af |= FZ;
}

/* add sp,e / ld hl,sp+e flag computation */
static inline void op_sp_flags(uint16_t sp, int16_t offset)
{
    R->af &= 0xFF00;
    if ((sp & 0xF) + (offset & 0xF) > 0xF) R->af |= FH;
    if ((sp & 0xFF) + (offset & 0xFF) > 0xFF) R->af |= FC;
}
