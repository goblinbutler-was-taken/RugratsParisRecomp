# Reverse-engineering notes

These are the findings behind the collision overlay and the level viewer. Addresses are for the USA release (SHA-1 `f4cdc771…e618`), and the stage notes come from the Reptar-bot factory tower. They should carry over to the other side-scrolling stages, since the overlay reads the same tables, but that hasn't been checked yet.

All of this was found with the tools in this repo:

* `--dump-ram` plus `tools/ramsearch.py`: RAM search across frames.
* `--read-trace`: which code reads which ROM/RAM ranges.
* `tools/disasm.py`
* `--overlay collision` on headless screenshots, used to check every hypothesis against the graphics.

## Level map

| Address | Meaning |
|---|---|
| `C1C5` | ROM bank holding the current level map (`$13` for the factory tower) |
| `FFA9` | map width in 16×16 metatiles (`42` for the factory) |
| `D300+r+1` / `D400+r+1` (WRAM bank 1) | low/high byte of the ROM address of map row `r`. The `+1` matches the `inc l` in the lookup code. |
| `C117/C118` | map address of the camera's top-left metatile |
| `C11A & $0F` / `C119 & $0F` | fine scroll X/Y within that metatile. The vblank handler writes these to `SCX`/`SCY` at `00:0C46`. |
| `C280…` | screen tile buffer, copied to VRAM every frame by the unrolled loop at `00:0843–09DD` |

The map is a plain byte array, one byte per metatile ID, row-major with stride `FFA9`.

## Collision

Probe routines live in bank 0:

* `00:2D9A` reads a column of 6 cells above a point (results in `FFBA–FFBF`).
* `00:2E17` reads one cell (result in `C1D1`).
* `00:2A74` is the floor probe.

Each takes the current object (`BC`, also stored at `FFA7/FFA8`) and adds the probe offsets `FFB2` (Y) and `FFB3/2` (X). It then shifts the result right by 4 to get a metatile row and column, looks up the row pointer and indexes the map. A stub at `C231` (just `ret` in this stage) lets a stage remap metatile IDs.

Two 256-entry tables in WRAM bank 1, indexed by metatile ID, give the meaning:

| Table | Values seen | Meaning (from the overlay against the graphics) |
|---|---|---|
| `D500` | `01` | solid (walls, pillars) |
| | `07` | one-way platform. Every floor in the factory is one of these. |
| | `0E/0F`, `10/11` | slopes (up-right, up-left) |
| `D600` | `02` | ladder (the code at `00:2020` switches the object to state 6 on it) |
| | `05` | switch/lever |
| | `04`, `06`, `07`, `16` | other special tiles: hazards, conveyors, exits (not yet identified) |

## Player

`C780/C781` = X and `C782/C783` = Y, the anchor of the player object. A copy sits at `C1B5`. The probes add roughly +64 px (X) and +48 px (Y, to the feet). Writing these moves the camera, but the player object doesn't follow cleanly, so there's more state to find before a "teleport" cheat works.

## Energy (partial)

Comparing RAM dumps with HUD screenshots, the only bytes that follow the displayed energy are `C7EC` (Chuckie stage, 5 → 1) and `C942` (plane stage, 8 → 7). Freezing `C7EC` at 8 doesn't change the HUD, so it's a display copy. `C1CB` looked like energy in the factory but means something else elsewhere; forcing it blacks out the minigame. The stage timer matches no plain, BCD, digit or 16-bit seconds encoding in WRAM or HRAM.

## Not found yet

The stage timer, energy and lives counters, the full object table layout, and the minigame and plane-stage equivalents.
