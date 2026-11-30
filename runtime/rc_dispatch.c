/* rc_dispatch.c - block dispatcher, interpreter fallback, coverage logging. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "rc_runtime.h"
#include "rc_dispatch.h"

GB_gameboy_t rc_gb;
int rc_force_interp;
uint8_t rc_walk_speed = RC_WALK_DEFAULT;   /* live immediate, see rc_runtime.h */

static rc_block_fn map_bank0[0x4000];
static rc_block_fn map_banked[RC_ROM_BANKS][0x4000];

bool rc_interp_only;          /* run everything through SameBoy's interpreter */
rc_stats_t rc_stats;

/* --- coverage logging: ROM addresses the interpreter executed --- */
/* bit 0: executed by the interpreter, bit 1: entered via a jump (block seed) */
static uint8_t seen0[0x4000];
static uint8_t seenN[RC_ROM_BANKS][0x4000];
static int prev_valid;
static uint16_t prev_next;
static int prev_bank;

static const uint8_t op_len[256] = {
    1,3,1,1,1,1,2,1,3,1,1,1,1,1,2,1, 2,3,1,1,1,1,2,1,2,1,1,1,1,1,2,1,
    2,3,1,1,1,1,2,1,2,1,1,1,1,1,2,1, 2,3,1,1,1,1,2,1,2,1,1,1,1,1,2,1,
    1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1, 1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,
    1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1, 1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,
    1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1, 1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,
    1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1, 1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,
    1,1,3,3,3,1,2,1,1,1,3,2,3,3,2,1, 1,1,3,1,3,1,2,1,1,1,3,1,3,1,2,1,
    2,1,1,1,1,1,2,1,2,1,3,1,1,1,2,1, 2,1,1,1,1,1,2,1,2,1,3,1,1,1,2,1,
};

static void exec_callback(GB_gameboy_t *gb, uint16_t addr, uint8_t opcode)
{
    (void)gb;
    if (!gb->boot_rom_finished) { prev_valid = 0; return; }
    if (addr >= 0x8000) {
        rc_stats.ram_instructions++;
        prev_valid = 0;
        return;
    }
    int bank = addr < 0x4000 ? -1 : BANK_NOW();
    uint8_t *s = bank < 0 ? &seen0[addr] : &seenN[bank][addr - 0x4000];
    *s |= 1;
    if (!(prev_valid && prev_next == addr && prev_bank == bank)) *s |= 2;
    prev_valid = 1;
    prev_next = addr + op_len[opcode];
    prev_bank = bank;
    rc_stats.rom_interp_instructions++;
}

void rc_init_dispatch(void)
{
    memset(map_bank0, 0, sizeof(map_bank0));
    memset(map_banked, 0, sizeof(map_banked));
    for (unsigned i = 0; i < rc_block_count; i++) {
        const rc_block_entry *e = &rc_blocks[i];
        if (e->addr < 0x4000) map_bank0[e->addr] = e->fn;
        else if (e->addr < 0x8000 && e->bank < RC_ROM_BANKS) map_banked[e->bank][e->addr - 0x4000] = e->fn;
    }
    GB_set_execution_callback(R, exec_callback);
}

static inline rc_block_fn lookup(uint16_t pc)
{
    if (pc < 0x4000) return map_bank0[pc];
    if (pc < 0x8000) return map_banked[BANK_NOW()][pc - 0x4000];
    return NULL;
}

/* One step: one recompiled block, or one interpreted instruction/interrupt.
   Mirrors GB_run() from SameBoy's gb.c. */
FILE *rc_steplog;
static uint32_t forced_hist[0x8000];
void rc_print_forced_hist(FILE *f)
{
    for (int k = 0; k < 8; k++) {
        uint32_t best = 0; int bi = -1;
        for (int i = 0; i < 0x8000; i++) if (forced_hist[i] > best) { best = forced_hist[i]; bi = i; }
        if (bi < 0) break;
        fprintf(f, "  forced at %04X (opcode %02X): %u\n", bi, GB_read_memory(R, bi), best);
        forced_hist[bi] = 0;
    }
}
uint64_t rc_total_cycles;
rc_reason_stats_t rc_reasons;

unsigned rc_step(void)
{
    GB_gameboy_t *gb = R;
    if (unlikely(rc_steplog)) {
        fprintf(rc_steplog, "%llu %04X %04X %04X %04X %04X %04X %d %02X %02X %d\n", (unsigned long long)rc_total_cycles,
                gb->pc, gb->af, gb->bc, gb->de, gb->hl, gb->sp, gb->ime, gb->io_registers[GB_IO_IF], gb->interrupt_enable,
                BANK_NOW());
    }
    gb->vblank_just_occured = false;
    gb->cycles_since_run = 0;

    rc_block_fn fn = NULL;
    bool interp = true;
    if (rc_interp_only) rc_reasons.interp_only++;
    else if (rc_force_interp) { rc_reasons.forced++; if (gb->pc < 0x8000) forced_hist[gb->pc < 0x4000 ? gb->pc : 0x4000 + (gb->pc & 0x3FFF)]++; }
    else if (!gb->boot_rom_finished) rc_reasons.boot++;
    else if (gb->halted || gb->stopped) rc_reasons.halted++;
    else if (gb->ime_toggle || gb->halt_bug) rc_reasons.ei++;
    else if (IRQ_PENDING()) rc_reasons.irq++;
    else interp = false;
    if (!interp && (gb->interrupt_enable & 0x10) && gb->ime) GB_timing_sync(gb);
    if (!interp) {
        fn = lookup(gb->pc);
        if (!fn) {
            interp = true;
            if (gb->pc < 0x8000) rc_stats.misses++;
        }
    }
    if (interp) {
        rc_force_interp = 0;
        rc_interp_step();
        rc_stats.interp_steps++;
    }
    else {
        prev_valid = 0;
        fn();
        rc_stats.blocks_run++;
    }

    if (!(gb->io_registers[GB_IO_IF] & 0x10) && (gb->io_registers[GB_IO_JOYP] & 0x30) != 0x30) {
        gb->joyp_accessed = true;
    }
    rc_total_cycles += gb->cycles_since_run;
    return gb->cycles_since_run;
}

/* Append newly seen interpreted ROM code to a coverage file.
   Format, one per line:  E|X bank addr   (E = entered by a jump: block seed,
   X = executed).  bank is -1 for the fixed bank 0 region. */
int rc_write_coverage(const char *path, bool append)
{
    FILE *f = fopen(path, append ? "a" : "w");
    if (!f) return -1;
    unsigned n = 0;
    for (unsigned a = 0; a < 0x4000; a++) {
        if (seen0[a] & 2) { fprintf(f, "E 0 %04X\n", a); n++; }
        else if (seen0[a] & 1) fprintf(f, "X 0 %04X\n", a);
    }
    for (unsigned b = 0; b < RC_ROM_BANKS; b++) {
        for (unsigned a = 0; a < 0x4000; a++) {
            uint8_t s = seenN[b][a];
            if (s & 2) { fprintf(f, "E %u %04X\n", b, a + 0x4000); n++; }
            else if (s & 1) fprintf(f, "X %u %04X\n", b, a + 0x4000);
        }
    }
    fclose(f);
    return (int)n;
}

unsigned rc_count_seen(void)
{
    unsigned n = 0;
    for (unsigned a = 0; a < 0x4000; a++) n += seen0[a] != 0;
    for (unsigned b = 0; b < RC_ROM_BANKS; b++)
        for (unsigned a = 0; a < 0x4000; a++) n += seenN[b][a] != 0;
    return n;
}
