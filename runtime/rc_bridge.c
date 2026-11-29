/* rc_bridge.c - compiles SameBoy's SM83 interpreter (used as the fallback CPU)
 * and exposes the cycle-accurate memory access helpers that are `static` inside
 * sm83_cpu.c, so recompiled code performs exactly the same bus accesses at the
 * same T-cycles as the interpreter would.
 *
 * sm83_cpu.c is NOT compiled on its own; this file replaces it in the build. */
#include "sm83_cpu.c"
#include "rc_runtime.h"

void rc_cycle_write(uint16_t addr, uint8_t value)
{
    cycle_write(&rc_gb, addr, value);
}

uint8_t rc_cycle_read_slow(uint16_t addr)
{
    return cycle_read(&rc_gb, addr);
}

void rc_interp_step(void)
{
    GB_cpu_run(&rc_gb);
}
