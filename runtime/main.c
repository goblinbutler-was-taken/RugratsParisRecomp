/* main.c - Rugrats in Paris recomp: SDL2 frontend + headless test modes. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL.h>
#include "rc_runtime.h"
#include "rc_dispatch.h"
#include "cgb_boot.h"
#include "sha1.h"
#include "tools.h"
#include "text.h"
#include <sys/stat.h>
#include <direct.h>

#define W 160
#define H 144

static uint32_t pixels[W * H];
static uint32_t frame_out[W * H];
static uint64_t frame_count;
static bool frame_ready;

/* options */
static const char *opt_rom;
static bool opt_headless;
static long opt_frames = -1;
static const char *opt_screenshot;
static long opt_screenshot_every;
static const char *opt_hash_log;
static const char *opt_coverage;
static const char *opt_input;
static long opt_fuzz_from = -1;
static unsigned opt_fuzz_seed = 1;
static int opt_scale = 4;
static const char *opt_steplog;
static const char *opt_load_state, *opt_save_state, *opt_dump_ram;
static long opt_dump_every = 1;
static const char *opt_read_trace;
static bool opt_cheats;
static int opt_walk_speed = -1; /* --cheat speed=N; -1 = not given */
static const char *opt_data;
static long opt_warp_col = -1, opt_warp_row = -1, opt_warp_at = 10;
/* --watch LO-HI (repeatable, interpreter mode): log writes to RAM ranges with the writing PC */
static uint16_t watch_lo[16], watch_hi[16]; static int n_watch; static FILE *watch_log; static long watch_from;
static bool write_cb(GB_gameboy_t *gb, uint16_t addr, uint8_t value)
{
    if ((long)frame_count < watch_from) return true;
    for (int i = 0; i < n_watch; i++) if (addr >= watch_lo[i] && addr <= watch_hi[i]) {
        uint8_t old = GB_safe_read_memory(gb, addr);
        if (old != value)
            fprintf(watch_log, "%llu %02X:%04X %04X %02X->%02X a=%02X bc=%04X de=%04X hl=%04X\n", (unsigned long long)frame_count,
                    gb->pc < 0x4000 ? 0 : (gb->mbc_rom_bank & 63), gb->pc, addr, old, value, gb->af >> 8, gb->bc, gb->de, gb->hl);
        break;
    }
    return true;
}
/* --poke FRAME:ADDR=HEXBYTES (repeatable): write RAM at a frame (teleports, cheats, tests) */
typedef struct { long frame; uint16_t addr; uint8_t bytes[16]; int n; } poke_t;
static poke_t pokes[64]; static int n_pokes;
static void parse_poke(const char *s)
{
    poke_t p = {0};
    char hex[64] = "";
    unsigned addr;
    if (n_pokes >= 64 || sscanf(s, "%ld:%x=%63s", &p.frame, &addr, hex) != 3) return;
    p.addr = addr;
    for (int i = 0; hex[i * 2] && hex[i * 2 + 1] && i < 16; i++) { unsigned v; sscanf(hex + i * 2, "%2x", &v); p.bytes[p.n++] = v; }
    pokes[n_pokes++] = p;
}
static void apply_pokes(void)
{
    for (int i = 0; i < n_pokes; i++) if (pokes[i].frame == (long)frame_count)
        for (int j = 0; j < pokes[i].n; j++) GB_write_memory(R, pokes[i].addr + j, pokes[i].bytes[j]);
}
static long opt_rt_from = 0;
/* read trace: per (bank, pc) of the reading instruction, address range and count */
typedef struct { uint32_t key; uint32_t count; uint16_t lo, hi; uint8_t rbank; uint16_t last; } rt_ent;
static rt_ent rt_tab[65536];
static uint8_t read_cb(GB_gameboy_t *gb, uint16_t addr, uint8_t data)
{
    data = tools_read_filter(gb, addr, data);   /* the walking-speed cheat shares this callback */
    if ((long)frame_count < opt_rt_from) return data;
    uint16_t pc = gb->pc;
    if ((uint16_t)(addr - pc + 4) <= 8) return data;      /* opcode/operand fetches */
    if (addr >= 0xFF00 || (addr >= 0x8000 && addr < 0xC000)) return data;
    uint32_t key = ((uint32_t)(pc < 0x4000 ? 0 : (gb->mbc_rom_bank & 63)) << 16) | pc;
    uint32_t h = (key * 2654435761u) >> 16;
    while (rt_tab[h].count && rt_tab[h].key != key) h = (h + 1) & 0xFFFF;
    rt_ent *e = &rt_tab[h];
    if (!e->count) { e->key = key; e->lo = e->hi = addr; }
    if (addr < e->lo) e->lo = addr;
    if (addr > e->hi) e->hi = addr;
    e->count++; e->last = addr;
    e->rbank = addr < 0x8000 ? (gb->mbc_rom_bank & 63) : gb->cgb_ram_bank;
    return data;
}
static long opt_steplog_from = -1, opt_steplog_to = -1;

static FILE *hash_log;

/* ---------- input scripting ---------- */
typedef struct { long frame; unsigned mask; } input_ev;
static input_ev *script; static int script_n, script_pos;
static unsigned script_mask, live_mask;

static const char *key_names[] = {"RIGHT", "LEFT", "UP", "DOWN", "A", "B", "SELECT", "START"};

static unsigned parse_buttons(const char *s)
{
    unsigned m = 0;
    for (int i = 0; i < 8; i++) if (strstr(s, key_names[i])) m |= 1u << i;
    return m;
}

static void load_script(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) { fprintf(stderr, "cannot open input script %s\n", path); exit(1); }
    char line[256];
    while (fgets(line, sizeof line, f)) {
        long fr; char b[200] = "";
        if (line[0] == '#' || sscanf(line, "%ld %199s", &fr, b) < 1) continue;
        script = realloc(script, sizeof(*script) * (script_n + 1));
        script[script_n].frame = fr;
        script[script_n].mask = parse_buttons(b);
        script_n++;
    }
    fclose(f);
}

static unsigned fuzz_state;
static unsigned fuzz_rand(void) { fuzz_state = fuzz_state * 1103515245u + 12345u; return fuzz_state >> 16; }

static void apply_input(void)
{
    while (script_pos < script_n && script[script_pos].frame <= (long)frame_count) {
        script_mask = script[script_pos++].mask;
    }
    unsigned mask = script_mask | live_mask;
    if (opt_fuzz_from >= 0 && (long)frame_count >= opt_fuzz_from) {
        static unsigned fuzz_mask, fuzz_left;
        if (!fuzz_left) {
            unsigned r = fuzz_rand();
            fuzz_left = 4 + r % 40;
            unsigned pick = fuzz_rand() % 16;
            /* bias towards movement + A (jump) + occasional START/B */
            static const unsigned table[16] = {0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x11, 0x12,
                                               0x01, 0x02, 0x10, 0x00, 0x80, 0x09, 0x05, 0x21};
            fuzz_mask = table[pick];
        }
        fuzz_left--;
        mask |= fuzz_mask;
    }
    for (int i = 0; i < 8; i++) GB_set_key_state(R, (GB_key_t)i, (mask >> i) & 1);
    tools_set_buttons(mask);
}

/* ---------- core callbacks ---------- */
static uint32_t rgb_encode(GB_gameboy_t *gb, uint8_t r, uint8_t g, uint8_t b)
{
    (void)gb;
    return 0xFF000000u | (r << 16) | (g << 8) | b;
}

static uint64_t hash_frame(void)
{
    uint64_t h = 1469598103934665603ull;
    const uint8_t *p = (const uint8_t *)pixels;
    for (size_t i = 0; i < sizeof pixels; i++) { h ^= p[i]; h *= 1099511628211ull; }
    size_t sz; uint16_t bank;
    const uint8_t *ram = GB_get_direct_access(R, GB_DIRECT_ACCESS_RAM, &sz, &bank);
    for (size_t i = 0; i < sz; i++) { h ^= ram[i]; h *= 1099511628211ull; }
    const uint8_t *hram = GB_get_direct_access(R, GB_DIRECT_ACCESS_HRAM, &sz, &bank);
    for (size_t i = 0; i < sz; i++) { h ^= hram[i]; h *= 1099511628211ull; }
    return h;
}

static void write_bmp(const char *path, const uint32_t *px)
{
    FILE *f = fopen(path, "wb");
    if (!f) return;
    uint8_t hdr[54] = {'B', 'M'};
    uint32_t size = 54 + W * H * 4;
    memcpy(hdr + 2, &size, 4);
    hdr[10] = 54; hdr[14] = 40;
    int32_t w = W, h = -H;
    memcpy(hdr + 18, &w, 4); memcpy(hdr + 22, &h, 4);
    hdr[26] = 1; hdr[28] = 32;
    fwrite(hdr, 1, 54, f);
    fwrite(px, 4, W * H, f);
    fclose(f);
}

static void vblank(GB_gameboy_t *gb, GB_vblank_type_t type)
{
    (void)gb;
    if (type == GB_VBLANK_TYPE_REPEAT || type == GB_VBLANK_TYPE_SKIPPED_FRAME) return;
    tools_compose(frame_out, pixels);
    frame_ready = true;
    frame_count++;
    if (hash_log) fprintf(hash_log, "%llu %016llx\n", (unsigned long long)frame_count, (unsigned long long)hash_frame());
    if (opt_screenshot && opt_screenshot_every && frame_count % opt_screenshot_every == 0) {
        char name[512];
        snprintf(name, sizeof name, "%s_%06llu.bmp", opt_screenshot, (unsigned long long)frame_count);
        write_bmp(name, frame_out);
    }
    apply_pokes();
    if (opt_warp_col >= 0 && (long)frame_count == opt_warp_at) tools_warp_to_cell(opt_warp_col, opt_warp_row);
    tools_frame();
    if (opt_dump_ram && frame_count % opt_dump_every == 0) {
        char name[512];
        snprintf(name, sizeof name, "%s_%06llu.bin", opt_dump_ram, (unsigned long long)frame_count);
        FILE *f = fopen(name, "wb");
        if (f) {
            size_t sz; uint16_t bank;
            uint8_t *ram = GB_get_direct_access(R, GB_DIRECT_ACCESS_RAM, &sz, &bank);
            fwrite(ram, 1, sz, f);                       /* 0x8000: WRAM banks 0-7 */
            uint8_t *hram = GB_get_direct_access(R, GB_DIRECT_ACCESS_HRAM, &sz, &bank);
            fwrite(hram, 1, sz, f);                      /* 0x7F: FF80-FFFE */
            fwrite(&R->cgb_ram_bank, 1, 1, f);
            fclose(f);
        }
    }
    apply_input();
    if (opt_steplog) {
        if ((long)frame_count == opt_steplog_from && !rc_steplog) rc_steplog = fopen(opt_steplog, "w");
        if ((long)frame_count == opt_steplog_to && rc_steplog) { fclose(rc_steplog); rc_steplog = NULL; }
    }
}

static void log_cb(GB_gameboy_t *gb, const char *string, GB_log_attributes_t attributes)
{
    (void)gb; (void)attributes;
    fputs(string, stderr);
}

/* ---------- audio ---------- */
static SDL_AudioDeviceID audio_dev;
static int16_t audio_buf[48000];
static unsigned audio_n;
static void sample_cb(GB_gameboy_t *gb, GB_sample_t *s)
{
    (void)gb;
    if (audio_n + 2 <= sizeof audio_buf / sizeof audio_buf[0]) {
        audio_buf[audio_n++] = s->left;
        audio_buf[audio_n++] = s->right;
    }
}

/* ---------- ROM ---------- */
static char exe_dir[1024];
/* where the game writes (states, screenshots, cheats.txt, coverage-play.txt): --data DIR,
   else RECOMPLAUNCHER_DATA (set by RecompLauncher), else next to the exe */
static char data_dir[1024];

static char *read_ini_rom(void)
{
    static char path[1024];
    char ini[1100];
    snprintf(ini, sizeof ini, "%sRugratsParis.ini", exe_dir);
    FILE *f = fopen(ini, "r");
    if (!f) return NULL;
    char line[1100];
    char *ret = NULL;
    while (fgets(line, sizeof line, f)) {
        if (strncmp(line, "rom=", 4) == 0) {
            line[strcspn(line, "\r\n")] = 0;
            snprintf(path, sizeof path, "%s", line + 4);
            ret = path;
        }
    }
    fclose(f);
    return ret;
}

static void fatal(const char *msg)
{
    fprintf(stderr, "%s\n", msg);
    if (!opt_headless) SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, "Rugrats in Paris Recomp", msg, NULL);
    exit(1);
}

static void usage(void)
{
    fprintf(stderr,
        "usage: RugratsParis [rom.gbc] [options]\n"
        "  --interp             run everything in the interpreter (reference mode)\n"
        "  --headless           no window/audio, run as fast as possible\n"
        "  --frames N           stop after N frames\n"
        "  --screenshot PREFIX  with --every N: save PREFIX_<frame>.bmp every N frames\n"
        "  --every N\n"
        "  --hash-log FILE      write a per-frame hash of screen+RAM (for diffing runs)\n"
        "  --coverage FILE      write interpreter-executed ROM addresses (feeds the recompiler)\n"
        "  --input FILE         scripted input: lines of '<frame> <BUTTONS|->'\n"
        "  --fuzz-from N        random input from frame N (coverage runs)\n"
        "  --seed N             fuzz seed\n"
        "  --scale N            window scale (default 4)\n"
        "  --data DIR           where states, screenshots, cheats.txt go (default: RECOMPLAUNCHER_DATA, else next to the exe)\n"
        "  --overlay LIST       collision,sprites overlays (also in screenshots)\n"
        "  --load-state FILE / --save-state FILE   load at start / save at exit\n"
        "  --dump-ram PREFIX    dump WRAM+HRAM every --dump-every N frames\n"
        "  --cheat LIST         built-in cheats, comma-separated: energy,timer,retries,tickets,\n"
        "                       invincible,items,moonjump,airjump,speed=N (walking speed 1-6, normal 3)\n"
        "  --read-trace FILE    (interpreter) log which code reads which RAM/ROM ranges\n");
    exit(1);
}

int main(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        #define NEXT() (i + 1 < argc ? argv[++i] : (usage(), ""))
        if (!strcmp(a, "--interp")) rc_interp_only = true;
        else if (!strcmp(a, "--headless")) opt_headless = true;
        else if (!strcmp(a, "--frames")) opt_frames = atol(NEXT());
        else if (!strcmp(a, "--screenshot")) opt_screenshot = NEXT();
        else if (!strcmp(a, "--every")) opt_screenshot_every = atol(NEXT());
        else if (!strcmp(a, "--hash-log")) opt_hash_log = NEXT();
        else if (!strcmp(a, "--coverage")) opt_coverage = NEXT();
        else if (!strcmp(a, "--input")) opt_input = NEXT();
        else if (!strcmp(a, "--fuzz-from")) opt_fuzz_from = atol(NEXT());
        else if (!strcmp(a, "--seed")) opt_fuzz_seed = (unsigned)atol(NEXT());
        else if (!strcmp(a, "--scale")) opt_scale = atoi(NEXT());
        else if (!strcmp(a, "--steplog")) opt_steplog = NEXT();
        else if (!strcmp(a, "--load-state")) opt_load_state = NEXT();
        else if (!strcmp(a, "--save-state")) opt_save_state = NEXT();
        else if (!strcmp(a, "--dump-ram")) opt_dump_ram = NEXT();
        else if (!strcmp(a, "--dump-every")) opt_dump_every = atol(NEXT());
        else if (!strcmp(a, "--read-trace")) opt_read_trace = NEXT();
        else if (!strcmp(a, "--overlay")) tools_parse_overlays(NEXT());
        else if (!strcmp(a, "--poke")) parse_poke(NEXT());
        else if (!strcmp(a, "--cheats")) opt_cheats = true;
        else if (!strcmp(a, "--data")) opt_data = NEXT();
        else if (!strcmp(a, "--cheat")) { const char *s = NEXT(); if (strstr(s, "energy")) cheats.energy = true; if (strstr(s, "timer")) cheats.timer = true; if (strstr(s, "retries")) cheats.retries = true; if (strstr(s, "tickets")) cheats.tickets = true; if (strstr(s, "invincible")) cheats.invincible = true; if (strstr(s, "items")) cheats.items = true; if (strstr(s, "moonjump")) cheats.moonjump = true; if (strstr(s, "airjump")) cheats.airjump = true;
            const char *sp = strstr(s, "speed="); if (sp) opt_walk_speed = atoi(sp + 6); }
        else if (!strcmp(a, "--warp")) { unsigned col, row; if (sscanf(NEXT(), "%u,%u", &col, &row) == 2) { opt_warp_col = col; opt_warp_row = row; } }
        else if (!strcmp(a, "--warp-at")) opt_warp_at = atol(NEXT());
        else if (!strcmp(a, "--watch") && n_watch < 16) { unsigned lo, hi; const char *s = NEXT();
            if (sscanf(s, "%x-%x", &lo, &hi) < 2) { sscanf(s, "%x", &lo); hi = lo; } watch_lo[n_watch] = lo; watch_hi[n_watch++] = hi; }
        else if (!strcmp(a, "--watch-log")) watch_log = fopen(NEXT(), "w");
        else if (!strcmp(a, "--watch-from")) watch_from = atol(NEXT());
        else if (!strcmp(a, "--read-trace-from")) opt_rt_from = atol(NEXT());
        else if (!strcmp(a, "--steplog-from")) opt_steplog_from = atol(NEXT());
        else if (!strcmp(a, "--steplog-to")) opt_steplog_to = atol(NEXT());
        else if (a[0] == '-') usage();
        else opt_rom = a;
    }
    fuzz_state = opt_fuzz_seed;
    if (!rc_block_count) rc_interp_only = true;   /* interpreter edition / tracer */

    char *base = SDL_GetBasePath();
    if (base) { snprintf(exe_dir, sizeof exe_dir, "%s", base); SDL_free(base); }
    {
        const char *d = opt_data ? opt_data : getenv("RECOMPLAUNCHER_DATA");
        if (d && *d) {
            size_t n = strlen(d);
            snprintf(data_dir, sizeof data_dir, "%s%s", d, (d[n - 1] == '\\' || d[n - 1] == '/') ? "" : "\\");
            _mkdir(d);
        }
        else snprintf(data_dir, sizeof data_dir, "%s", exe_dir);
    }
    if (!opt_rom) opt_rom = read_ini_rom();
    if (!opt_rom) fatal("No ROM given. Pass the path to your own 'Rugrats in Paris - The Movie' (USA) .gbc dump,\n"
                        "or put rom=<path> in RugratsParis.ini next to the exe.");

    FILE *rf = fopen(opt_rom, "rb");
    if (!rf) fatal("Cannot open the ROM file.");
    fseek(rf, 0, SEEK_END);
    long rom_size = ftell(rf);
    fseek(rf, 0, SEEK_SET);
    uint8_t *rom = malloc(rom_size);
    if (fread(rom, 1, rom_size, rf) != (size_t)rom_size) fatal("Cannot read the ROM file.");
    fclose(rf);

    char sha[41];
    sha1_hex(rom, rom_size, sha);
    if (rc_block_count && strcmp(sha, rc_rom_sha1) != 0) {
        fprintf(stderr, "warning: ROM SHA-1 %s does not match the ROM this build was generated from (%s);\n"
                        "running in interpreter-only mode.\n", sha, rc_rom_sha1);
        rc_interp_only = true;
    }

    GB_random_set_enabled(false); /* deterministic power-on state, so runs can be diffed */
    GB_init(R, GB_MODEL_CGB_E);
    GB_load_boot_rom_from_buffer(R, cgb_boot_bin, sizeof cgb_boot_bin);
    GB_load_rom_from_buffer(R, rom, rom_size);
    free(rom);
    GB_set_pixels_output(R, pixels);
    GB_set_rgb_encode_callback(R, rgb_encode);
    GB_set_vblank_callback(R, vblank);
    GB_set_log_callback(R, log_cb);
    GB_set_color_correction_mode(R, GB_COLOR_CORRECTION_MODERN_BALANCED);
    rc_init_dispatch();
    if (opt_load_state && GB_load_state(R, opt_load_state)) fatal("Cannot load the save state.");
    /* F6 toggles the GameShark codes loaded from cheats.txt */
    GB_set_cheats_enabled(R, opt_cheats);
    if (opt_read_trace) tools_own_read_cb = true;    /* read_cb chains to the walking-speed filter */
    tools_cheats_update();
    if (opt_walk_speed >= 0) {
        if (!tools_walk_speed_available()) fprintf(stderr, "walking speed: not available for this ROM\n");
        else if (opt_walk_speed < WALK_SPEED_MIN)   /* 0 or not a number */
            fprintf(stderr, "walking speed: speed=N takes %d-%d, keeping the normal %d\n", WALK_SPEED_MIN, WALK_SPEED_MAX, RC_WALK_DEFAULT);
        else if (tools_set_walk_speed(opt_walk_speed) != opt_walk_speed)
            fprintf(stderr, "walking speed: %d is outside %d-%d, using %d\n", opt_walk_speed, WALK_SPEED_MIN, WALK_SPEED_MAX,
                    tools_walk_speed());
    }
    if (opt_input) load_script(opt_input);
    if (opt_read_trace) { rc_interp_only = true; GB_set_read_memory_callback(R, read_cb); }
    if (n_watch) { rc_interp_only = true; if (!watch_log) watch_log = stdout; GB_set_write_memory_callback(R, write_cb); }
    if (opt_hash_log) hash_log = fopen(opt_hash_log, "w");

    SDL_Window *win = NULL; SDL_Renderer *ren = NULL; SDL_Texture *tex = NULL;
    SDL_GameController *pad = NULL;
    if (opt_headless) {
        GB_set_turbo_mode(R, true, true);
    }
    else {
        if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_GAMECONTROLLER) != 0) fatal(SDL_GetError());
        win = SDL_CreateWindow("Rugrats in Paris - The Movie (recompiled)", SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED,
                               W * opt_scale, H * opt_scale, SDL_WINDOW_RESIZABLE);
        ren = SDL_CreateRenderer(win, -1, SDL_RENDERER_ACCELERATED);

        tex = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, W, H);
        SDL_AudioSpec want = {0}, have;
        want.freq = 48000; want.format = AUDIO_S16SYS; want.channels = 2; want.samples = 1024;
        audio_dev = SDL_OpenAudioDevice(NULL, 0, &want, &have, 0);
        if (audio_dev) {
            GB_set_sample_rate(R, have.freq);
            GB_apu_set_sample_callback(R, sample_cb);
            SDL_PauseAudioDevice(audio_dev, 0);
        }
    }

    bool running = true, fast = false, fullscreen = false;
    uint32_t last_title = 0;
    int slot = 1;
    char note[160] = ""; uint32_t note_until = 0;
    double fps = 60; uint32_t fps_t0 = SDL_GetTicks(); unsigned fps_n = 0;
    if (!opt_headless) {
        GB_set_rewind_length(R, 60);
        char path[1100];
        snprintf(path, sizeof path, "%scheats.txt", data_dir);
        FILE *cf = fopen(path, "r");
        if (cf) {
            char line[256];
            int loaded = 0;
            while (fgets(line, sizeof line, cf)) {
                line[strcspn(line, "\r\n")] = 0;
                char *eq = strchr(line, '=');
                if (line[0] == '#' || !eq) continue;
                *eq = 0;
                char *name = line, *codes = eq + 1;
                while (*codes == ' ') codes++;
                for (char *tok = strtok(codes, ", "); tok; tok = strtok(NULL, ", ")) {
                    if (GB_import_cheat(R, tok, name, true)) loaded++;
                }
            }
            fclose(cf);
            snprintf(note, sizeof note, "%d cheat codes loaded (F6 to enable)", loaded);
            note_until = SDL_GetTicks() + 4000;
        }
    }
    while (running) {
        rc_step();
        if (!frame_ready) continue;
        frame_ready = false;
        if (opt_frames >= 0 && (long)frame_count >= opt_frames) break;
        if (opt_headless) continue;

        SDL_Event e;
        while (SDL_PollEvent(&e)) {
            tools_viewer_event(&e);
            if (e.type == SDL_QUIT) running = false;
            else if (e.type == SDL_WINDOWEVENT && e.window.event == SDL_WINDOWEVENT_CLOSE &&
                     e.window.windowID == SDL_GetWindowID(win)) running = false;
            else if (e.type == SDL_CONTROLLERDEVICEADDED && !pad) pad = SDL_GameControllerOpen(e.cdevice.which);
            else if (e.type == SDL_KEYDOWN && !e.key.repeat) {
                SDL_Keycode k = e.key.keysym.sym;
                if (k == SDLK_ESCAPE) running = false;
                else if (k == SDLK_TAB) { fast = !fast; GB_set_turbo_mode(R, fast, false); }
                else if (k == SDLK_F11 || (k == SDLK_RETURN && (e.key.keysym.mod & KMOD_ALT))) {
                    fullscreen = !fullscreen;
                    SDL_SetWindowFullscreen(win, fullscreen ? SDL_WINDOW_FULLSCREEN_DESKTOP : 0);
                }
                else if (k == SDLK_F1) tools.help = !tools.help;
                else if (k == SDLK_F2) tools.viewer = !tools.viewer;
                else if (k == SDLK_F3) tools.sprites = !tools.sprites;
                else if (k == SDLK_F4) tools.info = !tools.info;
                else if (k == SDLK_F8) tools.collision = !tools.collision;
                else if (k == SDLK_F9) { tools.hide_sprites = !tools.hide_sprites; GB_set_object_rendering_disabled(R, tools.hide_sprites); }
                else if (k == SDLK_F10) { tools.hide_bg = !tools.hide_bg; GB_set_background_rendering_disabled(R, tools.hide_bg); }
                else if (k >= SDLK_1 && k <= SDLK_9) {
                    slot = k - SDLK_0;
                    snprintf(note, sizeof note, "state slot %d", slot); note_until = SDL_GetTicks() + 1500;
                }
                else if (k == SDLK_F5 || k == SDLK_F7) {
                    char dir[1100], path[1200];
                    snprintf(dir, sizeof dir, "%sstates", data_dir);
                    _mkdir(dir);
                    snprintf(path, sizeof path, "%s\\slot%d.state", dir, slot);
                    int err = k == SDLK_F5 ? GB_save_state(R, path) : GB_load_state(R, path);
                    snprintf(note, sizeof note, "%s slot %d%s", k == SDLK_F5 ? "saved" : "loaded", slot, err ? " FAILED" : "");
                    note_until = SDL_GetTicks() + 1500;
                }
                else if (k == SDLK_F6) {
                    bool on = !GB_cheats_enabled(R);
                    GB_set_cheats_enabled(R, on);
                    cheats.energy = cheats.timer = cheats.retries = cheats.tickets = cheats.invincible = cheats.items = on;
                    tools_cheats_update();
                    snprintf(note, sizeof note, "cheats %s (energy, timer, retries, tickets, invincible, items%s)", on ? "ON" : "off",
                             GB_get_cheats(R, &(size_t){0}) ? ", cheats.txt" : "");
                    note_until = SDL_GetTicks() + 1500;
                }
                else if (k == SDLK_HOME) {
                    cheats.moonjump = cheats.airjump = !cheats.moonjump;
                    snprintf(note, sizeof note, "moon jump + mid-air jump %s (hold / tap B)", cheats.moonjump ? "ON" : "off");
                    note_until = SDL_GetTicks() + 2000;
                }
                else if (k == SDLK_END) {
                    /* cycle 3 (normal), 4 ... MAX, MIN ... 2; Shift+End goes the other way */
                    int n = WALK_SPEED_MAX - WALK_SPEED_MIN + 1, back = (e.key.keysym.mod & KMOD_SHIFT) != 0;
                    int sp = WALK_SPEED_MIN + (tools_walk_speed() - WALK_SPEED_MIN + (back ? n - 1 : 1)) % n;
                    if (!tools_walk_speed_available()) snprintf(note, sizeof note, "walking speed: not available for this ROM");
                    else {
                        sp = tools_set_walk_speed(sp);
                        snprintf(note, sizeof note, "walking speed %d px per step%s", sp,
                                 sp == RC_WALK_DEFAULT ? " (normal)" : sp < RC_WALK_DEFAULT ? " (slow; normal is 3)" : " (fast; normal is 3)");
                    }
                    note_until = SDL_GetTicks() + 2000;
                }
                else if (k == SDLK_PAGEUP || k == SDLK_PAGEDOWN) {
                    snprintf(note, sizeof note, "%s", tools_level_select_step(k == SDLK_PAGEUP ? 1 : -1));
                    note_until = SDL_GetTicks() + 2500;
                }
                else if (k == SDLK_F12) {
                    char dir[1100], path[1200];
                    snprintf(dir, sizeof dir, "%sscreenshots", data_dir);
                    _mkdir(dir);
                    snprintf(path, sizeof path, "%s\\shot_%llu.bmp", dir, (unsigned long long)frame_count);
                    write_bmp(path, frame_out);
                    snprintf(note, sizeof note, "screenshot saved"); note_until = SDL_GetTicks() + 1500;
                }
            }
        }
        const Uint8 *ks = SDL_GetKeyboardState(NULL);
        unsigned m = 0;
        if (ks[SDL_SCANCODE_RIGHT]) m |= 1; if (ks[SDL_SCANCODE_LEFT]) m |= 2;
        if (ks[SDL_SCANCODE_UP]) m |= 4;    if (ks[SDL_SCANCODE_DOWN]) m |= 8;
        if (ks[SDL_SCANCODE_X]) m |= 0x10;  if (ks[SDL_SCANCODE_Z]) m |= 0x20;
        if (ks[SDL_SCANCODE_RSHIFT] || ks[SDL_SCANCODE_BACKSPACE]) m |= 0x40;
        if (ks[SDL_SCANCODE_RETURN]) m |= 0x80;
        if (pad) {
            #define BTN(b) SDL_GameControllerGetButton(pad, SDL_CONTROLLER_BUTTON_##b)
            int lx = SDL_GameControllerGetAxis(pad, SDL_CONTROLLER_AXIS_LEFTX);
            int ly = SDL_GameControllerGetAxis(pad, SDL_CONTROLLER_AXIS_LEFTY);
            if (BTN(DPAD_RIGHT) || lx > 16000) m |= 1; if (BTN(DPAD_LEFT) || lx < -16000) m |= 2;
            if (BTN(DPAD_UP) || ly < -16000) m |= 4;   if (BTN(DPAD_DOWN) || ly > 16000) m |= 8;
            if (BTN(A)) m |= 0x10; if (BTN(B) || BTN(X)) m |= 0x20;
            if (BTN(BACK)) m |= 0x40; if (BTN(START)) m |= 0x80;
        }
        live_mask = m;

        /* rewind: hold R. Two pops per displayed frame = 1x speed backwards. */
        if (ks[SDL_SCANCODE_R]) {
            GB_rewind_pop(R);
            GB_rewind_pop(R);
        }
        else {
            GB_rewind_push(R);
        }

        int ww, wh;
        SDL_GetRendererOutputSize(ren, &ww, &wh);
        int scale = ww / W < wh / H ? ww / W : wh / H;
        if (scale < 1) scale = 1;
        SDL_Rect game = {(ww - W * scale) / 2, (wh - H * scale) / 2, W * scale, H * scale};
        SDL_UpdateTexture(tex, NULL, frame_out, W * 4);
        SDL_SetRenderDrawColor(ren, 0, 0, 0, 255);
        SDL_RenderClear(ren);
        SDL_RenderCopy(ren, tex, NULL, &game);
        fps_n++;
        if (SDL_GetTicks() - fps_t0 >= 500) { fps = fps_n * 1000.0 / (SDL_GetTicks() - fps_t0); fps_n = 0; fps_t0 = SDL_GetTicks(); }
        tools_draw_text_overlays(ren, game, fps);
        if (ks[SDL_SCANCODE_R]) { snprintf(note, sizeof note, "<< rewinding"); note_until = SDL_GetTicks() + 200; }
        if (note[0] && SDL_GetTicks() < note_until) {
            SDL_Color c = {255, 255, 255, 255};
            text_draw(ren, game.x + 8, game.y + 8, note, c, scale * 4 < 12 ? 12 : scale * 4);
        }
        SDL_RenderPresent(ren);
        tools_viewer_update();

        if (audio_dev) {
            if (!fast && SDL_GetQueuedAudioSize(audio_dev) < 48000 * 4 / 8) {
                SDL_QueueAudio(audio_dev, audio_buf, audio_n * 2);
            }
            audio_n = 0;
        }
        uint32_t now = SDL_GetTicks();
        if (now - last_title > 1000) {
            last_title = now;
            char t[256];
            uint64_t tot = rc_stats.blocks_run + rc_stats.interp_steps;
            snprintf(t, sizeof t, "Rugrats in Paris - %s%.1f%% recompiled dispatch, %llu ROM misses",
                     rc_interp_only ? "interpreter edition | " : "recompiled | ",
                     tot ? 100.0 * rc_stats.blocks_run / tot : 0.0, (unsigned long long)rc_stats.misses);
            SDL_SetWindowTitle(win, t);
        }
    }

    if (opt_screenshot && !opt_screenshot_every) write_bmp(opt_screenshot, frame_out);
    if (opt_save_state) GB_save_state(R, opt_save_state);
    if (opt_read_trace) {
        FILE *f = fopen(opt_read_trace, "w");
        for (int i = 0; f && i < 65536; i++) if (rt_tab[i].count)
            fprintf(f, "%02X:%04X n=%u range=%04X-%04X bank=%u last=%04X\n", rt_tab[i].key >> 16, rt_tab[i].key & 0xFFFF,
                    rt_tab[i].count, rt_tab[i].lo, rt_tab[i].hi, rt_tab[i].rbank, rt_tab[i].last);
        if (f) fclose(f);
    }
    if (hash_log) fclose(hash_log);
    if (opt_coverage) {
        int n = rc_write_coverage(opt_coverage, false);
        fprintf(stderr, "coverage: %d block seeds written to %s\n", n, opt_coverage);
    }
    else if (!rc_interp_only && rc_block_count && rc_count_seen()) {
        /* ROM code that had to be interpreted while playing: feed it back to the next build */
        char path[1100];
        snprintf(path, sizeof path, "%scoverage-play.txt", data_dir);
        rc_write_coverage(path, true);
    }
    fprintf(stderr, "frames=%llu blocks=%llu interp_steps=%llu rom_interp_instr=%llu ram_instr=%llu misses=%llu\n",
            (unsigned long long)frame_count, (unsigned long long)rc_stats.blocks_run,
            (unsigned long long)rc_stats.interp_steps, (unsigned long long)rc_stats.rom_interp_instructions,
            (unsigned long long)rc_stats.ram_instructions, (unsigned long long)rc_stats.misses);
    fprintf(stderr, "interp reasons: forced=%llu boot=%llu halted=%llu ei=%llu irq=%llu\n",
            (unsigned long long)rc_reasons.forced, (unsigned long long)rc_reasons.boot, (unsigned long long)rc_reasons.halted,
            (unsigned long long)rc_reasons.ei, (unsigned long long)rc_reasons.irq);
    rc_print_forced_hist(stderr);
    if (!opt_headless) { tools_shutdown(); SDL_Quit(); }
    return 0;
}
