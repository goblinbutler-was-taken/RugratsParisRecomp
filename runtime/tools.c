/* tools.c - collision overlay, sprite boxes, info/help text, tiles+maps+level viewer window. */
#include <stdio.h>
#include <string.h>
#include "rc_runtime.h"
#include "rc_dispatch.h"
#include "tools.h"
#include "text.h"

tools_flags_t tools;

/* ---------------- game RAM access ---------------- */
static uint8_t wram(uint16_t addr)
{
    if (addr >= 0xFF80) return R->hram[addr - 0xFF80];
    if (addr < 0xD000) return R->ram[addr - 0xC000];
    /* the level tables (D300-D6FF) live in WRAM bank 1, whatever bank is mapped right now */
    return R->ram[1 * 0x1000 + (addr - 0xD000)];
}

static uint8_t rom_byte(uint8_t bank, uint16_t addr)
{
    size_t off = addr < 0x4000 ? addr : (size_t)bank * 0x4000 + (addr - 0x4000);
    return off < R->rom_size ? R->rom[off] : 0;
}

/* Reverse-engineered (see docs/reverse-engineering.md):
   C1C5 = ROM bank holding the level map, FFA9 = map width in 16x16 metatiles,
   D300/D400[row+1] = row pointer lo/hi, C117/C118 = map address of the camera's
   top-left metatile, C11A/C119 low nibbles = fine scroll X/Y,
   D500[metatile] = solidity type, D600[metatile] = special type. */
bool level_info(level_info_t *li)
{
    memset(li, 0, sizeof(*li));
    li->bank = wram(0xC1C5);
    li->width = wram(0xFFA9);
    if (li->bank == 0 || li->bank >= RC_ROM_BANKS || li->width < 10 || li->width > 128) return false;
    li->row0 = wram(0xD301) | (wram(0xD401) << 8);
    if (li->row0 < 0x4000 || li->row0 >= 0x8000) return false;
    unsigned rows = 1;
    while (rows < 254) {
        uint16_t p = wram(0xD301 + rows) | (wram(0xD401 + rows) << 8);
        if (p != (uint16_t)(li->row0 + rows * li->width)) break;
        rows++;
    }
    if (rows < 9) return false;
    li->rows = rows;
    uint16_t cam = wram(0xC117) | (wram(0xC118) << 8);
    if (cam < li->row0) return false;
    unsigned rel = cam - li->row0;
    li->cam_row = rel / li->width;
    li->cam_col = rel % li->width;
    if (li->cam_row >= rows) return false;
    li->fine_x = wram(0xC11A) & 15;
    li->fine_y = wram(0xC119) & 15;
    li->valid = true;
    return true;
}

uint8_t level_metatile(const level_info_t *li, unsigned row, unsigned col)
{
    return rom_byte(li->bank, (uint16_t)(li->row0 + row * li->width + col));
}
uint8_t level_solid_type(uint8_t mt) { return wram(0xD500 + mt); }
uint8_t level_special_type(uint8_t mt) { return wram(0xD600 + mt); }

/* colour for a cell, 0 = none */
static uint32_t cell_color(uint8_t mt)
{
    uint8_t t = level_solid_type(mt), s = level_special_type(mt);
    switch (t) {
        case 1: return 0xFFE02828;          /* solid */
        case 7: return 0xFF28C828;          /* one-way platform (stand on top, pass through) */
        case 14: case 15: case 16: case 17: return 0xFF3C3CFF;  /* slopes */
    }
    switch (s) {
        case 0: return 0;
        case 2: return 0xFFF0DC00;
        case 4: return 0xFFFF00FF;
        case 5: return 0xFF00E6E6;
        case 6: return 0xFFFF8C00;
        case 7: return 0xFF963CFF;
        default: return 0xFFFFFFFF;
    }
}

static inline uint32_t blend(uint32_t a, uint32_t b)
{
    return 0xFF000000u | ((((a >> 16) & 0xFF) + ((b >> 16) & 0xFF)) / 2) << 16 |
           ((((a >> 8) & 0xFF) + ((b >> 8) & 0xFF)) / 2) << 8 | (((a & 0xFF) + (b & 0xFF)) / 2);
}

static void rect_outline(uint32_t *dst, int x, int y, int w, int h, uint32_t c)
{
    for (int i = x; i < x + w; i++) {
        if (i < 0 || i >= 160) continue;
        if (y >= 0 && y < 144) dst[y * 160 + i] = c;
        if (y + h - 1 >= 0 && y + h - 1 < 144) dst[(y + h - 1) * 160 + i] = c;
    }
    for (int j = y; j < y + h; j++) {
        if (j < 0 || j >= 144) continue;
        if (x >= 0 && x < 160) dst[j * 160 + x] = c;
        if (x + w - 1 >= 0 && x + w - 1 < 160) dst[j * 160 + x + w - 1] = c;
    }
}

void tools_compose(uint32_t *dst, const uint32_t *src)
{
    memcpy(dst, src, 160 * 144 * 4);
    if (tools.collision) {
        level_info_t li;
        if (level_info(&li)) {
            /* the playfield is the top 128 lines; the HUD (window layer) covers the rest */
            unsigned field_h = (R->io_registers[GB_IO_LCDC] & 0x20) && R->io_registers[GB_IO_WY] < 144 ?
                               R->io_registers[GB_IO_WY] : 144;
            for (unsigned sy = 0; sy < field_h; sy++) {
                unsigned cy = (sy + li.fine_y) / 16, row = li.cam_row + cy;
                if (row >= li.rows) continue;
                for (unsigned sx = 0; sx < 160; sx++) {
                    unsigned cx = (sx + li.fine_x) / 16, col = li.cam_col + cx;
                    if (col >= li.width) continue;
                    uint32_t c = cell_color(level_metatile(&li, row, col));
                    if (!c) continue;
                    bool edge = ((sx + li.fine_x) & 15) == 0 || ((sy + li.fine_y) & 15) == 0;
                    dst[sy * 160 + sx] = edge ? c : blend(dst[sy * 160 + sx], c);
                }
            }
        }
    }
    if (tools.sprites) {
        bool tall = R->io_registers[GB_IO_LCDC] & 4;
        for (int i = 0; i < 40; i++) {
            int y = R->oam[i * 4] - 16, x = R->oam[i * 4 + 1] - 8;
            if (R->oam[i * 4] == 0 || R->oam[i * 4] >= 160 || R->oam[i * 4 + 1] == 0 || R->oam[i * 4 + 1] >= 168) continue;
            rect_outline(dst, x, y, 8, tall ? 16 : 8, 0xFFFFFF00);
        }
    }
}

/* ---------------- text overlays ---------------- */
static const char *help_text =
    "F1  this help              F2  tiles / maps / level viewer\n"
    "F3  sprite boxes           F4  info panel\n"
    "F5  save state             F7  load state      1-9 state slot\n"
    "F6  cheats on/off: energy, timer, retries, tickets, invincible, items + cheats.txt\n"
    "Home moon jump + mid-air jump (hold / tap B)\n"
    "End  walking speed: 3 (normal), 4, 5, 6, 1, 2 px per step   Shift+End: back one\n"
    "PgUp/PgDn on a stage briefing screen: level select\n"
    "F8  collision overlay      F9  hide sprites    F10 hide background\n"
    "F11 fullscreen             F12 screenshot\n"
    "F2 viewer: click the level map to warp there\n"
    "Tab fast-forward           hold R  rewind      Esc quit\n"
    "\nCollision: red solid, green one-way platform, blue slope,\n"
    "yellow/cyan/magenta/orange/purple = special tile types";

void tools_draw_text_overlays(SDL_Renderer *ren, SDL_Rect game, double fps)
{
    int px = game.w / 60;
    if (px < 10) px = 10;
    SDL_Color white = {255, 255, 255, 255}, yellow = {255, 230, 80, 255};
    int y = game.y + 4;
    if (tools.help) {
        SDL_SetRenderDrawBlendMode(ren, SDL_BLENDMODE_BLEND);
        SDL_SetRenderDrawColor(ren, 0, 0, 0, 170);
        SDL_RenderFillRect(ren, &game);
        y += text_draw(ren, game.x + 8, y, help_text, white, px);
    }
    if (tools.info) {
        char buf[512];
        level_info_t li;
        bool ok = level_info(&li);
        uint64_t tot = rc_stats.blocks_run + rc_stats.interp_steps;
        int n = snprintf(buf, sizeof buf, "%.0f fps   %.1f%% recompiled dispatch   misses %llu   walk %d px\n",
                         fps, tot ? 100.0 * rc_stats.blocks_run / tot : 0.0, (unsigned long long)rc_stats.misses,
                         tools_walk_speed());
        if (ok) {
            n += snprintf(buf + n, sizeof buf - n,
                          "level map bank %02X  %ux%u metatiles\ncamera metatile (%u,%u) fine %u,%u\n"
                          "pos? FFA3=%04X FFA5=%04X  ROM bank %02X  WRAM bank %u",
                          li.bank, li.width, li.rows, li.cam_col, li.cam_row, li.fine_x, li.fine_y,
                          wram(0xFFA3) | wram(0xFFA4) << 8, wram(0xFFA5) | wram(0xFFA6) << 8,
                          R->mbc_rom_bank & 63, R->cgb_ram_bank);
        }
        else {
            n += snprintf(buf + n, sizeof buf - n, "(no platform-stage level map active)\nROM bank %02X  WRAM bank %u",
                          R->mbc_rom_bank & 63, R->cgb_ram_bank);
        }
        text_draw(ren, game.x + 6, game.y + game.h - px * 6, buf, yellow, px);
    }
}

/* ---------------- viewer window ---------------- */
static SDL_Window *vwin;
static SDL_Renderer *vren;
static SDL_Texture *t_tiles, *t_map0, *t_map1, *t_level;
static uint32_t tiles_px[256 * 192], map_px[256 * 256];
static uint32_t *level_px;
static unsigned level_w, level_h;
static SDL_Rect level_rect; static unsigned level_scale;
#define VW 1180
#define VH 860

static void viewer_open(void)
{
    vwin = SDL_CreateWindow("Rugrats in Paris - tiles, maps and level collision", SDL_WINDOWPOS_UNDEFINED, SDL_WINDOWPOS_UNDEFINED,
                            VW, VH, SDL_WINDOW_RESIZABLE);
    vren = SDL_CreateRenderer(vwin, -1, SDL_RENDERER_ACCELERATED);
    SDL_RenderSetLogicalSize(vren, VW, VH);
    t_tiles = SDL_CreateTexture(vren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, 256, 192);
    t_map0 = SDL_CreateTexture(vren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, 256, 256);
    t_map1 = SDL_CreateTexture(vren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, 256, 256);
}

static void viewer_close(void)
{
    if (t_level) SDL_DestroyTexture(t_level);
    t_level = NULL; level_w = level_h = 0;
    if (vren) SDL_DestroyRenderer(vren);
    if (vwin) SDL_DestroyWindow(vwin);
    vwin = NULL; vren = NULL;
}

void tools_viewer_event(SDL_Event *e)
{
    if (e->type == SDL_MOUSEBUTTONDOWN && vwin && e->button.windowID == SDL_GetWindowID(vwin) && level_scale) {
        /* logical coordinates (the viewer uses a logical size) */
        int x = e->button.x, y = e->button.y;
        if (x >= level_rect.x && y >= level_rect.y && x < level_rect.x + level_rect.w && y < level_rect.y + level_rect.h)
            tools_warp_to_cell((x - level_rect.x) / level_scale, (y - level_rect.y) / level_scale);
    }
    if (e->type == SDL_WINDOWEVENT && e->window.event == SDL_WINDOWEVENT_CLOSE && vwin &&
        e->window.windowID == SDL_GetWindowID(vwin)) {
        tools.viewer = false;
    }
}

void tools_viewer_update(void)
{
    if (!tools.viewer) { if (vwin) viewer_close(); return; }
    if (!vwin) viewer_open();
    SDL_Color white = {255, 255, 255, 255};
    SDL_SetRenderDrawColor(vren, 24, 24, 30, 255);
    SDL_RenderClear(vren);

    GB_draw_tileset(R, tiles_px, GB_PALETTE_BACKGROUND, 0);
    SDL_UpdateTexture(t_tiles, NULL, tiles_px, 256 * 4);
    SDL_Rect r1 = {10, 26, 512, 384};
    SDL_RenderCopy(vren, t_tiles, NULL, &r1);
    text_draw(vren, 10, 6, "VRAM tiles (bank 0 | bank 1), BG palette 0", white, 14);

    GB_draw_tilemap(R, map_px, GB_PALETTE_AUTO, 0, GB_MAP_9800, GB_TILESET_AUTO);
    SDL_UpdateTexture(t_map0, NULL, map_px, 256 * 4);
    GB_draw_tilemap(R, map_px, GB_PALETTE_AUTO, 0, GB_MAP_9C00, GB_TILESET_AUTO);
    SDL_UpdateTexture(t_map1, NULL, map_px, 256 * 4);
    SDL_Rect r2 = {10, 440, 256, 256}, r3 = {276, 440, 256, 256};
    SDL_RenderCopy(vren, t_map0, NULL, &r2);
    SDL_RenderCopy(vren, t_map1, NULL, &r3);
    /* visible area on the 9800 map */
    SDL_SetRenderDrawColor(vren, 255, 255, 0, 255);
    int scx = R->io_registers[GB_IO_SCX], scy = R->io_registers[GB_IO_SCY];
    for (int dx = 0; dx <= 256; dx += 256) for (int dy = 0; dy <= 256; dy += 256) {
        SDL_Rect v = {r2.x + scx - dx, r2.y + scy - dy, 160, 144};
        SDL_RenderSetClipRect(vren, &r2);
        SDL_RenderDrawRect(vren, &v);
        SDL_RenderSetClipRect(vren, NULL);
    }
    text_draw(vren, 10, 420, "BG map 9800 (yellow = screen)      map 9C00 (window/HUD)", white, 14);

    level_info_t li;
    int lx = 560;
    if (level_info(&li)) {
        unsigned S = (VH - 60) / li.rows;
        if (S < 2) S = 2;
        if (S > 12) S = 12;
        if (!t_level || level_w != li.width || level_h != li.rows) {
            if (t_level) SDL_DestroyTexture(t_level);
            level_w = li.width; level_h = li.rows;
            t_level = SDL_CreateTexture(vren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, level_w, level_h);
            level_px = SDL_realloc(level_px, level_w * level_h * 4);
        }
        for (unsigned r = 0; r < li.rows; r++) for (unsigned c = 0; c < li.width; c++) {
            uint8_t mt = level_metatile(&li, r, c);
            uint32_t col = cell_color(mt);
            level_px[r * level_w + c] = col ? col : (mt ? 0xFF4A4A55 : 0xFF26262E);
        }
        SDL_UpdateTexture(t_level, NULL, level_px, level_w * 4);
        SDL_Rect lr = {lx, 26, (int)(li.width * S), (int)(li.rows * S)};
        if (lr.x + lr.w > VW - 10) { S = (VW - 10 - lx) / li.width; lr.w = li.width * S; lr.h = li.rows * S; }
        SDL_RenderCopy(vren, t_level, NULL, &lr);
        level_rect = lr; level_scale = S;
        SDL_SetRenderDrawColor(vren, 255, 255, 255, 255);
        SDL_Rect cam = {lr.x + (int)(li.cam_col * S), lr.y + (int)(li.cam_row * S), (int)(10 * S), (int)(8 * S)};
        SDL_RenderDrawRect(vren, &cam);
        char t[160];
        snprintf(t, sizeof t, "Level collision: bank %02X, %ux%u (white = camera, click = warp)", li.bank, li.width, li.rows);
        text_draw(vren, lx, 6, t, white, 14);
        text_draw(vren, lx + lr.w + 12, 30,
                  "red   solid\ngreen one-way\nblue  slope\nyellow special 2\nmagenta special 4\ncyan  special 5\norange special 6\npurple special 7",
                  white, 14);
    }
    else {
        text_draw(vren, lx, 6, "No platform-stage level map active", white, 14);
    }
    SDL_RenderPresent(vren);
}

bool tools_parse_overlays(const char *list)
{
    if (strstr(list, "collision")) tools.collision = true;
    if (strstr(list, "sprites")) tools.sprites = true;
    return true;
}

void tools_shutdown(void)
{
    viewer_close();
    text_shutdown();
}


/* ---------------- built-in cheats (docs/reverse-engineering.md) ----------------
   Implemented with SameBoy's write callback, which can veto a write. Recompiled code
   writes memory through the same path, so this works in both builds. The callback is
   only installed while a cheat is on, so normal runs stay frame-identical. */
tools_cheats_t cheats;
static int warp_active; static int warp_x, warp_y, warp_hold;

static bool cheat_write_cb(GB_gameboy_t *gb, uint16_t addr, uint8_t value)
{
    if (cheats.energy && addr == 0xC04E) {
        uint8_t old = gb->ram[0x04E];
        if (value < old && old <= 8) return false;      /* no energy loss */
    }
    return true;
}

/* Walking speed. Tommy's speed is not in RAM: it is the operand of four instructions in
   bank 0 (docs/reverse-engineering.md). Recompiled code reads rc_walk_speed in their
   place (tools/recomp.py, LIVE_IMM). The interpreter runs the same instructions from
   ROM - always in the interpreter edition and with --interp, and in the recompiled
   build whenever an interrupt returns into the middle of a block - so its operand
   fetches are answered here. Both paths then see the same byte at the same cycle.
     addr    instruction     meaning              value
     2302    add a,$03       ground, right        +speed
     2357    add a,$FD       ground, left         -speed (the high byte, adc a,$FF, is unchanged)
     26EC    add a,$03       air, right           +speed, see RC_WALK_AIR in rc_runtime.h
     2725    sub $03         air, left            +speed (it is a subtract), same  */
enum { WALK_POS, WALK_NEG, WALK_AIR };
static const struct { uint16_t addr; uint8_t opcode, value, kind; } walk_sites[] = {
    {0x2302, 0xC6, 0x03, WALK_POS}, {0x2357, 0xC6, 0xFD, WALK_NEG}, {0x26EC, 0xC6, 0x03, WALK_AIR}, {0x2725, 0xD6, 0x03, WALK_AIR},
};
#define N_WALK_SITES (sizeof walk_sites / sizeof walk_sites[0])
bool tools_own_read_cb;
static bool walk_hooked;

bool tools_walk_speed_available(void)
{
    if (!R->rom || R->rom_size < 0x4000) return false;
    for (unsigned i = 0; i < N_WALK_SITES; i++)
        if (R->rom[walk_sites[i].addr - 1] != walk_sites[i].opcode || R->rom[walk_sites[i].addr] != walk_sites[i].value)
            return false;
    return true;
}

uint8_t tools_read_filter(GB_gameboy_t *gb, uint16_t addr, uint8_t data)
{
    if (rc_walk_speed == RC_WALK_DEFAULT || addr < 0x2302 || addr > 0x2725) return data;
    /* only the operand fetch of that instruction: SameBoy reads it with pc++, so pc is
       already one past the operand. A data read of the same ROM byte is left alone.
       (Recompiled blocks keep pc at the block's entry and never start at these +1.) */
    if (gb->pc != (uint16_t)(addr + 1)) return data;
    for (unsigned i = 0; i < N_WALK_SITES; i++)
        if (walk_sites[i].addr == addr)
            return walk_sites[i].kind == WALK_NEG ? RC_WALK_NEG : walk_sites[i].kind == WALK_AIR ? RC_WALK_AIR : RC_WALK_POS;
    return data;
}

int tools_walk_speed(void) { return rc_walk_speed; }

int tools_set_walk_speed(int px)
{
    if (px < WALK_SPEED_MIN) px = WALK_SPEED_MIN;
    if (px > WALK_SPEED_MAX) px = WALK_SPEED_MAX;
    if (!tools_walk_speed_available()) px = RC_WALK_DEFAULT;
    rc_walk_speed = (uint8_t)px;
    tools_cheats_update();
    return px;
}

void tools_cheats_update(void)
{
    bool any = cheats.energy;
    GB_set_write_memory_callback(R, any ? cheat_write_cb : NULL);
    /* like the write callback, the read filter is only installed while it has work to do */
    bool walk = rc_walk_speed != RC_WALK_DEFAULT;
    if (walk != walk_hooked && !tools_own_read_cb) GB_set_read_memory_callback(R, walk ? tools_read_filter : NULL);
    walk_hooked = walk;
}

/* Warp: walk the player's anchor (C780 X, C782 Y) toward a target a few pixels per
   frame. A single big jump breaks the game's object streaming; small steps don't. */
void tools_warp_to(int anchor_x, int anchor_y) { warp_x = anchor_x; warp_y = anchor_y; warp_active = 1; warp_hold = 20; }

void tools_warp_to_cell(unsigned col, unsigned row)
{
    /* the collision probes look at anchor + ~(64, 48): aim the feet at the cell's bottom */
    tools_warp_to((int)col * 16 + 8 - 64, (int)row * 16 + 15 - 48);
}

/* Timer freeze: the clock is ASCII "MM:SS" at C1D6-C1DA. Each frame, if it ticked down
   by a couple of seconds since the remembered value, put the remembered value back;
   any other change (stage start, bonus time) becomes the new remembered value. */
static uint8_t timer_snap[5]; static bool timer_have;
static int timer_secs(const uint8_t *s)
{
    for (int i = 0; i < 5; i++) if (i != 2 && (s[i] < '0' || s[i] > '9')) return -1;
    return ((s[0] - '0') * 10 + (s[1] - '0')) * 60 + (s[3] - '0') * 10 + (s[4] - '0');
}
static void timer_cheat_frame(void)
{
    uint8_t *cur = R->ram + 0x1D6;
    int now = timer_secs(cur);
    if (!cheats.timer || now < 0) { timer_have = false; return; }
    int was = timer_have ? timer_secs(timer_snap) : -1;
    if (was > 0 && now < was && was - now <= 2) { memcpy(cur, timer_snap, 5); return; }
    memcpy(timer_snap, cur, 5); timer_have = true;
}

/* Put the camera (map address of the top-left metatile, C117/C118; fine scroll in the
   low nibbles of C11A/C119) around the player's target cell. The game redraws the
   whole playfield from this pointer every frame, so this is safe. */
static void warp_camera(const level_info_t *li, int col, int row)
{
    int cc = col - 4, cr = row - 5;
    if (cc > (int)li->width - 11) cc = li->width - 11;
    if (cr > (int)li->rows - 9) cr = li->rows - 9;
    if (cc < 0) cc = 0;
    if (cr < 0) cr = 0;
    uint16_t a = li->row0 + cr * li->width + cc;
    GB_write_memory(R, 0xC117, a & 0xFF);
    GB_write_memory(R, 0xC118, a >> 8);
    GB_write_memory(R, 0xC119, R->ram[0x119] & 0xF0);
    GB_write_memory(R, 0xC11A, R->ram[0x11A] & 0xF0);
    /* the camera's own world position, which it otherwise eases back toward:
       FF9F/FFA0 = X, FFA1/FFA2 = Y in pixels */
    uint16_t px = cc * 16, py = cr * 16;
    GB_write_memory(R, 0xFF9F, px & 0xFF); GB_write_memory(R, 0xFFA0, px >> 8);
    GB_write_memory(R, 0xFFA1, py & 0xFF); GB_write_memory(R, 0xFFA2, py >> 8);
}

/* Progress variables live in WRAM bank 1 (D000-DFFF of bank 1 = ram[0x1000 + ...]),
   found by the levels agent; see docs/reverse-engineering.md. */
#define BANK1(addr) R->ram[0x1000 + ((addr) - 0xD000)]

static unsigned cheat_buttons, cheat_buttons_prev;
void tools_set_buttons(unsigned mask) { cheat_buttons_prev = cheat_buttons; cheat_buttons = mask; }

static void progress_cheats_frame(void)
{
    if (cheats.retries && BANK1(0xDA25) < 5) BANK1(0xDA25) = 5;      /* continues ("Retries") */
    if (cheats.tickets && BANK1(0xDA0B) < 50) BANK1(0xDA0B) = 50;    /* tickets, the game's own cap */

    /* the rest only in the side-scrolling stages (physics agent's findings) */
    level_info_t li;
    if (!level_info(&li)) return;
    if (cheats.invincible && R->ram[0x18B] < 2) R->ram[0x18B] = 2;   /* post-hit immunity timer: no hits */
    if (cheats.items && R->ram[0x174] < R->ram[0x1B3]) R->ram[0x174] = R->ram[0x1B3];  /* collected = quota */

    uint16_t state = R->ram[0x794] | R->ram[0x795] << 8;              /* player state routine */
    bool b = cheat_buttons & 0x20, b_new = b && !(cheat_buttons_prev & 0x20);
    if (cheats.moonjump && b && state == 0x25B0) R->ram[0x12B] = 0;   /* keep the jump rising while B is held */
    if (cheats.airjump && b_new && (state == 0x25B0 || state == 0x2732)) {
        R->ram[0x794] = 0xB0; R->ram[0x795] = 0x25; R->ram[0x796] = 0x01; R->ram[0x12B] = 0;  /* jump again mid-air */
    }
}

static const char *const activity_names[16] = {
    "final stage (brick city)", "whack-a-mole", "shooting gallery", "Big Ben plane stage",
    "minigame (04)", "Reptar factory", "fishing pond", "Reptar strength test",
    "temple stage", "fish catch", "jungle stage", "basketball",
    "tower / rope stage", "cave stage", "warehouse stage", "final stage (brick city)",
};

/* Level select: on the stage briefing screen (DA2C == 1D) the game starts activity DA11
   when START is pressed; change it there. Returns a note for the screen, or NULL. */
const char *tools_level_select_step(int dir)
{
    static char note[96];
    if (BANK1(0xDA2C) != 0x1D) return "level select works on a stage's briefing screen";
    uint8_t id = (BANK1(0xDA11) + dir) & 0x0F;
    BANK1(0xDA11) = id;
    snprintf(note, sizeof note, "level select: %X %s (press START)", id, activity_names[id]);
    return note;
}

void tools_frame(void)
{
    timer_cheat_frame();
    progress_cheats_frame();
    if (!warp_active) return;
    level_info_t li;
    if (!level_info(&li)) { warp_active = 0; return; }
    /* jump the player and the camera together, then pin the player for a second so the
       game's object/scroll state settles around him */
    int x = warp_x & 0xFFFF, y = warp_y & 0xFFFF;
    GB_write_memory(R, 0xC780, x & 0xFF); GB_write_memory(R, 0xC781, x >> 8);
    GB_write_memory(R, 0xC782, y & 0xFF); GB_write_memory(R, 0xC783, y >> 8);
    warp_camera(&li, (warp_x + 64) / 16, (warp_y + 48) / 16);
    if (--warp_hold <= 0) warp_active = 0;
}
bool tools_warping(void) { return warp_active; }