/* text.c - renders overlay text with GDI into a DIB, uploads it as an SDL texture. */
#include <windows.h>
#include <string.h>
#include <stdbool.h>
#include "text.h"

static HDC dc;
static HFONT fonts[64];

static HFONT font_for(int px)
{
    if (px < 6) px = 6;
    if (px > 63) px = 63;
    if (!fonts[px]) {
        fonts[px] = CreateFontA(-px, 0, 0, 0, FW_BOLD, 0, 0, 0, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS,
                                CLIP_DEFAULT_PRECIS, NONANTIALIASED_QUALITY, FIXED_PITCH | FF_MODERN, "Consolas");
    }
    return fonts[px];
}

int text_draw(SDL_Renderer *ren, int x, int y, const char *text, SDL_Color color, int px_size)
{
    if (!text || !*text) return 0;
    if (!dc) dc = CreateCompatibleDC(NULL);
    SelectObject(dc, font_for(px_size));
    RECT r = {0, 0, 0, 0};
    DrawTextA(dc, text, -1, &r, DT_CALCRECT | DT_NOPREFIX);
    int w = r.right + 2, h = r.bottom + 2;
    if (w <= 2 || h <= 2) return 0;

    BITMAPINFO bi = {0};
    bi.bmiHeader.biSize = sizeof(bi.bmiHeader);
    bi.bmiHeader.biWidth = w;
    bi.bmiHeader.biHeight = -h;
    bi.bmiHeader.biPlanes = 1;
    bi.bmiHeader.biBitCount = 32;
    void *bits = NULL;
    HBITMAP bmp = CreateDIBSection(dc, &bi, DIB_RGB_COLORS, &bits, NULL, 0);
    HGDIOBJ old = SelectObject(dc, bmp);
    memset(bits, 0, (size_t)w * h * 4);
    SetBkMode(dc, TRANSPARENT);
    SetTextColor(dc, RGB(255, 255, 255));
    RECT dr = {1, 1, w, h};
    DrawTextA(dc, text, -1, &dr, DT_NOPREFIX);
    GdiFlush();

    /* white glyphs -> coloured text with a dark 1px outline for legibility */
    uint32_t *src = bits;
    uint32_t *out = SDL_malloc((size_t)w * h * 4);
    for (int j = 0; j < h; j++) {
        for (int i = 0; i < w; i++) {
            bool on = src[j * w + i] & 0xFF;
            bool edge = false;
            if (!on) {
                for (int dj = -1; dj <= 1 && !edge; dj++)
                    for (int di = -1; di <= 1 && !edge; di++) {
                        int jj = j + dj, ii = i + di;
                        if (jj >= 0 && jj < h && ii >= 0 && ii < w && (src[jj * w + ii] & 0xFF)) edge = true;
                    }
            }
            out[j * w + i] = on ? (0xFF000000u | (color.r << 16) | (color.g << 8) | color.b)
                                : edge ? 0xC0000000u : 0;
        }
    }
    SelectObject(dc, old);
    DeleteObject(bmp);

    SDL_Texture *t = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STATIC, w, h);
    SDL_UpdateTexture(t, NULL, out, w * 4);
    SDL_SetTextureBlendMode(t, SDL_BLENDMODE_BLEND);
    SDL_free(out);
    SDL_Rect d = {x, y, w, h};
    SDL_RenderCopy(ren, t, NULL, &d);
    SDL_DestroyTexture(t);
    return h;
}

void text_shutdown(void)
{
    for (int i = 0; i < 64; i++) if (fonts[i]) DeleteObject(fonts[i]);
    if (dc) DeleteDC(dc);
}
