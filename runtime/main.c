/* main.c - Rugrats in Paris recomp: SDL2 frontend + headless test modes. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL.h>
#include "rc_runtime.h"
#include "rc_dispatch.h"
#include "cgb_boot.h"
#include "sha1.h"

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
    memcpy(frame_out, pixels, sizeof pixels);
    frame_ready = true;
    frame_count++;
    if (hash_log) fprintf(hash_log, "%llu %016llx\n", (unsigned long long)frame_count, (unsigned long long)hash_frame());
    if (opt_screenshot && opt_screenshot_every && frame_count % opt_screenshot_every == 0) {
        char name[512];
        snprintf(name, sizeof name, "%s_%06llu.bmp", opt_screenshot, (unsigned long long)frame_count);
        write_bmp(name, pixels);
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
        "  --scale N            window scale (default 4)\n");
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
        else if (!strcmp(a, "--steplog-from")) opt_steplog_from = atol(NEXT());
        else if (!strcmp(a, "--steplog-to")) opt_steplog_to = atol(NEXT());
        else if (a[0] == '-') usage();
        else opt_rom = a;
    }
    fuzz_state = opt_fuzz_seed;

    char *base = SDL_GetBasePath();
    if (base) { snprintf(exe_dir, sizeof exe_dir, "%s", base); SDL_free(base); }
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
    if (opt_input) load_script(opt_input);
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
        SDL_RenderSetLogicalSize(ren, W, H);
        SDL_RenderSetIntegerScale(ren, SDL_TRUE);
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
    while (running) {
        rc_step();
        if (!frame_ready) continue;
        frame_ready = false;
        if (opt_frames >= 0 && (long)frame_count >= opt_frames) break;
        if (opt_headless) continue;

        SDL_Event e;
        while (SDL_PollEvent(&e)) {
            if (e.type == SDL_QUIT) running = false;
            else if (e.type == SDL_CONTROLLERDEVICEADDED && !pad) pad = SDL_GameControllerOpen(e.cdevice.which);
            else if (e.type == SDL_KEYDOWN && !e.key.repeat) {
                SDL_Keycode k = e.key.keysym.sym;
                if (k == SDLK_ESCAPE) running = false;
                else if (k == SDLK_TAB) { fast = !fast; GB_set_turbo_mode(R, fast, false); }
                else if (k == SDLK_F11 || (k == SDLK_RETURN && (e.key.keysym.mod & KMOD_ALT))) {
                    fullscreen = !fullscreen;
                    SDL_SetWindowFullscreen(win, fullscreen ? SDL_WINDOW_FULLSCREEN_DESKTOP : 0);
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

        SDL_UpdateTexture(tex, NULL, frame_out, W * 4);
        SDL_RenderClear(ren);
        SDL_RenderCopy(ren, tex, NULL, NULL);
        SDL_RenderPresent(ren);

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
            snprintf(t, sizeof t, "Rugrats in Paris (recompiled) - %s%.1f%% recompiled dispatch, %llu ROM misses",
                     rc_interp_only ? "[interpreter] " : "",
                     tot ? 100.0 * rc_stats.blocks_run / tot : 0.0, (unsigned long long)rc_stats.misses);
            SDL_SetWindowTitle(win, t);
        }
    }

    if (opt_screenshot && !opt_screenshot_every) write_bmp(opt_screenshot, frame_out);
    if (hash_log) fclose(hash_log);
    if (opt_coverage) {
        int n = rc_write_coverage(opt_coverage, false);
        fprintf(stderr, "coverage: %d block seeds written to %s\n", n, opt_coverage);
    }
    else if (!rc_interp_only && rc_block_count && rc_count_seen()) {
        /* ROM code that had to be interpreted while playing: feed it back to the next build */
        char path[1100];
        snprintf(path, sizeof path, "%scoverage-play.txt", exe_dir);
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
    if (!opt_headless) SDL_Quit();
    return 0;
}
