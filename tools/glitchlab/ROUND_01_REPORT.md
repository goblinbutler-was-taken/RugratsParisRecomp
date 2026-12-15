# Glitch Lab round 1 (2026-12-14)

The first runs of `tools/glitchlab`, on the Rugrats in Paris (USA) recomp CLI. Everything here is research: a
candidate is a lead until someone replays it by hand. Run folders are under `work\glitchlab\runs\` (not in git).

## Known answers: did the lab find the glitches we already know?

Plain macro fuzzing, with no hints about the answer (`tests/test_known_answers.py`, about 50 s for all three):

| Known glitch | Setup | Found? | Trials until found | What the candidate shows |
|---|---|---|---|---|
| Wall climb into the void | factory, `--warp 12,16` (setup-only) | yes | within the first 28 | `in_wall`, 12 rows up inside the wall, frozen at (118, 16), the same spot as `top.state` |
| Lift clip-through | factory, `--warp 23,32` (setup-only) | yes | within the first 28 | `in_wall` at row 36, comes out 2-3 rows below, lands on row 41, energy unchanged |
| Lantern dupe at F | warehouse `F4.state` (warp-built, setup-only) | yes | within the first 28 | `counter_anomaly`: lantern count `DC00` +1 while Tommy stands in col 51/52/54 or on the row-85 tray, not under F (col 53) |

Missed: none of the three. Not tested yet, because no state or detector targets them: the gate B skip
(`exit_without_quota` should catch it from a cathedral state), the damage double jump (`height_gain` with an energy
drop), neutral drops (`odd_state`), the cave ghost boost and the factory arc-machine skip.

Every candidate replayed identically from its own `setup.state` + `input.txt`, and its `at_event.state` loads at
the moment of the glitch.

## First real campaign: cave from the stage start

`campaigns/cave_start_fuzz.json`: `work\agents\levels\sel\id0D.state` (faithful: no warp, no poke), 1800-frame
trials, macro fuzz with 70% novelty extension, 14 workers, 30 minutes.

- **Throughput:** 1876 trials in 30 min, **3,740 trials/hour** (1800 frames each, about 1.9 million frames per
  hour). The first attempt managed only 400/hour: the cave rewrites non-solid `D500` entries every few frames, and
  the unreachable-cell flood fill reran for every sample. It's now cached by the solid mask (25 s to 0.3 s of
  detection per trial).
- **Coverage:** 486 cells, columns 2-48, rows 110-126. The trials never left the start floor band: no lift was
  ridden to another level, and no ghost boost turned up.
- **Hits:** `in_wall` 1649, `odd_state` 293, `novel_state` 147, `height_gain` 10. 12 signatures, 12 candidates.

### Candidates

| Signature | Hits | What it is | Verdict |
|---|---|---|---|
| `in_wall_0D_c8..13r119` (7 signatures, 2 `_deep`) | ~1650 | Jumping up into the solid row-119 platform above the start floor, rising up to 3 rows inside it, then dropping back out below | **Known**: "solids do not exist from below" (the movement rules in `docs/speedrun-tricks.md`), the platform the rat boost goes through. Nothing new. |
| `height_gain_0D_c8r115`, `c6r114`, `c6r115` | 10 | A jump that rises 61 px instead of 46, off the rising lift by the start | **Real, small: lift-carry jump** (see below) |

### Lift-carry jump (the 61 px lead, checked by hand)

Land on a rising lift car and **hold B during the 18-frame landing lag** (any frame of it; from the stage start:
`0 - / 15 RIGHT / 35 LEFT+B / 80 - / 90 B`). The jump starts on the first standing tick, before the car has pulled
Tommy up to it, and the car's 1 px per tick carry then stays on him for the whole jump and fall, even after he
moves sideways off the car:

| | B held through the lag | B pressed 2+ ticks after the lag |
|---|---|---|
| Rise from takeoff | 61 px (5 px/tick) | 47-50 px (4 px/tick) |
| Fall speed | 5 px/tick | 6 px/tick |
| Jump right: lands | 80 px away, 108 frames | 68 px away, 96 frames |

Measured on the first lift (object `C840`, x 72) from the faithful stage-start state. The interpreter (`--interp`)
gives the same frames (hash logs identical), so it is the game, not the recompiler. Not checked on a second
emulator, on other lifts, or on a descending car (where the same carry should shorten the jump). It is 12 px of
extra reach and 15 px of extra height: worth trying where a lift exit is a few pixels short (the L2 early exit in
`docs/speedrun-tricks.md`), not a skip by itself. Why the carry sticks wasn't traced in the code.
Replay any of them: `python tools\glitchlab\lab.py replay work\glitchlab\runs\cave_start_fuzz-20261214-151348\candidates\<sig>`.

### Ruled out (this run)

- No clip, zip, out-of-bounds or unreachable pocket anywhere on the start floor band (cols 2-48, rows 110-126) in
  1876 trials apart from the known row-119 platform.
- No `counter_anomaly` on the valve count (`C174`) in that band.

## Detector false positives found and fixed this round

- **Tube or stage exit:** riding a factory tube into a minigame clears the player object (state 0000, x = y = 0),
  which first looked like "in a wall at (2,2)". Detectors now stop at the first inactive sample, and the trial gets a
  low-weight `left_stage` instead.
- **Side body points:** a side point (l/r) overlapping a step edge in the air isn't a clip, because the body is
  never collision-checked. `in_wall` now needs the feet or middle point.
- **Lift-beam snap:** grabbing a lift beam moves X by about 11 px in 2 frames. The `zip` limit is now 3 px/frame + 10.
- **Lift rides:** a fall with vy 0 (carried by a lift car or standing on an object) now counts as ground for
  `height_gain`.
- **Ranking:** a clip that comes out 2+ rows past where it went in and lands now outranks one that only pokes in, and
  deeper climbs outrank shallow ones. Before this, the best card for a signature could be a weaker example of it.

## Next round

1. A `known` list in campaign files (signature patterns to downweight), so the row-119 platform doesn't take 88% of
   the hits.
2. Cave states further up (`work\agents\round3\cave-warehouse\states\c30/c63/c92/c108/c118`, `L2car*`) to get past
   the start floor; pits D-F for the untested ghost boost.
3. Try the lift-carry jump at the L1-L4 exits, and trace why the carry sticks (`--watch C782` on the jump frames).
4. Known-answer states for the gate B skip (cathedral) and the damage double jump (factory arc machine).
