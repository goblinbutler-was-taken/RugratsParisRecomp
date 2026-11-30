# Glitches: how to reproduce

All in the Reptar-bot factory tower. Run them with the headless runner from a save state of that stage, as in the examples below. In the game itself, press F2, click the level map to warp, and play the inputs by hand. Jump is **B**.

```
RugratsParis_cli.exe <rom> --headless --load-state factory.state --warp COL,ROW --input FILE
                     --frames N --overlay collision,sprites --screenshot shot --every 30
```

`--warp COL,ROW` puts Tommy's feet on metatile row ROW. His body centre ends up at about column COL − 1.5. Input files hold `<frame> <BUTTONS>` lines, and each line holds until the next one.

## 1. Wall climb into the void (softlock)

Jump up into the stepped solid outer wall at the top of the tower. There's no ceiling bump, and the game never pushes Tommy out, so each jump takes him about two rows higher inside the wall. He ends above the drawn level at y = 0 and can't move until the timer runs out.

Left side, from the row-17 ledge (`--warp 12,16`, 800 frames):

```
0 -
60 LEFT+B
100 -
130 B
170 -
200 B
240 -
270 B
310 -
340 B
380 -
410 B
450 -
480 B
520 -
```

Approaching it while playing normally works too: start on the row-19 ledge (`--warp 17,18`) and alternate `LEFT` with `LEFT+B` every 70 frames. On the right side, use `--warp 33,16` with `RIGHT+B` first.

## 2. Lift clip-through

Ride the lift beam at columns 20–21 **down** over the machine block. Tommy sinks through the one-way floor (row 33), the solid block (row 37) and the spike row (row 38) with no damage, and lands on the row-41 floor (`--warp 23,32`, 200 frames):

```
0 -
60 DOWN
200 -
```

The same works at `--warp 23,184`, where he drops through rows 185–190 to row 193. Going back up isn't possible.

## Tested and ruled out

- The pillar gap on row 72 (columns 6–7 and 16–17) can't be reached. Even when warped there in mid-air, the pillars block Tommy.
- Slope-to-corner seams (rows 17–19, 29–33, 49–54, 121–124, 133–143, 181–185) held up through about 2,300 scripted and random-input runs.
- The one-way ledges cut into the outer walls always block him at the wall column.
- The yellow columns are lift beams, not ladders.
- Dropping through the one-way starting floor doesn't work.
