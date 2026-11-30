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

## Walking speed

Walking speed isn't in RAM. It is the operand of four instructions in bank 0, ±3 px per step. A stage runs its logic every third frame, so that is 1 px per frame.

| Operand at | Instruction | Where | Notes |
|---|---|---|---|
| `00:2302` | `add a,$03` (`C6 03`) | ground, right | followed by `adc a,$00` on the high byte |
| `00:2357` | `add a,$FD` (`C6 FD`) | ground, left | −3 as a byte; `adc a,$FF` on the high byte, then X is clamped to ≥ 4 |
| `00:26EC` | `add a,$03` (`C6 03`) | air, right | A already holds `C045`; then `add a,(hl)` / `adc a,$00` |
| `00:2725` | `sub $03` (`D6 03`) | air, left | `e = C045 − 3`, then `X.lo + e` / `adc a,$FF` |

`C044` is the conveyor carry: `14:5242` sets it to `+2` or `$FE` (−2) while Tommy stands on a special-type `04`/`06` tile, and moves him by the same amount each step. `C045` is a copy taken when a jump starts (`00:24FD`) and again when the standing state resumes (`00:27DD`), so a jump keeps the belt's momentum.

Before X is written, `00:2A07` tests **one point** at the new position (X + `$26` or X + `$1A`, chosen by the facing bit in `FFD3`; the ground code passes Y − 8). A cell whose `D600` type is `01` never blocks. Otherwise the step is refused on the ground only if the cell's `D500` type is `01`, and in the air for any non-zero `D500` type. A refused step doesn't move Tommy at all, so he can stop a few pixels short of a wall.

**The cheat** (End key, `--cheat speed=N`, 1–6). The recompiler emits a runtime variable for these four operands instead of the constant (`LIVE_IMM` in `tools/recomp.py`, `rc_walk_speed` in the runtime). The interpreter executes the same instructions from ROM in the interpreter edition, with `--interp`, and in the recompiled build when an interrupt returns into the middle of a block, so SameBoy's read callback answers those four operand fetches with the same value (`tools_read_filter` in `runtime/tools.c`; it only acts when `pc` is one past the operand, so a data read of the byte isn't touched). Recompiled and interpreted runs stay frame-identical with the cheat on (speeds 1, 2, 4, 5, 6, random input, up to 20,000 frames), and with it off nothing is hooked.

Findings from testing other speeds in the factory:

* **Walls.** A point test at the destination can't skip a 16 px tile with a step of 16 px or less. Walking into the walls of the start chamber at 1–12 px from different offsets, X always stayed inside the same limits (22–121); the gap left to the wall is at most speed − 1 px.
* **Slopes** (the 1:2 staircase of rows 17–18, left side). Up and down at 1–12 px Tommy stayed on the surface and the state never left `215E`. Going down, Y equalled the speed-1 path at every X; going up it was within 1 px of it, the 1 px being a quirk at the cell seams that speed 3 shows too. So the floor follower evidently works from the cell under him, not from his last height.
* **Camera.** It moves at most 8 px per step. Player X − camera X while walking right settles at 13 (speed 3), 34 (6) and about 41 (7); at 8 it was still growing (47) when the floor ran out, and at 12 it reached 118 in under two seconds, which is the edge of the screen. Off-screen objects are frozen. Hence the cap of 6.
* **Slow speeds in the air.** The air arithmetic is 8-bit with a fixed high-byte correction, and it is only right while `C045 ± speed` still has the sign of the direction pressed. With `C045 = +2`, pressing left at speed 1 or 2 gives `e ≥ 0`, no borrow, and the `adc a,$FF` then takes 256 px off X (observed: X 146 → 65426). The game's own 3 is the smallest value that works. The cheat therefore uses 3 at the two air operands while `C045 ≠ 0` and the chosen speed is below 3.
* **Speed 0** would break the ground-left case the same way, so the minimum is 1.
* **Random input**, 6,000 frames per run: 8 runs at each speed 1–6 from the start chamber, and 12 runs at each of 1, 3, 5 and 6 from the row-19 ledge. The only positions inside solid tiles were the two known glitches ([glitches.md](glitches.md)): the lift clip-through (seen at 3), and the stepped outer wall above the row-17 ledge, entered by a jump (5 and 6) and once sideways under the overhang while falling (6). The sideways entry wasn't reproduced at 3, but the test is a single point below his head, so nothing about it depends on the step size.

**Doors.** The red pillars beside the start chamber (columns 10–11 and 30–31, rows 203–208, metatiles `ED`–`F0`) are doors, not walls. In a random-input run the `D500` entries of `ED` and `EE` went from `01` to `00`, and Tommy then walked through the left pillar. What opens them wasn't traced (presumably the levers). The collision overlay reads `D500` live, so it shows the change.

## Not found yet

The full object table layout, and the minigame and plane-stage equivalents of the collision tables.
