#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    uint64_t blocks_run;              /* recompiled blocks executed */
    uint64_t interp_steps;            /* interpreter steps (instructions, IRQ entries, halt ticks) */
    uint64_t rom_interp_instructions; /* ROM instructions the interpreter had to run */
    uint64_t ram_instructions;        /* instructions executed from RAM/HRAM (always interpreted) */
    uint64_t misses;                  /* dispatches to a ROM address with no recompiled block */
} rc_stats_t;

typedef struct { uint64_t interp_only, forced, boot, halted, ei, irq; } rc_reason_stats_t;
extern rc_reason_stats_t rc_reasons;
extern FILE *rc_steplog;
extern uint64_t rc_total_cycles;
extern bool rc_interp_only;
extern rc_stats_t rc_stats;

void rc_init_dispatch(void);
unsigned rc_step(void);
int rc_write_coverage(const char *path, bool append);
unsigned rc_count_seen(void);
void rc_print_forced_hist(FILE *f);
