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
## Progress, level select and passwords (WRAM bank 1)

| Address | Meaning |
|---|---|
| `DA25` | retries (continues), set to 5 at a new game (`1D:7A35`), `dec` on YES at `1D:703B`, 0 means game over (`1D:70E9`) |
| `DA0B` | tickets (cost subtracted at `1D:6D93`, +5 per win at `1D:7C1D`, capped at 50) |
| `DA1B` | difficulty (0/1), set by the Options screen at `1D:7AAB` |
| `DA10` | stages-done mask (`7F` = all), `DA0C` = chapter 0–4, `DA0D` = hub cursor node, `DA2C` = game state (`1D` = briefing, `07` = password screen, `21` = fail screen) |
| `DA11` | activity started from the briefing screen (read at `1D:77EE`): 00/0F final stage, 01 whack-a-mole, 02 shooting gallery, 03 Big Ben plane, 04 minigame, 05 Reptar factory, 06 fishing pond, 07 strength test, 08 temple, 09 fish catch, 0A jungle, 0B basketball, 0C tower/rope, 0D cave, 0E warehouse |
| `DA3B–DA42` | password being typed (ASCII). `1D:7500` compares it with 8 plain strings at `1D:7522`; `1D:73BA` loads 7 progress bytes from `1D:7433 + 7*index` |

## Player physics and damage

| Address | Meaning |
|---|---|
| `C18B` | post-hit invulnerability timer: set to `1E` by the damage routine (`13:4333`, also `13:4249`), counts down per tick at `00:05A7`; while nonzero, enemy contact is skipped (`13:4099`, `13:417E`) and Tommy blinks (bit 2 of `C788`) |
| `C792` | vertical speed (signed, down = +), added to Y at `00:2A03`; gravity +1 per tick (`00:2B22`), max fall 6 |
| `C12B` | jump-hold counter: the jump routine `00:25B0` keeps speed at −4 while it is < 9 |
| `C794/C795` | address of the player's state routine (`25B0` jump, `2732` falling, `215E` standing); `C796` = step |
| `C174` / `C1B3` | collectibles picked up / the stage's quota (from `00:1A67` by stage `C1B4` and difficulty); the HUD shows `C1B3 − C174`. At the exit, quota met = next stage (result `CF8C=2`), not met = back to the map |

Walking speed is a constant in the code: ±3 px per tick at `00:2302`/`00:2357` (ground) and `00:26EC`/`00:2725` (air).

## Not found yet

The full object table layout, and the minigame and plane-stage equivalents of the collision tables.
