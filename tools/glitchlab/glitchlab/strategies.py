"""Search strategies. Each one hands out trial plans in batches and may learn from the results.

A plan is a dict: {'inputs': [(frame, buttons)], 'warp': (col,row)|None, 'pokes': [...], 'params': {...}}.
To add a strategy: subclass Strategy, implement next_batch (and observe if it learns), register it in STRATEGIES.
"""
from __future__ import annotations

import itertools
import random

from . import ram

JUMP = 'B'


def _join(*parts) -> str:
    bs = [p for p in parts if p and p != '-']
    return '+'.join(bs) if bs else '-'


class Strategy:
    name = 'base'

    def __init__(self, params: dict, ctx):
        self.p = params
        self.ctx = ctx            # campaign context: .frames, .start, .warp, .rng, .map, .baseline, .region

    def next_batch(self, k: int) -> list[dict]:
        raise NotImplementedError

    def observe(self, plan: dict, samples: list, features: dict) -> None:
        pass


# ---------------------------------------------------------------------------------------------------
# Macro fuzzing
# ---------------------------------------------------------------------------------------------------
MACROS = {
    # name: (weight, generator(rng) -> [(duration, buttons)])
    'walk':      (16, lambda r, d: [(r.randint(4, 60), d)]),
    'jump_dir':  (16, lambda r, d: [(r.randint(1, 30), _join(d, JUMP)), (r.randint(0, 40), d)]),
    'jump_up':   (12, lambda r, d: [(r.randint(1, 30), JUMP), (r.randint(0, 40), r.choice(['-', d]))]),
    'jump_rev':  (6,  lambda r, d: [(r.randint(1, 30), _join(d, JUMP)),
                                    (r.randint(1, 30), 'LEFT' if d == 'RIGHT' else 'RIGHT')]),
    'tap':       (8,  lambda r, d: [(r.randint(1, 3), d), (r.randint(1, 12), '-')]),
    'neutral':   (8,  lambda r, d: [(r.randint(1, 30), '-')]),
    'down':      (6,  lambda r, d: [(r.randint(10, 90), r.choice(['DOWN', 'DOWN', _join('DOWN', d)]))]),
    'up':        (4,  lambda r, d: [(r.randint(10, 60), r.choice(['UP', _join('UP', d)]))]),
    'action':    (4,  lambda r, d: [(r.randint(1, 6), r.choice(['A', _join('A', d)])), (r.randint(1, 10), '-')]),
    'mash_jump': (6,  lambda r, d: [seg for _ in range(r.randint(3, 8))
                                    for seg in ((r.randint(2, 8), _join(d if r.random() < .6 else '', JUMP)),
                                                (r.randint(2, 10), d if r.random() < .5 else '-'))]),
    'hit_wait':  (3,  lambda r, d: [(r.randint(30, 120), _join(d if r.random() < .3 else '', JUMP))]),
}


def macro_inputs(rng: random.Random, start: int, end: int, weights: dict | None = None,
                 prefix: list | None = None) -> tuple[list, list]:
    """Random macro sequence from `start` to `end`. Returns (inputs, macro names)."""
    names = list(MACROS)
    w = [(weights or {}).get(n, MACROS[n][0]) for n in names]
    inputs = list(prefix or [(0, '-')])
    f = start
    used = []
    while f < end:
        n = rng.choices(names, w)[0]
        d = rng.choice(['LEFT', 'RIGHT'])
        for dur, b in MACROS[n][1](rng, d):
            if dur <= 0:
                continue
            inputs.append((f, b))
            f += dur
            if f >= end:
                break
        used.append(n)
    inputs.append((min(f, end), '-'))
    return _compact(inputs), used


def _compact(inputs: list) -> list:
    out = []
    for f, b in sorted(inputs, key=lambda e: e[0]):
        if out and out[-1][0] == f:
            out[-1] = (f, b)
        elif out and out[-1][1] == b:
            continue
        else:
            out.append((f, b))
    return out


class FuzzMacros(Strategy):
    """Weighted macros (hold, jump with B held 1-30 f, taps, mashing, hit waits), seeded.
    Novelty search: a share of trials extend an earlier trial that reached a never-seen cell."""
    name = 'fuzz_macros'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self.start = params.get('start', ctx.input_start)
        self.weights = params.get('weights')
        self.novelty = params.get('novelty', 0.5)
        self.visited: set = set()
        self.archive: list = []      # (plan inputs, frame of first new cell)
        self.n = 0

    def next_batch(self, k):
        out = []
        for _ in range(k):
            self.n += 1
            r = random.Random((self.ctx.seed << 20) ^ self.n)
            if self.archive and r.random() < self.novelty:
                parent, fnew = r.choice(self.archive[-200:])
                cut = min(self.ctx.frames - 30, fnew + r.randint(0, 60))
                prefix = [e for e in parent if e[0] < cut]
                inputs, used = macro_inputs(r, max(cut, self.start), self.ctx.frames, self.weights, prefix)
                params = {'seed': self.n, 'mode': 'extend', 'cut': cut, 'macros': used}
            else:
                inputs, used = macro_inputs(r, self.start, self.ctx.frames, self.weights)
                params = {'seed': self.n, 'mode': 'fresh', 'macros': used}
            out.append({'inputs': inputs, 'warp': self.ctx.warp, 'params': params})
        return out

    def observe(self, plan, samples, features):
        fnew = None
        for s in samples:
            cx, fy = ram.centre(s)
            c = (cx >> 4, fy >> 4)
            if c not in self.visited:
                self.visited.add(c)
                if fnew is None and s['f'] > self.start:
                    fnew = s['f']
        if fnew is not None and len(self.visited) > 1:
            self.archive.append((plan['inputs'], fnew))


# ---------------------------------------------------------------------------------------------------
# Frame-window sweep
# ---------------------------------------------------------------------------------------------------
class WindowSweep(Strategy):
    """Sweep the press frame and/or hold length of events of a given input.
    params: base = [[frame, buttons], ...];
            sweeps = [{"event": i, "shift": [lo, hi]}, {"event": i, "hold": [lo, hi]}]
    'shift' moves event i (and everything after it); 'hold' sets the gap between event i and i+1."""
    name = 'window_sweep'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self.base = [tuple(e) for e in params['base']]
        axes = []
        for s in params['sweeps']:
            key = 'shift' if 'shift' in s else 'hold'
            lo, hi = s[key]
            axes.append([(s['event'], key, v) for v in range(lo, hi + 1, s.get('step', 1))])
        self.it = itertools.product(*axes)

    def next_batch(self, k):
        out = []
        for combo in itertools.islice(self.it, k):
            ev = [list(e) for e in self.base]
            for i, key, v in combo:
                if key == 'shift':
                    for e in ev[i:]:
                        e[0] += v
                else:
                    if i + 1 < len(ev):
                        delta = ev[i][0] + v - ev[i + 1][0]
                        for e in ev[i + 1:]:
                            e[0] += delta
            inputs = _compact([(max(0, f), b) for f, b in ev])
            out.append({'inputs': inputs, 'warp': self.ctx.warp,
                        'params': {'sweep': [[i, key, v] for i, key, v in combo]}})
        return out


# ---------------------------------------------------------------------------------------------------
# Wall / edge probing
# ---------------------------------------------------------------------------------------------------
class WallProbe(Strategy):
    """For every standable cell near a wall or an overhang (within `radius` cells of the start), warp there
    (setup-only) and try approaches: walk in, jump in with B held h, straight-up jumps under an overhang,
    repeated jumps, jump-and-reverse, release on contact."""
    name = 'wall_probe'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self.radius = params.get('radius', 12)
        self.per_site = params.get('per_site', 24)
        m, region = ctx.map, ctx.region
        c0, r0 = ctx.start_cell
        sites = []
        for (c, r) in m.standable(region):
            if abs(c - c0) > self.radius or abs(r - r0) > self.radius:
                continue
            sides = []
            for d, dc in (('LEFT', -1), ('RIGHT', 1)):
                for k in (1, 2):
                    if m.is_solid(c + dc * k, r) or m.is_solid(c + dc * k, r - 1):
                        sides.append(d)
                        break
            over = any(m.is_solid(c + dc, r - k) for k in (1, 2, 3) for dc in (-1, 0, 1))
            if sides or over:
                sites.append((c, r, sides or ['LEFT', 'RIGHT'], over))
        self.sites = sites
        self.plans = self._plans()

    def _plans(self):
        start = self.ctx.input_start
        n = 0
        for c, r, sides, over in self.sites:
            warp = (c + 2, r)    # the warp puts his centre about 1.5-2 cells left of the column given
            for i in range(self.per_site):
                n += 1
                rr = random.Random((self.ctx.seed << 20) ^ (n * 7919))
                d = rr.choice(sides)
                rev = 'LEFT' if d == 'RIGHT' else 'RIGHT'
                kind = rr.choice(['walk_jump', 'up_repeat', 'jump_in', 'jump_rev', 'walk_release',
                                  'climb_repeat'] if over else ['walk_jump', 'jump_in', 'jump_rev', 'walk_release'])
                f = start
                ev = [(0, '-')]
                w = rr.randint(0, 40)
                if kind == 'walk_jump':
                    ev += [(f, d), (f + w, _join(d, JUMP)), (f + w + rr.randint(1, 30), d)]
                elif kind == 'jump_in':
                    ev += [(f, _join(d, JUMP)), (f + rr.randint(1, 30), d if rr.random() < .7 else '-')]
                elif kind == 'jump_rev':
                    h = rr.randint(4, 30)
                    ev += [(f, _join(d, JUMP)), (f + h, rev), (f + h + rr.randint(2, 20), '-')]
                elif kind == 'walk_release':
                    ev += [(f, d), (f + w + rr.randint(1, 30), '-'), (f + w + 40, _join(d, JUMP)),
                           (f + w + 40 + rr.randint(1, 30), '-')]
                else:   # straight-up or climbing jumps, repeated: solids are not checked from below
                    t = f
                    if kind == 'climb_repeat':
                        ev.append((t, _join(d, JUMP)))
                        t += rr.randint(10, 40)
                        ev.append((t, '-'))
                        t += rr.randint(10, 40)
                    while t < self.ctx.frames - 20:
                        ev.append((t, _join(d if rr.random() < .3 else '', JUMP)))
                        t += rr.randint(20, 45)
                        ev.append((t, '-'))
                        t += rr.randint(15, 40)
                yield {'inputs': _compact(ev), 'warp': warp,
                       'params': {'site': [c, r], 'kind': kind, 'dir': d}}

    def next_batch(self, k):
        return list(itertools.islice(self.plans, k))


class Script(Strategy):
    """Run exactly the given inputs (one trial, or one per entry of `inputs_list`). Handy for baselines/tests."""
    name = 'script'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        lst = params.get('inputs_list') or [params['inputs']]
        self.plans = iter([{'inputs': _compact([tuple(e) for e in inp]), 'warp': self.ctx.warp,
                            'params': {'script': i}} for i, inp in enumerate(lst)])

    def next_batch(self, k):
        return list(itertools.islice(self.plans, k))


STRATEGIES = {c.name: c for c in (FuzzMacros, WindowSweep, WallProbe, Script)}
