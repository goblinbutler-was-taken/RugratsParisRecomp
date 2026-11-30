/* tools.h - debug/research overlays, viewers and quality-of-life features. */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <SDL.h>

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
void tools_warp_to(int anchor_x, int anchor_y);
void tools_warp_to_cell(unsigned col, unsigned row);
void tools_frame(void);                    /* once per frame: advances a warp */
bool tools_warping(void);