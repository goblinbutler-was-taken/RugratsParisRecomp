# Speedrun tricks (research round 2)

Found by reading the movement code and testing in the headless runner with button-only input files. "Proven" means an
input file reproduces it; times marked "est." are estimates from distances, not measured against a real run.
One game tick is 3 frames. Jump is **B**. Everything was tested on the default difficulty (`DA1B = 0`).

## Ranked

| # | Stage | Trick | Saves | Status |
|---|---|---|---|---|
| 1 | Cathedral (final) | Gate B skip: finish without any right-side heads | 12.7 s minimum, est. ~20 s | Proven in a full run from the stage start (stage clear at frame 4720) |
| 2 | Warehouse | Never touch lantern D; touch A, B, E, F and C | est. ~30 s if the route touches D | Lantern counting proven; not run from the start |
| 3 | Reptar factory | Lower arc-machine skip with a damage double jump | ~7 s (462 frames measured) | Proven from the stage start |
| 4 | Cave | Ghost boost at goo pit A | est. ~3.5 s | Proven from the stage start |
| 5 | Factory | Press levers while moving; drift at tube exits | 9-12 frames per lever, 24-33 px per tube | Verified |
| 6 | Cave | Rat boost through the row-119 platform at the start | ~0.5 s | Proven from the stage start |
| - | Cathedral | Gate A skip | none on the fastest line (backup only) | Proven |
| - | Jungle | Remote plant pickup | none (costs ~2 s) | Proven from the stage start |

## Round 3: neutral drops and moving jumps, stage by stage

Every ledge on the fastest route was checked for a neutral drop, a drop + mid-air jump, and other ways off it, each
measured in frames to a fixed point further on, from the same saved state. Input files and route maps are in
`work/agents/round3/<stage>/` (proof inputs, `routes/*.png`). "Frames" are 60 per second.

| # | Stage | Trick | Saves | Proof |
|---|---|---|---|---|
| 1 | Cathedral | East-face descent with every drop neutral (slope and floor edges) | 207 frames (3.45 s) | Full run from the stage start: clear at 4438 vs 4720 (all four cathedral items) |
| 2 | Cave | Jump off the L2 lift early onto ledge (72, cols 6-8) | 234 frames, if it catches an earlier L3 car | From a saved state |
| 3 | Factory | Conveyor jump on row 113 (belt carries you over the barrier floor) | 114 frames | From a saved state |
| 4 | Factory | Conveyor jump off floor 135 onto belt 133 | 60 frames, one hit avoided | From a saved state |
| 5 | Cathedral | Pyramid route on the climb (pillar 22 to 22,34-37) | 57 frames, no ninja hit | Full run |
| 6 | Factory | Jump into tubes while walking instead of stopping under them | 12-36 frames per tube (7 tubes, ~160 total) | From saved states |
| 7 | Factory | Row 123 gap: neutral drop + mid-air jump down to lever (133,4) | 27 frames | From a saved state |
| 8 | Cathedral | Hop off the gate B top (exit touched in mid-air) | 27 frames | Full run |
| 9 | Warehouse | Full jump from the lantern-F tray straight onto bridge 2 | 24 frames | From a saved state |
| 10 | Jungle | Tap-jump (not walk) off the col-134 ledge | 3 frames | From a saved state |
| - | Warehouse | Lantern dupe at F (x2) to skip lantern E | est. 7-8 s | See "Warehouse lantern dupe" |
| - | Warehouse | Level 3: drop from (65,46-49) to (73,40-43) instead of crossing the sumo floor | 414 frames when the sumo floor is in its off phase | Chained hop measurements |
| - | Warehouse | Level 3: (59,18-20) straight to floor 65, skipping the (62,14-16) tray | 48 frames | From a saved state |
| - | Warehouse | Level 3: (60,56-59) straight to (65,46-49), skipping the (63,52-54) tray | 6-15 frames | From a saved state |

Per stage: cathedral 282 frames (4.70 s, one full run), factory ~402 frames (6.7 s, energy caveat below), warehouse
~90 frames plus the lantern-E skip (est. 7-8 s) plus 414 if the route meets the sumo floor's off phase, cave 234 if
the L2 exit catches an earlier L3 car (+9 other), jungle 3, temple 0, rope/tower 0 (a rope ride: no ledges, no jump).
Neutral drops themselves pay only in the cathedral (207) and the factory (27).

**When a neutral drop pays.** He falls straight down (0 px/frame sideways) while a walk-off or jump keeps moving
1 px/frame, so it only wins where the route goes straight down, turns back after the drop, or needs the mid-air jump to
start below the ledge. That is why most stages gain nothing from it and the cathedral's stair descent gains a lot.

**New engine facts.**
- A landing that causes fall damage has no landing lag (the hit puts him in the standing state). It costs 1 energy.
- After riding a factory tube down, B does nothing in the fall (steering still works).
- A, and B into a tube, still work during landing lag; landing near the downstream end of a belt during the lag pushes
  him off (brake in the air, or press B within ~6 frames of landing).

### Cathedral (round 3 run: clear at 4438)

Input file: `work/agents/round3/tower-final/inputs/full_v4.txt`, button-only from the stage start (energy ends at 8).
1. **Pyramid route (57 frames).** From the first pillar (22,18-21): walk off its right edge, walk down the left pyramid,
   B+RIGHT over the valley (the ninja stays below) onto the right pyramid's stairs, B+RIGHT again.
   Inputs from frame 2259: `2259 RIGHT / 2381 RIGHT+B / 2426 RIGHT / 2478 RIGHT / 2535 RIGHT+B / 2580 RIGHT`.
2. **Raven fix.** With the run 57 frames earlier, the raven near gate A hits the jump to the top-floor cap. Wait 15
   frames on the top-left platform: `2973 - / 2988 RIGHT / 3006 RIGHT+B / 3052 RIGHT` (cap at 3138, no hit).
3. **East-face descent (207 frames).** Let each cap drop land in the standing state on the stair slope (no direction
   during the fall), then on each floor: **LEFT 11 frames, release** (falls straight onto the floor below, no lag),
   **RIGHT 11 frames, release** (drops off the cap onto the next slope, no lag). Window: hold 11-13 frames, and the
   release tick must be the edge-crossing tick. Each floor cycle is 186 frames instead of 255; done on floors 31, 49, 67.
   Round 2's run pressed LEFT during the falls (normal fall, lag) and walked back right each floor.
4. **Gate B skip** as before (B+LEFT under the row-67 floor), then **hop off the gate top**: B+LEFT the moment the
   landing lag ends (B within 0-3 frames, held 3-12), then LEFT; the exit is touched in mid-air (27 frames).
- The top-floor cap drop uses the fall-damage landing (no lag, 1 energy). Releasing RIGHT 428-430 frames after landing
  on the cap gives a true neutral drop instead: 3 frames slower, no energy lost.
- Ruled out: neutral drop + B on the climb's downward hops (3 frames worse each: no sideways movement); clearing gate B
  with the mid-air jump (needs ~154 px, gets ~141); going under the stairs to skip floors 31/49.
- Untested idea: about 10 climb steps jump straight up into a stair-end block after walking 33-42 frames; jumping with
  the direction held should save most of that walking (`work/agents/round3/tower-final/tools/diag.py`).

### Reptar factory (~402 frames found)

The stage was measured as a chain of saved states from the start to the exit (12602 frames, 3:30). Each save below is
measured from the same state as the normal way. Energy caveat: this line takes ~21 walker hits and the stage gives
one +1, so energy was refilled in the test three times; a real run must jump several walkers (~21 frames each),
starting with the three on row 89.
- **Row 113 conveyor jump (114):** on the C belt (running with him), B+RIGHT, B held 30 frames; the belt push carries him
  over the barrier floor and the slow D belt to tube (20,105)'s column.
- **Floor 135 conveyor jump (60):** after lever (133,4), B+RIGHT held 30 onto belt 133 (now running right), walk off its
  end with the belt's momentum.
- **Tubes while moving:** tube (29,97) LEFT+B while walking (36, and a walker hit avoided), row-97 belt to tube (36,89)
  B+RIGHT on the last belt tick (30), tube (9,97) up RIGHT+B while walking (30), tube (36,105) B+RIGHT from the D belt
  (27), tube (4,41) LEFT+B on the slope (24), belt 60 to belt 61 tap hop instead of a full jump (21), tube (36,41)
  RIGHT+B on the slope (12), tube (9,97) down: belt hop then DOWN (9), tube (20,185) exit: RIGHT for 18 frames then LEFT
  (12, monitor 1 still counts).
- **Row 123 gap neutral drop + mid-air jump (27):** hold LEFT to the gap, release on the edge-crossing tick, fall
  straight, B+LEFT 42-44 frames after crossing, B held 30+, keep LEFT. The apex stays under the left floor of row 123;
  he lands on belt 129 at x=250 instead of 285. Two 3-frame windows.
- **Required lever, changes round 2's maze line:** after 6 lever presses the D belts run left, so belt 57 pushes away
  from ledge (25,54). Go up the left side of the maze, press lever (57,36) on row 59 right (the one that looks like it
  toggles nothing), come back to belt 57 and jump to (25,54). Lever (39,30) flips them back for the return.
- Ruled out: neutral drops at row 163 / platform 175 / platform 185 / the row-123 gap on the way back / (25,54) toward
  belt 57 (21 frames slower); skipping lever (145,36) by dropping off row 147 (a wall stops it); walking off row 59
  right's left edge (misses belt 61); B after a tube ride down.

### Warehouse and cave (round 3)

Neutral drops gain nothing in either stage: every drop on the routes goes forward or into a gap, where a walk-off or
jump keeps its sideways speed.

**Warehouse, lantern part.** From the lantern-F tray (82, cols 51-54), one full jump east (B+RIGHT, hold B, his centre
at X 867-879, B on frames 27-42) passes over tray 85 and lands on bridge 2 at X=1005: 24 frames vs walking off to tray
85 and jumping from there (needs the 6th count, see the dupe below).

**Warehouse, level 3 (moving platforms).** Every platform moves 1 px per 3 frames and is frozen until Tommy comes
within 256 px, so the waits depend on when you arrive and time saved earlier carries through. The sumo floor
(65, cols 38-45) is the same: frozen while he is far away, then on ~384-400 frames, off ~384-400. Platforms (row, X of
his centre): A 73 952-1048, B 72 808-952, C 69 840-1016, D 68 1016-1176, E 63 1000-1128, F 60 968-1064, G 70 504-648,
H 73 376-616, I 71 216-376, J 66 312-392, K 63 344-472 (map: `work/agents/round3/cave-warehouse/routes/wh_level3_platforms.png`).
Measured route, ladder top to the last ladder, about 3633 frames: (74,67-70) → A → B → C → D → floor 65 east → E → F →
(60,56-59) → (63,52-54) → (65,46-49) → drop to (73,40-43) → H → I (the two longest waits, 642 and 465 frames) →
(68,18-20) → J → K → (60,28-30) → (59,23-25) → (59,18-20) → floor 65 at the ladder.
- **Drop from (65,46-49) to (73,40-43) instead of crossing the sumo floor: 414 frames** when the crossing would hit the
  floor's off phase (on platform I at 1455 vs 1869); less with a luckier phase. After the crossing you still have to
  come down to G/H anyway, because K is 22 px out of reach from (65,34-37).
- **(59,18-20) straight to floor 65 (48 frames):** `0 LEFT+B`, `45 LEFT`, skipping the (62,14-16) tray.
- **(60,56-59) straight to (65,46-49) (15 frames, maybe ~6 net):** skips the (63,52-54) tray.
- The owner's "timed jump to a ledge on the left that skips 2 platform waits" was not found: every leftward jump from
  the two "up-right, up-left, left, left" sequences (floor 65 east → E → F → (60,56-59), and K → ... → (62,14-16)) was
  tested and an arc check rules out the rest. Untested: damage boosts off the floor-77 ninjas.
- Ruled out: E to (60,56-59); K to the (62,14-16) tray (10 px short); B or C straight to (73,40-43) (25-32 px short);
  G to (68,28-30) (works but J is 4 px out of reach: dead end); G to H instead of waiting (69 worse).
- Caveat: these are separate hops chained from a warped start on floor 77, not one full replay, so the A/D/E waits
  may differ by a few tens of frames in a real run.

**Cave.** Lifts and pit platforms run on fixed cycles from stage start (L3 offers a car every ~675 frames, L4 every 435).
- **L2 early exit:** jump LEFT+B off the car while it is still ~51 px below the (72, cols 6-8) ledge, land there, hop
  up-left onto (71, cols 0-5): on row 71 at frame 402 vs 636 riding to the top (234 frames). Round 2's planned walk-off
  exit fails (falls to row 78). Whether it catches an earlier L3 car is not measured.
- (30, cols 29-31) west down to floor 33 after L3: full jump 6 frames faster than walking off; start floor into pit A:
  tap B 3 frames (absorbed by the ghost-boost timing).
- Not done: L1/L3/L4 early exits (`lift.py` is written), an L2 → L4 run for the car timing.

### Warehouse lantern dupe (how it works)

**Correction to round 2:** the bridge to the second ladder needs **6** lantern counts, not 5 (bridge 1 needs 3).
Round 2's test states carried a fake extra count from a warp. With A, B, C, E, F alone (5) the jump falls to floor 101.

| Count | Bridge 1, row 113 | Bridge 2, row 89 |
|---|---|---|
| 1 / 2 / 3 | cols 13-16 / 13-18 / 13-24 (complete) | nothing |
| 4 / 5 / 6 | complete | cols 69-70 / 67-70 / 62-70 |

**Mechanism (bank 14).** The lantern handler (`14:4832`, every tick) counts a touch when Tommy is standing and the
cell in `C239` is a lantern. The "already lit" list (`DC00` in WRAM bank 5) remembers **the 16-px cell Tommy stood in**,
not which lantern it was. `C239` is only refreshed while Tommy is standing, so after a jump it still says "lantern" on
the first standing tick after landing, while Tommy is in a new cell: +1 count, +100 points, one dupe per jump. Walking
enemies call the same probe and overwrite `C239`, which is why it only works where no walker is active.

- **F: works every time, any number of times.** Jump from under lantern F (col 53) and land in any other cell (the F
  tray's cols 51/52/54, or the row-85 tray). Proof it worked: +100 points when the landing lag ends.
  Single dupe on the way to bridge 2 (from 4 counts): `0 RIGHT / 12 RIGHT+B / 15 RIGHT / 110 RIGHT+B / 170 RIGHT`.
  B any time while his centre is under F (about 13 frames walking right), B held 15 frames or less to land on the
  row-85 tray, second B at frames 96-142. Costs 21 frames vs already having 6 counts. A second dupe first: a hop that
  drifts one LEFT tick (3 px) back over the col-52 edge (the "slight angle"), then the same jump: +66 frames.
- **C:** only sometimes (14 of 150 short right hops), depending on where the floor-89 east walker is.
- **A, B, D, E:** never: walkers on floors 113 and 89 keep overwriting the probe.
- **Route:** C cannot be skipped (the first ladder needs 3 and A, B can't be duped). Best: **A, B, C, F + 2 F dupes,
  skipping E** (87 frames of dupes against an E detour of about 32 extra columns plus a climb, est. 8-9 s): **est. 7-8 s
  saved** if the record run already dupes F once. Never touch D. The test states were built with warps, so enemy
  positions differ from a real run; no walker was near F in any test.
- **No other counted object can be doubled:** jungle plants use the same stale probe but flag the nearest plant;
  cave valves, rope items, cathedral heads, factory monitors, temple mirrors, vases and levers all key on the object's
  own cell or state.

Files: `work/agents/round3/lantern-dupe/` (proof inputs and screenshot sheets in `proof/`, log in `notes.txt`).

### Jungle and temple (no neutral-drop saves)

Every way down on the jungle route is a gap jump (a neutral drop has no sideways speed), a vine bridge or one of seven
vines (each starts under a one-way floor in a walled shaft, and nothing lets go once on); in the temple every level
change is a ladder. The only save is a tap-jump off the col-134 ledge (3 frames). Also: at the row-12 shelf end
(col 61) jump the 4-tile gap (B+RIGHT, 9-frame window) rather than dropping (24 frames).

**Temple light puzzle (solved from the code).** Stand on a stand tile and press A: the nearest mirror turns one step
(presses can be tapped while walking across). A beam passing a node opens its wall for good; the exit opens when both
beams cross node 24 (col 57 row 49). Presses from the start, default difficulty: stand col 101 row 23 A x2; col 80 row 23
A x2; col 90 row 39 A x2; col 100 row 51 A x3; col 63 row 51 A x1; in the vase chamber, floor-46 stand A x1 (left vase)
then x3 (right vase, beam up); floor-39 stand the same; floor-32 stand A x1 (5th vase); back at col 63 row 51 A x1;
col 51 row 51 A x1: the exit opens. Confirmed by poking the final mirror values; not yet played from the start.

## Movement rules (shared code, every side-scrolling stage)

- **Solids do not exist from below.** Upward movement is never collision-checked. Any tile 1-3 rows above the floor, in
  the column Tommy's centre is in, can be jumped through and stood on. Inside a thick solid each full jump climbs 3
  rows. He can leave sideways only by jumping with a direction held, within 9 px of the open side. He can never enter a
  solid sideways.
- **Damage double jump.** Hold B through an enemy hit during the first 14 ticks of a jump (or in a fall): he is put in
  the standing state in mid-air and a fresh full jump starts. Up to ~92 px of height instead of 46. Costs 1 energy.
- **Neutral drop.** Leave a ledge so that the tick his centre crosses the edge is the last tick with a direction held
  (tap for 3 frames or less within 3 px of the edge, or be carried off by a conveyor). He falls in the standing state:
  B anywhere in the fall is a full mid-air jump, the landing has no lag, and there is no fall damage. Pressing a
  direction without B ends it.
- **Landing lag.** Every landing from a jump or fall is 6 ticks (18 frames) with no movement; nothing cancels it.
  Walking and air speed are both 1 px/frame, so:

  | Move | Frames lost vs walking |
  |---|---|
  | Any jump (tap or full) | 21 |
  | Jump onto a ledge 3 tiles up | 24 |
  | Short hop onto a 1-tile step | ~33 |
  | Walk off a ledge | 24 |
  | Tap-jump off a ledge | 21 |
  | Neutral drop | 18 (1 tile), 24 (2 tiles), 33 (3 tiles) |

  So: never jump on flat ground, hold B fully on steps up, tap-jump off edges, and take one long jump over a staircase.
- **Numbers.** Full jump 46 px up and 72 px across; a ledge exactly 3 tiles up is reachable. Coyote time is 1 tick.
  A jump from a conveyor keeps its push (5 px/tick, ~7.5 tiles). A hit on the ground is a 4 px step back and 90 frames
  of invulnerability.
- **Walls** check one point 9 px ahead of his centre: 14 px above the feet when walking, 6 px above the feet in the air.
  Head and body are never checked.
- **Objects** only run while within 256 px of Tommy (factory, jungle); the cave's lifts and pit platforms run on fixed
  cycles from stage start.

## Cathedral (final stage)

The exit never checks the head count on any difficulty. The heads only open two one-tile-thick gates: gate A (west end
of the top floor) on 4 left heads, gate B (east side of the exit room) on 4 right heads.

**Gate B skip.** From the east end of the row-67 tower floor (the room above the exit):
1. Stop on the last step of the half-tile cap at the east edge, so Tommy drops in the standing state.
2. Press **B+LEFT** 37-42 frames into the fall, when his feet are about 4 tiles below the floor (6-frame window).
3. The mid-air jump carries him left under the floor onto the top of the closed gate. Walk left off it into the exit room.

Up to 9 frames late he lands one row inside the gate: one full jump, then hold LEFT (1.55 s lost). Earlier or later
than that he lands outside the gate with 1 energy lost.

On the fastest climb the left-side heads are stepped on anyway, so gate A is already open; the **gate A skip** (jump to
the 8 px cap left of the gate, tap LEFT, B+RIGHT 28-33 frames into the fall) is only a backup after touching a trap head.

Full button-only run from the stage start: first pillar top 195, top-left platform 3024, top floor 3174, east stairs
3723, floor-67 east room 4332, exit room 4671, clear 4720 frames.

## Reptar factory

**Lower arc-machine skip.** The "no jump under a live arc" test only applies while standing on the floor.
1. Lever 1, tube 1, walk left on row 201, tube (4,193). Never go right to the other two levers.
2. On row 193 stop with Tommy's centre 0-5 px left of the machine's left edge. If B does nothing, tap LEFT once.
3. Wait for the walker under the machine (it only moves while you are within 256 px; ~9 s).
4. When it is 1.5-4 tiles ahead (a 2 s window), hold RIGHT and tap B.
5. The hop lands on the walker. Press B again at the hit, release within 18 frames, keep RIGHT held: he is sucked up
   the tube through the live arc. Costs 2 energy. Holding the second B too long misses the tube.

Also: the five monitors are the collectibles (quota 3/4/5) and all sit on the forced path; the red pillars at the start
are doors opened by levers; spikes and arcs never hurt; never hold B while walking under a live arc.

## Warehouse

No quota. Lantern touches are counted. (Round 3 correction: bridge 1 needs 3 counts and the bridge-2 jump needs 6,
see "Warehouse lantern dupe" above; round 2's "5" came from a warp artefact.) Lanterns: A (105,31), B (105,42),
E (81,23), F (80,53), C (104,81), D (93,79, ~128 columns of walking: never touch it).

## Cave

Quota 5 of 8 valves (6 and 7 on higher difficulties). Lifts run on fixed cycles from stage start (the first offers a
car every 963 frames). **Ghost boost:** walk through the goo of pit A, stand under the pit ghost (x 348-354), hold B
through its hit: the mid-air jump clears the 4-row side onto the floor by valve 2. Untested at pits D, E and F.

## Jungle and temple

Jungle: quota 6 of 13 plants; six lie on the way to the exit, which is reached from the bottom-left. Mounds are
trampolines when landed on with B held; vines only go down. Temple: nothing found; the mirror puzzle was not solved.

## Ruled out

Entering a solid sideways; dropping through one-way floors; knockback as a speed boost; jump buffering; cancelling
landing lag; a vertical zip inside the factory walls; the arc skip at the upper machine; jumping the factory barriers;
jumping up through cave floors or temple trapdoors; slide-into-wall on steep slopes (no such geometry found).
