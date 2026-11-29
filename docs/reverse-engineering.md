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

## HUD, energy and timer

Found by watching writes to the HUD (`--watch 9C00-9FFF`, then the WRAM text buffers that get copied there):

| Address | Meaning |
|---|---|
| `C04E` | **energy** (0–8). `00:1B48` formats it as two ASCII digits into `C1EB/C1EC` for the HUD. |
| `C1D6–C1DA` | **stage timer**, stored as ASCII text `"MM:SS"`. `00:19DC` checks it against `"00:0"` for time-out, which is why no numeric RAM search finds it. |
| `C1B3 − C174` | the second HUD counter ("03"), formatted by `00:1B3A` into `C1DF` |
| `C780/C782` | the real player position. `00:1EC2` copies it to `C1B5` every frame; `00:2338`, `00:23A1` and `00:2A03` are the movement and collision writers. |

Dead ends, so they aren't retried: `C7EC` (an animation counter, 6→0 every 3 frames), `C942`, and `C1CB` (not energy; forcing it blacks out a minigame).

## Teleporting

Writing `C780/C782` alone works for short hops. Further away, the camera, which eases toward its own position at about 1–2 px per frame, is left behind. Objects outside the camera view are frozen and hidden, so the player vanishes until it catches up. The warp (`--warp col,row`, or clicking the level map in the F2 viewer) therefore sets the player **and** the camera together for 20 frames. The camera is the map pointer `C117/C118`, the fine scroll in the low nibbles of `C119/C11A`, and its world position at `FF9F/FFA0` (X) and `FFA1/FFA2` (Y). The game redraws the playfield from the map pointer every frame, so this is safe.

The game never pushes the player out of solid tiles. Placed inside a pillar, Tommy stays there.
## Not found yet

Lives, the full object table layout, the minigame and plane-stage equivalents, and the level-select variables.
