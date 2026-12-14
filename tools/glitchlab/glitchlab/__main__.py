"""python tools\\glitchlab\\lab.py <command> ...   (or: cd tools\\glitchlab && python -m glitchlab ...)

  campaign FILE [--trials N] [--minutes M] [--workers W] [--seed S] [--out DIR]
  review [RUN_DIR]          rebuild a run's index.html (default: newest run) and print its path
  replay CANDIDATE_DIR      re-run a candidate from its own files and check it still flags the same way
  states [GLOB]             which stage/position each savestate holds
  map STATE [--warp C,R] [--rows A-B]   ASCII collision map of a state's level
  dash [--port 8765]        live dashboard on http://127.0.0.1:8765/ (watch, start and stop runs, give verdicts)
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

from . import backend, campaign, config, detectors, ram
from .levelmap import LevelMap


def _newest_run() -> Path:
    runs = sorted((p for p in config.RUNS.glob('*') if p.is_dir()), key=lambda p: p.stat().st_mtime)
    if not runs:
        raise SystemExit('no runs in ' + str(config.RUNS))
    return runs[-1]


def cmd_campaign(a):
    cfg = campaign.load(a.file)
    cfg['_file'] = str(a.file)
    if a.seed is not None:
        cfg['seed'] = a.seed
    s = campaign.run(cfg, workers=a.workers, trials=a.trials, minutes=a.minutes, out=a.out)
    print('review page:', Path(s['outdir']) / 'index.html')


def cmd_review(a):
    from . import review
    print(review.write(Path(a.run) if a.run else _newest_run()))


def cmd_replay(a):
    cdir = Path(a.dir)
    card = json.loads((cdir / 'card.json').read_text())
    inputs = []
    for line in (cdir / 'input.txt').read_text().splitlines():
        f, b = line.split(None, 1)
        inputs.append((int(f), b.strip()))
    spec = backend.TrialSpec(state=str(cdir / 'setup.state'), frames=card['frames'], inputs=inputs,
                             warp=tuple(card['warp']) if card.get('warp') else None, warp_at=card['warp_at'])
    r = backend.run_trial(spec)
    last = r.samples[-1]
    same = [last['x'], last['y']] == card['end']
    cfg = {'state': spec.state, 'frames': spec.frames, 'warp': card.get('warp'), 'warp_at': card['warp_at'],
           'seed': 1, 'dump_every': 2}
    ctx = campaign.Context(dict(campaign.DEFAULTS, **cfg), config.rom_bytes())
    ctx.map = LevelMap(r.last_dump, ctx.rom)
    live = [s for s in r.samples if s['f'] >= ctx.settle] or r.samples
    ctx.start_cell = ((live[0]['x'] + 33) >> 4, (live[0]['y'] + 32) >> 4)
    ctx.act = live[0]['act']
    ctx.mapbank, ctx.mapwidth = live[0]['mapbank'], live[0]['width']
    ctx.counters = campaign._default_counters(ctx.act)
    evs = detectors.run_all(r.samples, ctx, {'inputs': inputs}, r.exit_code)
    print('end (%d,%d) %s the card (%s)' % (last['x'], last['y'], 'matches' if same else 'DIFFERS from', card['end']))
    for e in evs:
        print('  %-18s f%-5d %s' % (e['det'], e['f'], e['info']))
    print('GUI: build\\RugratsParis.exe <rom> --load-state "%s"' % (cdir / 'at_event.state'))
    sys.exit(0 if same and any(e['det'] == card['detector'] for e in evs) else 1)


def cmd_states(a):
    pats = [a.glob] if a.glob else ['work/agents/levels/sel/*.state', 'work/agents/glitch/*.state']
    files = [f for p in pats for f in sorted(glob.glob(str(config.resolve(p))))]
    pool = backend.Pool()
    for f, r in pool.map(lambda f: (f, backend.run_trial(backend.TrialSpec(state=f, frames=2))), files):
        if not r.samples:
            print('%-40s (no samples, exit %d)' % (f, r.exit_code))
            continue
        s = r.samples[-1]
        cx, fy = ram.centre(s)
        print('%-44s act %02X %-14s pos (%5d,%5d) cell (%3d,%3d) %-5s energy %d coll %d/%d'
              % (Path(f).relative_to(config.REPO) if config.REPO in Path(f).parents else f, s['act'],
                 ram.ACTIVITIES.get(s['act'], '?'), s['x'], s['y'], cx >> 4, fy >> 4,
                 ram.STATE_NAMES.get(s['st'], '%04X' % s['st']), s['energy'], s['coll'], s['quota']))
    pool.close()


def cmd_map(a):
    warp = tuple(int(v) for v in a.warp.split(',')) if a.warp else None
    r = backend.run_trial(backend.TrialSpec(state=a.state, frames=60 if warp else 2, warp=warp))
    m = LevelMap(r.last_dump, config.rom_bytes())
    if not m.valid:
        raise SystemExit('no side-scrolling level map in this state')
    s = r.samples[-1]
    c, rr = (s['x'] + 33) >> 4, (s['y'] + 32) >> 4
    rows = range(*[int(v) + i for i, v in enumerate(a.rows.split('-'))]) if a.rows else \
        range(max(0, rr - 12), min(m.rows, rr + 12))
    print('bank %02X, %d x %d cells; player centre cell (%d,%d) marked @' % (m.bank, m.width, m.rows, c, rr))
    print(m.ascii(rows, {(c, rr): '@'}))


def cmd_dash(a):
    from . import dash
    dash.serve(a.port)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='glitchlab', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('campaign')
    p.add_argument('file')
    p.add_argument('--trials', type=int)
    p.add_argument('--minutes', type=float)
    p.add_argument('--workers', type=int)
    p.add_argument('--seed', type=int)
    p.add_argument('--out')
    p.set_defaults(fn=cmd_campaign)
    p = sub.add_parser('review')
    p.add_argument('run', nargs='?')
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser('replay')
    p.add_argument('dir')
    p.set_defaults(fn=cmd_replay)
    p = sub.add_parser('states')
    p.add_argument('glob', nargs='?')
    p.set_defaults(fn=cmd_states)
    p = sub.add_parser('dash')
    p.add_argument('--port', type=int, default=8765)
    p.set_defaults(fn=cmd_dash)
    p = sub.add_parser('map')
    p.add_argument('state')
    p.add_argument('--warp')
    p.add_argument('--rows')
    p.set_defaults(fn=cmd_map)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except config.RomNotFound as e:
        raise SystemExit(str(e))


if __name__ == '__main__':
    main()
