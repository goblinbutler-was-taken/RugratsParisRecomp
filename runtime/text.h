/* text.h - tiny text renderer for overlays (Windows GDI -> SDL texture). */
#pragma once
#include <SDL.h>

/* Draws multi-line text at (x, y) in window pixels; returns the height used. */
int text_draw(SDL_Renderer *ren, int x, int y, const char *text, SDL_Color color, int px_size);
void text_shutdown(void);
