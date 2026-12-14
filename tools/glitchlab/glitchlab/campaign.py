"""Campaign loop: baseline -> strategy batches -> hidden parallel trials -> detectors -> dedup -> candidates."""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

from . import backend, config, detectors, ram, strategies
from .levelmap import LevelMap

DEFAULTS = {
    'frames': 600,
    'dump_every': 2,
    'warp': None,
    'warp_at': 10,
    'seed': 1,
    'threshold': 20,
    'max_candidates': 25,
    'faithful': None,          # None = derive: a warp or poke makes it setup-only
    'baseline': {'inputs': [[0, '-']]},
    'detectors': {},
    'budget': {'trials': 1000, 'minutes': 60},
}


def load(path) -> dict:
    p = Path(path)
    text = p.read_text(encoding='utf-8-sig')
    if p.suffix in ('.yaml', '.yml'):
        try:
            import yaml  # optional
        except ImportError as e:
            raise SystemExit('YAML campaigns need PyYAML; use the .json form instead') from e
        cfg = yaml.safe_load(text)
    else:
        cfg = json.loads(text)
    cfg.setdefault('name', p.stem)
    return cfg


class Context:
    """What strategies and detectors may read about the campaign."""

    def __init__(self, cfg: dict, rom: bytes):
        self.cfg = cfg
        self.seed = int(cfg['seed'])
        self.frames = int(cfg['frames'])
        self.warp = tuple(cfg['warp']) if cfg.get('warp') else None
        self.warp_at = int(cfg['warp_at'])
        self.settle = int(cfg.get('settle', self.warp_at + 30 if self.warp else 4))
        self.input_start = int(cfg.get('input_start', self.settle))
        det = cfg.get('detectors', {})
        self.params = det.get('params', {})
        self.weights = det.get('weights', {})
        self.enabled = det.get('enabled', list(detectors.DETECTORS))
        self.counters = det.get('counters')
        self.rom = rom
        self.map = None
        self.start_cell = (0, 0)
        self.known_states = {detectors.JUMP_ST, detectors.FALL_ST, detectors.STAND_ST}
        self._regions = {}
        self.baseline = None
        self.act = None

    def region_for(self, d500: bytes):
        r = self._regions.get(d500)
        if r is None and self.map and self.map.valid:
            r = self.map.air_region(self.start_cell, d500)
            if len(self._regions) < 64:
                self._regions[d500] = r
        return r

    @property
    def region(self):
        return self.region_for(self.map.d500) if self.map else set()


def _spec(cfg, plan, ctx, **kw) -> backend.TrialSpec:
    extra = {c['name']: ram.parse_addr(c['addr']) for c in ctx.counters or [] if c.get('addr')}
    return backend.TrialSpec(state=cfg['state'], frames=ctx.frames, inputs=plan['inputs'],
                             pokes=plan.get('pokes') or cfg.get('pokes') or [], warp=plan.get('warp'),
                             warp_at=ctx.warp_at, dump_every=cfg['dump_every'], extra=extra, **kw)


def _default_counters(act):
    if act == 0x0E:   # warehouse: lantern list count, tile-based (D600 type 05 = lantern)
        return [{'name': 'lit', 'types': [5], 'reach': 0}, {'name': 'coll'}]
    return [{'name': 'coll'}]


def _sig(ev, act, flags=()):
    """detector + stage + 16-px cell of the first event + outcome (how it ended)."""
    s = '%s_%02X_c%dr%d' % (ev['det'], act or 0, ev['col'], ev['row'])
    if ev.get('key'):
        s += '_' + ev['key']
    if ev['det'] == 'in_wall' and ev.get('min_y') is not None and (ev['y'] - ev['min_y']) >= 48:
        s += '_deep'
    if 'softlock' in flags and ev['det'] != 'softlock':
        s += '_stuck'
    elif 'left_stage' in flags and ev['det'] != 'left_stage':
        s += '_left'
    return s


def _write_json(path: Path, obj) -> None:
    """Write via a temp file and rename, so a reader never sees half a file."""
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(obj, separators=(',', ':')), encoding='utf-8')
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:      # Windows: the dashboard is reading it this instant
            time.sleep(0.05)


class Live:
    """status.json / heat.json for the dashboard, rewritten every few seconds by a background thread and on exit.
    Only reads what the loop records; it never changes what the campaign does."""

    MAX_POINTS = 400

    def __init__(self, outdir: Path, cfg: dict, budget: dict, every: float = 2.0):
        self.outdir = outdir
        self.stop_file = outdir / 'stop'
        self.lock = threading.Lock()
        self.t_start = time.time()
        self.t0 = None                     # when the trial loop started
        self.every = every
        self.s = {'name': cfg['name'], 'state': 'running', 'phase': 'baseline', 'pid': os.getpid(),
                  'campaign_file': cfg.get('_file'), 'why': cfg.get('why'), 'campaign_state': cfg['state'],
                  'warp': cfg.get('warp'), 'started': self.t_start, 'updated': self.t_start,
                  'trials': 0, 'budget_trials': budget['trials'], 'budget_minutes': budget['minutes'],
                  'elapsed_s': 0, 'trials_per_hour': 0, 'avg_ms': 0, 'workers': None, 'strategy': None,
                  'stage': None, 'flagged': 0, 'detector_hits': {}, 'signatures': [], 'series': [],
                  'recent': [], 'candidates_done': 0, 'candidates_total': 0, 'stopped': None, 'error': None,
                  'baseline_flags': [], 'setup_only': None}
        self.visits: dict = {}             # "c,r" -> trials that passed through the cell
        self.ends: dict = {}               # "c,r" -> trials that ended there
        self.events: dict = {}             # "c,r" -> {det: n} first events of flagged trials
        self.dirty = True
        self._quit = threading.Event()
        self.thread = threading.Thread(target=self._loop, name='glitchlab-status', daemon=True)

    def start(self):
        self.write()
        self.thread.start()

    def stop_requested(self) -> bool:
        return self.stop_file.exists()

    def update(self, **kw):
        with self.lock:
            self.s.update(kw)
            self.dirty = True

    def trial(self, rec: dict, cells, total_ms: int):
        with self.lock:
            s = self.s
            s['trials'] = n = rec['id']
            for d in rec['flags']:
                s['detector_hits'][d] = s['detector_hits'].get(d, 0) + 1
            if rec['flags']:
                s['flagged'] += 1
            s['avg_ms'] = round(total_ms / n)
            for c in cells:
                k = '%d,%d' % c
                self.visits[k] = self.visits.get(k, 0) + 1
            if rec['end']:
                k = '%d,%d' % ((rec['end'][0] + 33) >> 4, (rec['end'][1] + 32) >> 4)
                self.ends[k] = self.ends.get(k, 0) + 1
            for e in rec['events'][:4]:
                k = '%d,%d' % (e['col'], e['row'])
                d = self.events.setdefault(k, {})
                d[e['det']] = d.get(e['det'], 0) + 1
            s['recent'] = (s['recent'] + [{'id': n, 'score': rec['score'], 'flags': rec['flags'], 'end': rec['end'],
                                           'ms': rec['ms'], 'exit': rec['exit'],
                                           't': round(time.time() - self.t_start, 1)}])[-15:]
            self.dirty = True

    def signature(self, sg: str, info: dict, new: bool):
        with self.lock:
            sigs = self.s['signatures']
            row = {'sig': sg, 'score': info['best']['score'], 'hits': info['hits'], 'first_trial': info['first'],
                   'best_trial': info['best']['id'], 'det': info['primary']['det'], 'info': info['primary']['info'],
                   'cell': [info['primary']['col'], info['primary']['row']]}
            if new:
                row['first_t'] = round(time.time() - (self.t0 or self.t_start), 1)
                sigs.append(row)
            else:
                for r in sigs:
                    if r['sig'] == sg:
                        r.update(row)
                        break
            self.dirty = True

    def point(self):
        """One time-series point per batch; halves the resolution when it gets long."""
        with self.lock:
            s = self.s
            el = time.time() - (self.t0 or self.t_start)
            s['series'].append([round(el, 1), s['trials'], s['flagged'], len(s['signatures']),
                                dict(s['detector_hits'])])
            if len(s['series']) > self.MAX_POINTS:
                s['series'] = s['series'][::2] + ([s['series'][-1]] if len(s['series']) % 2 == 0 else [])
            self.dirty = True

    def _snapshot(self):
        with self.lock:
            s = self.s
            now = time.time()
            s['updated'] = now
            if self.t0:
                el = now - self.t0 if s['state'] == 'running' and s['phase'] == 'trials' else s['elapsed_s']
                s['elapsed_s'] = round(el, 1)
                s['trials_per_hour'] = round(s['trials'] / el * 3600) if el > 0 else 0
            s['stop_requested'] = self.stop_requested()
            st = json.loads(json.dumps(s))
            heat = None
            if self.dirty:
                heat = {'visits': dict(self.visits), 'ends': dict(self.ends), 'events': json.loads(json.dumps(self.events)),
                        'trials': s['trials']}
                self.dirty = False
        return st, heat

    def write(self):
        st, heat = self._snapshot()
        try:
            _write_json(self.outdir / 'status.json', st)
            if heat is not None:
                _write_json(self.outdir / 'heat.json', heat)
        except OSError:
            pass

    def _loop(self):
        while not self._quit.wait(self.every):
            self.write()

    def close(self, state: str, **kw):
        self._quit.set()
        if self.thread.is_alive():
            self.thread.join(timeout=5)
        self.update(state=state, phase='done', **kw)
        with self.lock:
            self.dirty = True
        self.write()


def write_map(outdir: Path, ctx) -> None:
    """map.json, once per run: the decoded collision grid in the `map` command's ASCII alphabet."""
    m = ctx.map
    if not (m and m.valid):
        _write_json(outdir / 'map.json', {'valid': False, 'stage': ctx.act})
        return
    rows = [line[4:] for line in m.ascii().splitlines()]
    base = sorted({((s['x'] + 33) >> 4, (s['y'] + 32) >> 4) for s in detectors._live(ctx.baseline, ctx)})
    _write_json(outdir / 'map.json', {
        'valid': True, 'stage': ctx.act, 'stage_name': ram.ACTIVITIES.get(ctx.act, '?'), 'bank': m.bank,
        'width': m.width, 'rows': m.rows, 'grid': rows, 'start_cell': list(ctx.start_cell),
        'warp': list(ctx.warp) if ctx.warp else None, 'baseline_cells': [list(c) for c in base],
        'legend': {'#': 'solid', '=': 'one-way', '/': 'slope', '\\': 'slope', 'L': 'ladder', '*': 'special',
                   '.': 'tile, no collision', ' ': 'empty'}})


def run(cfg_in: dict, workers: int | None = None, trials: int | None = None, minutes: float | None = None,
        out: str | None = None, stop=None, quiet: bool = False, candidates: bool = True) -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    cfg.update(cfg_in)
    budget = dict(DEFAULTS['budget'])
    budget.update(cfg_in.get('budget', {}))
    if trials is not None:
        budget['trials'] = trials
    if minutes is not None:
        budget['minutes'] = minutes
    if not config.resolve(cfg['state']).exists():
        raise SystemExit('state not found: %s' % cfg['state'])
    if stop is None and cfg.get('stop_when'):
        want = cfg['stop_when'].get('det')
        stop = lambda rec, prim: prim['det'] == want   # noqa: E731
    stamp = time.strftime('%Y%m%d-%H%M%S')
    outdir = Path(out) if out else config.RUNS / ('%s-%s' % (cfg['name'], stamp))
    if outdir.exists():
        shutil.rmtree(outdir)
    outdir.mkdir(parents=True)
    live = Live(outdir, cfg, budget)
    live.start()
    try:
        summary = _run(cfg, budget, outdir, live, workers, stop, quiet, candidates)
    except BaseException as e:
        state = 'stopped' if isinstance(e, KeyboardInterrupt) else 'crashed'
        live.close(state, stopped='interrupted' if state == 'stopped' else 'error',
                   error='%s: %s' % (type(e).__name__, e))
        raise
    live.close('stopped' if summary['stopped'] == 'user' else 'finished', stopped=summary['stopped'],
               candidates_done=len(summary['cards']))
    return summary


def _run(cfg, budget, outdir: Path, live: Live, workers, stop, quiet, candidates) -> dict:
    rom = config.rom_bytes()
    ctx = Context(cfg, rom)
    log = (lambda *a: None) if quiet else (lambda *a: print(*a, flush=True))

    # --- baseline ------------------------------------------------------------------------------
    bplan = {'inputs': [tuple(e) for e in cfg['baseline']['inputs']], 'warp': ctx.warp}
    br = backend.run_trial(_spec(cfg, bplan, ctx))
    if not br.samples:
        raise SystemExit('baseline produced no RAM samples (exit %d): %s' % (br.exit_code, br.stderr))
    ctx.baseline = br.samples
    ctx.map = LevelMap(br.last_dump, rom)
    live_s = [s for s in br.samples if s['f'] >= ctx.settle] or br.samples
    s0 = live_s[0]
    ctx.act = s0['act']
    ctx.mapbank, ctx.mapwidth = s0['mapbank'], s0['width']
    ctx.start_cell = ((s0['x'] + 33) >> 4, (s0['y'] + 32) >> 4)
    ctx.known_states |= {s['st'] for s in br.samples}
    ctx.known_states |= {int(x, 16) for x in cfg['detectors'].get('known_states', [])}
    if ctx.counters is None:
        ctx.counters = _default_counters(ctx.act)
    bevents = detectors.run_all(br.samples, ctx, bplan, br.exit_code)
    setup_only = bool(ctx.warp or cfg.get('pokes')) if cfg['faithful'] is None else not cfg['faithful']
    log('[%s] stage %02X (%s), map %s, start cell %s, baseline flags: %s'
        % (cfg['name'], ctx.act, ram.ACTIVITIES.get(ctx.act, '?'),
           '%dx%d' % (ctx.map.width, ctx.map.rows) if ctx.map.valid else 'none', ctx.start_cell,
           ','.join(e['det'] for e in bevents) or 'none'))
    try:
        write_map(outdir, ctx)
    except Exception as e:  # the map is a nicety for the dashboard; never let it stop a campaign
        log('  (map.json not written: %s)' % e)
    # Detectors that already fire on the do-nothing baseline describe the setup, not a glitch.
    base_dets = {e['det'] for e in bevents if e['det'] not in ('softlock',)}

    sname = cfg['strategy']['name'] if isinstance(cfg['strategy'], dict) else cfg['strategy']
    sparams = cfg['strategy'].get('params', {}) if isinstance(cfg['strategy'], dict) else {}
    strat = strategies.STRATEGIES[sname](sparams, ctx)
    if sname == 'wall_probe':
        log('wall_probe: %d sites near %s' % (len(strat.sites), ctx.start_cell))

    # --- trials --------------------------------------------------------------------------------
    pool = backend.Pool(workers or cfg.get('workers') or None)
    tfile = (outdir / 'trials.jsonl').open('w', encoding='utf-8')
    sigs: dict = {}
    det_hits: dict = {}
    n = 0
    t0 = time.time()
    live.t0 = t0
    live.update(phase='trials', workers=pool.workers, strategy=sname,
                stage='%02X %s' % (ctx.act, ram.ACTIVITIES.get(ctx.act, '?')),
                baseline_flags=[e['det'] for e in bevents], setup_only=setup_only)
    live.point()
    stopped = 'budget'
    total_ms = 0

    def job(plan):
        return plan, backend.run_trial(_spec(cfg, plan, ctx))

    try:
        while n < budget['trials']:
            if (time.time() - t0) / 60 > budget['minutes']:
                stopped = 'time'
                break
            if live.stop_requested():
                stopped = 'user'
                break
            k = min(pool.workers * 2, budget['trials'] - n)
            batch = strat.next_batch(k)
            if not batch:
                stopped = 'exhausted'
                break
            hit_stop = False
            for plan, r in pool.map(job, batch):
                n += 1
                total_ms += r.wall_ms
                evs = [e for e in detectors.run_all(r.samples, ctx, plan, r.exit_code) if e['det'] not in base_dets]
                sc = detectors.score(evs)
                strat.observe(plan, r.samples, {'events': evs})
                last = r.samples[-1] if r.samples else None
                lv = detectors._live(r.samples, ctx)
                rec = {'id': n, 'strategy': sname, 'params': plan.get('params'), 'warp': plan.get('warp'),
                       'exit': r.exit_code, 'ms': r.wall_ms, 'score': sc, 'flags': sorted({e['det'] for e in evs}),
                       'events': evs, 'end': [last['x'], last['y']] if last else None,
                       'min_y': min((s['y'] for s in lv), default=None),
                       'inputs': plan['inputs']}
                tfile.write(json.dumps(rec) + '\n')
                live.trial(rec, {((s['x'] + 33) >> 4, (s['y'] + 32) >> 4) for s in lv}, total_ms)
                for d in rec['flags']:
                    det_hits[d] = det_hits.get(d, 0) + 1
                if sc >= cfg['threshold'] and evs:
                    prim = max(evs, key=lambda e: e['w'])
                    sg = _sig(prim, ctx.act, rec['flags'])
                    cur = sigs.get(sg)
                    if cur is None:
                        sigs[sg] = {'best': rec, 'plan': plan, 'hits': 1, 'first': n, 'primary': prim}
                        live.signature(sg, sigs[sg], True)
                        log('  #%d new %s  score %d  %s' % (n, sg, sc, prim['info']))
                    else:
                        cur['hits'] += 1
                        if sc > cur['best']['score']:
                            cur.update(best=rec, plan=plan, primary=prim)
                        live.signature(sg, cur, False)
                    if stop and stop(rec, prim):
                        hit_stop = True
            tfile.flush()
            live.point()
            if n % (pool.workers * 20) < k and not quiet:
                el = time.time() - t0
                log('  %d trials, %.0f/h, %d signatures' % (n, n / el * 3600 if el else 0, len(sigs)))
            if hit_stop:
                stopped = 'stop_when'
                break
    finally:
        tfile.close()
    elapsed = time.time() - t0

    # --- candidates ----------------------------------------------------------------------------
    ranked = sorted(sigs.items(), key=lambda kv: (-kv[1]['best']['score'], -kv[1]['hits']))
    cards = []
    live.update(phase='candidates', stopped=stopped, elapsed_s=round(elapsed, 1),
                trials_per_hour=round(n / elapsed * 3600) if elapsed else 0,
                candidates_total=min(len(ranked), cfg['max_candidates']) if candidates else 0)
    if candidates:
        for sg, info in ranked[:cfg['max_candidates']]:
            cards.append(materialize(cfg, ctx, outdir, sg, info, pool, bevents, setup_only))
            live.update(candidates_done=len(cards))
            log('  candidate %s: replay %s' % (sg, 'identical' if cards[-1]['replay_ok'] else 'DIFFERS'))
    pool.close()

    summary = {'name': cfg['name'], 'state': cfg['state'], 'warp': cfg.get('warp'), 'stage': ctx.act,
               'strategy': sname, 'trials': n, 'elapsed_s': round(elapsed, 1),
               'trials_per_hour': round(n / elapsed * 3600) if elapsed else 0, 'workers': pool.workers,
               'stopped': stopped, 'detector_hits': det_hits, 'signatures': len(sigs),
               'baseline_flags': [e['det'] for e in bevents], 'setup_only': setup_only,
               'top': [{'sig': sg, 'score': i['best']['score'], 'hits': i['hits'], 'trial': i['best']['id'],
                        'info': i['primary']['info']} for sg, i in ranked[:50]]}
    (outdir / 'summary.json').write_text(json.dumps(summary, indent=1))
    from . import review
    review.write(outdir)
    log('[%s] %d trials in %.0f s (%d/h), %d signatures, %d candidates -> %s'
        % (cfg['name'], n, elapsed, summary['trials_per_hour'], len(sigs), len(cards), outdir))
    summary['outdir'] = str(outdir)
    summary['cards'] = cards
    return summary


def materialize(cfg, ctx, outdir: Path, sg: str, info: dict, pool, bevents, setup_only) -> dict:
    """Re-run the best trial of a signature with screenshots and savestates; write card.json."""
    from . import png
    cdir = outdir / 'candidates' / sg
    shots = cdir / 'shots'
    shots.mkdir(parents=True, exist_ok=True)
    plan, rec, prim = info['plan'], info['best'], info['primary']
    src_state = config.resolve(cfg['state'])
    shutil.copyfile(src_state, cdir / 'setup.state')
    (cdir / 'input.txt').write_text(backend.input_text(plan['inputs']))
    ev_f = prim['f']

    raw = cdir / 'raw'
    raw.mkdir(exist_ok=True)
    spec = _spec(cfg, plan, ctx, shots_every=4, shots_prefix=str(raw / 's'), overlay='collision,sprites',
                 save_state=str(cdir / 'end.state'))
    at = _spec(cfg, plan, ctx, save_state=str(cdir / 'at_event.state'))
    at.frames = min(ctx.frames, ev_f + 2)
    at.dump_every = 0
    f1 = pool.submit(backend.run_trial, spec)
    f2 = pool.submit(backend.run_trial, at)
    r = f1.result()
    f2.result()

    orig = [(s['f'], s['x'], s['y'], s['st']) for s in r.samples]
    again = backend.run_trial(_spec(cfg, plan, ctx))
    replay_ok = (bool(orig) and orig == [(s['f'], s['x'], s['y'], s['st']) for s in again.samples]
                 and [orig[-1][1], orig[-1][2]] == rec['end'])
    evs2 = [e for e in detectors.run_all(r.samples, ctx, plan, r.exit_code)]
    still = any(e['det'] == prim['det'] for e in evs2)

    bmps = sorted(raw.glob('s_*.bmp'))
    byf = {int(p.stem.rsplit('_', 1)[1]): p for p in bmps}
    frames = sorted(byf)
    pick = [f for f in frames if ev_f - 24 <= f <= ev_f + 40][::2][:10]
    if not pick and frames:
        pick = frames[-10:]
    for f in pick:
        png.bmp_to_png(byf[f], shots / ('f%06d.png' % f))
    if frames:
        png.bmp_to_png(byf[frames[-1]], shots / ('f%06d.png' % frames[-1]))
        overview = [byf[f] for f in frames[::max(1, len(frames) // 8)]][:8]
        png.strip(overview, cdir / 'overview.png')
    if pick:
        png.strip([byf[f] for f in pick], cdir / 'strip.png')
    shutil.rmtree(raw, ignore_errors=True)

    with (cdir / 'ram.csv').open('w', encoding='utf-8') as fh:
        cols = ['f', 'x', 'y', 'vy', 'st', 'energy', 'inv', 'coll', 'quota', 'lit', 'probe', 'game', 'act', 'result']
        fh.write(','.join(cols + ['centre_col', 'feet_row', 'in_wall']) + '\n')
        for s in r.samples:
            cx, fy = ram.centre(s)
            iw = ctx.map.body_in_wall(s['x'], s['y'], s['d500']) if ctx.map and ctx.map.valid else ''
            fh.write(','.join(str(s[c]) if c != 'st' else '%04X' % s[c] for c in cols)
                     + ',%d,%d,%s\n' % (cx >> 4, fy >> 4, iw))

    base_last = ctx.baseline[-1]
    rom_hint = '<rom>'
    card = {
        'sig': sg, 'detector': prim['det'], 'info': prim['info'], 'score': rec['score'], 'hits': info['hits'],
        'first_trial': info['first'], 'best_trial': rec['id'], 'flags': rec['flags'], 'events': rec['events'],
        'event_frame': ev_f, 'event_cell': [prim['col'], prim['row']],
        'stage': '%02X %s' % (ctx.act, ram.ACTIVITIES.get(ctx.act, '?')),
        'campaign': cfg['name'], 'state': str(cfg['state']), 'warp': plan.get('warp'), 'warp_at': ctx.warp_at,
        'frames': ctx.frames, 'setup_only': setup_only, 'params': rec.get('params'),
        'replay_ok': replay_ok, 'redetected': still,
        'end': rec['end'], 'min_y': rec['min_y'],
        'baseline': {'end': [base_last['x'], base_last['y']],
                     'min_y': min((s['y'] for s in detectors._live(ctx.baseline, ctx)), default=None),
                     'flags': [e['det'] for e in bevents]},
        'files': {'setup_state': 'setup.state', 'at_event_state': 'at_event.state', 'end_state': 'end.state',
                  'input': 'input.txt', 'ram': 'ram.csv', 'strip': 'strip.png', 'overview': 'overview.png',
                  'shots': sorted(p.name for p in shots.glob('*.png'))},
        'replay_cmd': backend.describe(_spec(cfg, plan, ctx), 'input.txt', 'setup.state').replace('<rom>', rom_hint),
        'load_cmd': 'build\\RugratsParis.exe %s --load-state "%s"' % (rom_hint, cdir / 'at_event.state'),
        'lab_replay': 'python tools\\glitchlab\\lab.py replay "%s"' % cdir,
    }
    (cdir / 'card.json').write_text(json.dumps(card, indent=1))
    return card
