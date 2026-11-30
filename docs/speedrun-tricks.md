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

No quota. Lantern touches are counted: touches 1-2 build the first bridge, 3-5 build the second, the 6th does nothing.
Cheapest five: A (105,31), B (105,42), E (81,23), F (80,53), C (104,81). Lantern D (93,79) is ~128 columns of walking.
With 4 touches the jump from the tray (row 85, cols 55-59) misses bridge 2 by 5 px.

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
