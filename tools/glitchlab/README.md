# Glitch Lab

A robot for the boring half of glitch hunting. It loads a savestate, runs thousands of input variations through the
headless runner (`build\RugratsParis_cli.exe`, hidden, in parallel), reads RAM, and keeps only the trials where
something odd happened. Each odd thing becomes a **candidate**: a folder with the start state, the exact input file,
a savestate at the moment of the glitch, screenshots and a RAM trace, listed on a review page.

It is a research tool. A warped or poked setup is labelled **setup-only**, and a candidate is a lead, not a proof.

Python 3.10+ standard library only. Run everything from the repo root.

## Run it

```
python tools\glitchlab\lab.py campaign tools\glitchlab\campaigns\known_wallclimb_fuzz.json
python tools\glitchlab\lab.py campaign FILE --trials 500 --minutes 10 --workers 8 --seed 3
python tools\glitchlab\lab.py review                 # rebuild the newest run's index.html, print its path
python tools\glitchlab\lab.py replay work\glitchlab\runs\<run>\candidates\<sig>   # re-run from its own files
python tools\glitchlab\lab.py states                 # which stage/position each savestate holds
python tools\glitchlab\lab.py map work\agents\glitch\factory.state --warp 12,16 --rows 0-24
python tools\glitchlab\lab.py dash                   # live dashboard on http://127.0.0.1:8765/
python -m unittest discover -s tools\glitchlab\tests -v   # acceptance test: rediscover the known glitches
```

**ROM.** Found in this order: `GLITCHLAB_ROM`, `work\glitchlab\local.json` (`{"rom": "..."}`, written the first
time one is found), `build\RugratsParis.ini` (`rom=`), then the old proto-lab location. It must be the USA dump
(CRC-32 `8b195237`). If none is found, the error says where to put the path.

**Output** goes to `work\glitchlab\runs\<campaign>-<time>\` (ignored by git, like the states):

| File | What |
|---|---|
| `index.html` | the review page: one card per candidate, screenshots, replay commands, verdict buttons (kept in the browser, "export" downloads `queue.jsonl`) |
| `trials.jsonl` | every trial, boring ones too: params, inputs, flags, score, end position |
| `summary.json` | throughput, hits per detector, top signatures (written at the end) |
| `status.json`, `heat.json` | live progress and level-map heat for the dashboard, rewritten every 2 s and on exit |
| `map.json` | the decoded collision grid, start cell and baseline path, written once after the baseline |
| `queue.jsonl` | verdicts given in the dashboard (one line per change; the last line per signature wins) |
| `stop` | create this file (or press Stop in the dashboard) to end the trial loop cleanly; candidates are still written |
| `candidates\<sig>\` | `setup.state`, `input.txt`, `at_event.state` (2 frames after the event), `end.state`, `strip.png` (around the event, collision overlay), `overview.png` (whole trial), `ram.csv`, `card.json` |

To look at a glitch yourself: `build\RugratsParis.exe <rom> --load-state <candidate>\at_event.state`, or replay it
from the start with the `replay_cmd` on its card (same flags as the docs: `--load-state setup.state --warp C,R
--input input.txt`).

## Dashboard

```
python tools\glitchlab\lab.py dash                 # then open http://127.0.0.1:8765/
python tools\glitchlab\lab.py dash --port 8800
```

A small standard-library web server, reachable from this PC only (127.0.0.1). It lists every run in
`work\glitchlab\runs`, live ones first, and refreshes the open run every 2 seconds:

- progress bars for trials and minutes against the budget, trials/hour, seconds per trial, workers, flagged
  trials, signatures and candidates written;
- trials and detector hits over time (hover for values), hits per detector, and the latest trials;
- signatures as they are found (new ones flash), with score, hits and the trial and time they first appeared;
- the level map: collision grid, where trials went (blue, darker = more), where they ended (×), where detectors
  fired (one colour per detector, filterable), the do-nothing baseline path and the start/warp cells. Hover a cell
  for its counts;
- candidate cards with screenshots, replay commands (copy buttons), file links, and real / needs-work / junk
  verdicts plus a note, saved to `queue.jsonl` in the run folder;
- **Start campaign** (any file in `campaigns\`, with optional trials, minutes, workers, seed overrides) runs it in a
  hidden process and logs its console to `work\glitchlab\logs\<run>.log`; **Stop run** asks it to finish the
  current batch and write its candidates.

Candidates are only written once the trial loop ends, so during a run watch the signature list. Runs made before
the dashboard existed show their summary and end/flag cells, without time series or the collision map. A run whose
process died without a final status is shown as crashed.

## Campaign files

JSON, paths relative to the repo root (the comments below are explanation only; JSON allows none):

```json
{
 "name": "known_lift_fuzz",
 "why": "what this tests",
 "state": "work/agents/glitch/factory.state",
 "faithful": null,               // null: setup-only if there is a warp or a poke; true/false to say so yourself
 "warp": [23, 32], "warp_at": 10, // optional, setup-only
 "frames": 400, "dump_every": 2,
 "strategy": {"name": "fuzz_macros", "params": {"novelty": 0.3}},
 "baseline": {"inputs": [[0, "-"]]},
 "detectors": {"enabled": [...], "weights": {"zip": 10}, "params": {"max_rise": 60, "softlock_frames": 240},
               "counters": [{"name": "lit", "types": [5]}, {"name": "coll"}]},
 "budget": {"trials": 2000, "minutes": 20}, "seed": 1, "threshold": 20, "max_candidates": 25,
 "stop_when": {"det": "in_wall"}
}
```

Strategies: `fuzz_macros` (weighted macros: walks, jumps with B held 1-30 f, taps, mashing, hit waits; novelty
search extends trials that reached new cells), `window_sweep` (shift/hold sweeps of a given input), `wall_probe`
(warps next to every wall or overhang near the start and tries approaches), `script` (run given inputs).

Detectors (`glitchlab\detectors.py`): `in_wall`, `oob`, `zip`, `unreachable_cell`, `counter_anomaly`,
`height_gain`, `softlock`, `exit_without_quota`, `odd_state`, `novel_state`, `left_stage`, plus `crash`.
Detectors that fire on the do-nothing baseline are ignored for that campaign. A trial's **signature** is
detector + stage + 16-px cell of the first event + how it ended (`_deep`, `_stuck`, `_left`). The best trial
per signature becomes the candidate, and the hit count is a rough robustness figure.

## Add a strategy

In `glitchlab\strategies.py`, subclass `Strategy` and register it in `STRATEGIES`:

```python
class LedgeDrops(Strategy):
    name = 'ledge_drops'
    def __init__(self, params, ctx):        # ctx: .frames .warp .seed .input_start .map .region .start_cell
        super().__init__(params, ctx)
        self.todo = iter(range(params.get('n', 100)))
    def next_batch(self, k):                # up to k plans; [] when done
        return [{'inputs': [(0, '-'), (self.ctx.input_start, 'RIGHT'), (self.ctx.input_start + i, '-')],
                 'warp': self.ctx.warp, 'params': {'release': i}} for i in itertools.islice(self.todo, k)]
    def observe(self, plan, samples, features):   # optional: learn from each finished trial
        pass
```

Then use `"strategy": {"name": "ledge_drops", "params": {"n": 60}}` in a campaign. Inputs are `(frame, buttons)`
pairs, each held until the next (`RIGHT+B`, `-` for none). Frames count from the state load; a warp lands at
`warp_at` (10) and holds 20 frames, so start inputs at `ctx.input_start`.

## Add a detector

Write `def my_det(samples, ctx, plan) -> list[event]` in `detectors.py` (use `_live(samples, ctx)` to skip
the warp and anything after the player leaves the stage, and `_ev(...)` to build the event), add it to
`DETECTORS` and give it a default weight in `WEIGHTS`. A sample is the watch list in `ram.py` (`x`, `y`, `vy`,
`st`, `energy`, `coll`, `lit`, ...) plus the live `d500`/`d600` tables.

## Add a backend (another emulator or recomp)

`backend.py` is the only emulator-specific part. A new backend needs:

1. `run_trial(spec) -> TrialResult` that loads `spec.state`, applies `spec.inputs` / `pokes` / `warp`, and returns
   one sample dict per `dump_every` frames with at least `f`, `x`, `y`, `st`, `energy`, `act`, `mapbank`, `width`
   (rename to your game's meanings in `ram.py`), and can save a state and screenshots when asked.
2. A `ram.py` watch list for the game, and a map decoder like `levelmap.py` if the detectors need collision.

Batch mode (one process per trial, like this CLI or Mesen2 `--testrunner`) is the simplest. For an emulator with
slow start-up (BizHawk, mGBA), keep one process alive and loop "load state, play inputs, write samples" in Lua,
reading jobs from a file or socket. See the design notes for Chrono Trigger (Mesen2) and Golden Sun (mGBA).

## Known answers (acceptance test)

`tests\test_known_answers.py` fuzzes with no knowledge of the answer and must flag:

- **Wall climb into the void** (factory, `--warp 12,16`): `in_wall`, ending above the level at y <= 16.
- **Lift clip-through** (factory, `--warp 23,32`): `in_wall` in rows 33-39, landing on row 41.
- **Lantern dupe at F** (warehouse `F4.state`): `counter_anomaly` on the lantern count `DC00`.

## False positives seen so far

- A side body point (l/r) overlapping a step edge in the air: the body is never collision-checked, so these are
  ignored; only the feet/middle points count for `in_wall`.
- Tube rides into minigames or stage exits clear the player object (state 0000, x = y = 0): detectors stop at the
  first such sample and the trial gets a low-weight `left_stage` instead.
- Lift beams snap X by about 11 px when grabbed (`zip` limit is 3 px/frame + 10).
