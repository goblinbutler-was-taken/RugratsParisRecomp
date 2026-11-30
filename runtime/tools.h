/* tools.h - debug/research overlays, viewers and quality-of-life features. */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <SDL.h>
#include "rc_runtime.h"

typedef struct {
    bool collision;     /* F8: level collision overlay */
    bool sprites;       /* F3: sprite (OAM) boxes */
    bool info;          /* F4: info panel */
    bool help;          /* F1 */
    bool viewer;        /* F2: tiles / maps / level window */
    bool hide_sprites;  /* F9 */
    bool hide_bg;       /* F10 */
} tools_flags_t;

extern tools_flags_t tools;

/* Level/collision info decoded from the game's RAM (platform stages). */
typedef struct {
    bool valid;
    uint8_t bank, width;
    unsigned rows;
    uint16_t row0;          /* ROM address of map row 0 (in `bank`) */
    unsigned cam_row, cam_col, fine_x, fine_y;
} level_info_t;

bool level_info(level_info_t *li);
uint8_t level_metatile(const level_info_t *li, unsigned row, unsigned col);
uint8_t level_solid_type(uint8_t metatile);    /* D500 table */
uint8_t level_special_type(uint8_t metatile);  /* D600 table */

/* Composite enabled overlays onto a 160x144 ARGB frame (used for window and screenshots). */
void tools_compose(uint32_t *dst, const uint32_t *src);
/* Text/legend overlays drawn in window pixels over the game rect. */
void tools_draw_text_overlays(SDL_Renderer *ren, SDL_Rect game, double fps);
/* Separate viewer window */
void tools_viewer_update(void);
void tools_viewer_event(SDL_Event *e);
void tools_shutdown(void);
bool tools_parse_overlays(const char *list);   /* "collision,sprites" for headless runs */


typedef struct { bool energy, timer, retries, tickets, invincible, items, moonjump, airjump; } tools_cheats_t;
void tools_set_buttons(unsigned mask);   /* the frame's Game Boy buttons (bit 5 = B) */
const char *tools_level_select_step(int dir);   /* PgUp/PgDn on the briefing screen */
extern tools_cheats_t cheats;
void tools_cheats_update(void);            /* call after changing `cheats` */

/* Walking speed in px per step (the game's own is 3; a stage steps every third frame).
   The speed is an operand in the game's code, not a RAM value: recompiled code reads
   rc_walk_speed, and the interpreter gets it through the read filter below.
   Range: walls and slopes hold up to at least 12 (docs/reverse-engineering.md), but the
   camera scrolls at most 8 px per step. At 6 Tommy still has look-ahead; at 8 he has
   none and above that he leaves the screen, where the game freezes objects. 0 would
   corrupt X (the leftward add would borrow 256 px for nothing). */
#define WALK_SPEED_MIN 1
#define WALK_SPEED_MAX 6
bool tools_walk_speed_available(void);     /* false if this ROM has other code at those addresses */
int tools_set_walk_speed(int px);          /* clamps to MIN..MAX; returns the speed now in effect */
int tools_walk_speed(void);
/* SameBoy read callback that substitutes the walking-speed operands. tools.c installs it
   while the speed is not 3; a caller with its own read callback sets tools_own_read_cb
   and calls this from that callback instead. */
uint8_t tools_read_filter(GB_gameboy_t *gb, uint16_t addr, uint8_t data);
extern bool tools_own_read_cb;
void tools_warp_to(int anchor_x, int anchor_y);
void tools_warp_to_cell(unsigned col, unsigned row);
void tools_frame(void);                    /* once per frame: advances a warp */
bool tools_warping(void);