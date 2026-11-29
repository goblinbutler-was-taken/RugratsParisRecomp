/* Empty block table: used for the interpreter-only tracer build (step 1 of build.ps1). */
#include "rc_runtime.h"

static void rc_unused(void) {}
const rc_block_entry rc_blocks[] = {{0, 0xFFFF, rc_unused}};
const unsigned rc_block_count = 0;
const char rc_rom_sha1[] = "";
