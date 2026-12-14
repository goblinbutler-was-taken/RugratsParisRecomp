"""Live dashboard: python tools\\glitchlab\\lab.py dash [--port 8765]

A stdlib http.server on 127.0.0.1 only. It reads the run folders under work\\glitchlab\\runs (status.json,
heat.json, map.json, summary.json, trials.jsonl, candidates\\*\\card.json), serves their files read-only, saves
verdicts to <run>\\queue.jsonl, and starts (hidden) or stops campaigns. The page lives in dash_page.html.
"""
from __future__ import annotations

import ctypes
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import config

CREATE_NO_WINDOW = 0x08000000
PAGE = Path(__file__).with_name('dash_page.html')
CAMPAIGNS = config.LAB / 'campaigns'
LOGS = config.WORK / 'logs'
STALE_S = 30                       # a "running" status this old, from a dead process, is reported as crashed
VERDICTS = ('real', 'needs-work', 'junk', '')
RUN_NAME = re.compile(r'^[A-Za-z0-9_.\-]+$')

_children: dict = {}               # run name -> Popen started by this server
_lock = threading.Lock()


# --- helpers -------------------------------------------------------------------------------------
def _read_json(p: Path, default=None):
    for _ in range(3):
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return default
        except (ValueError, PermissionError, OSError):
            time.sleep(0.05)       # caught mid-replace; try again
    return default


def _pid_alive(pid) -> bool:
    if not pid:
        return False
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    # os.kill(pid, 0) would terminate the process on Windows; ask the kernel instead.
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, int(pid))         # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        return bool(ok) and code.value == 259             # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def runs_root() -> Path:
    return config.RUNS.resolve()


def run_dir(name: str) -> Path | None:
    if not name or not RUN_NAME.match(name):
        return None
    d = (config.RUNS / name).resolve()
    if d.parent != runs_root() or not d.is_dir():
        return None
    return d


def _count_lines(p: Path) -> int:
    try:
        with p.open('rb') as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def _log_path(name: str) -> Path:
    return LOGS / (name + '.log')


def status(d: Path) -> dict:
    """status.json if the campaign wrote one, otherwise rebuilt from summary.json / trials.jsonl (older runs)."""
    name = d.name
    st = _read_json(d / 'status.json')
    if st is None:
        summ = _read_json(d / 'summary.json')
        if summ:
            st = {'name': summ.get('name', name), 'state': 'finished', 'phase': 'done', 'legacy': True,
                  'trials': summ.get('trials', 0), 'budget_trials': summ.get('trials', 0),
                  'elapsed_s': summ.get('elapsed_s', 0), 'budget_minutes': None,
                  'trials_per_hour': summ.get('trials_per_hour', 0), 'workers': summ.get('workers'),
                  'stopped': summ.get('stopped'), 'detector_hits': summ.get('detector_hits', {}),
                  'strategy': summ.get('strategy'), 'campaign_state': summ.get('state'), 'warp': summ.get('warp'),
                  'stage': '%02X' % summ['stage'] if isinstance(summ.get('stage'), int) else summ.get('stage'),
                  'setup_only': summ.get('setup_only'), 'baseline_flags': summ.get('baseline_flags', []),
                  'signatures': [{'sig': t['sig'], 'score': t['score'], 'hits': t['hits'], 'best_trial': t['trial'],
                                  'info': t['info'], 'det': t['sig'].split('_')[0]} for t in summ.get('top', [])],
                  'series': [], 'recent': []}
        else:
            n = _count_lines(d / 'trials.jsonl')
            st = {'name': name, 'state': 'incomplete', 'phase': '?', 'legacy': True, 'trials': n,
                  'budget_trials': None, 'detector_hits': {}, 'signatures': [], 'series': [], 'recent': []}
        try:
            st['started'] = st['updated'] = d.stat().st_mtime
        except OSError:
            pass
    st['run'] = name
    proc = _children.get(name)
    if st.get('state') == 'running':
        alive = _pid_alive(st.get('pid')) if st.get('pid') else (proc is not None and proc.poll() is None)
        if not alive and time.time() - st.get('updated', 0) > 5:
            st['state'] = 'crashed'
            st['error'] = st.get('error') or 'the campaign process is gone (killed or crashed) without a final status'
        elif time.time() - st.get('updated', 0) > STALE_S:
            st['stale'] = True
    if proc is not None and proc.poll() not in (None, 0) and st.get('state') in ('running', 'incomplete', 'starting'):
        st['state'] = 'crashed'
        st['error'] = st.get('error') or 'campaign process exited with code %s (see the launch log)' % proc.poll()
    st['has_log'] = _log_path(name).exists()
    st['has_map'] = (d / 'map.json').exists()
    return st


def list_runs() -> list:
    out = []
    root = config.RUNS
    names = set()
    if root.exists():
        for d in root.iterdir():
            if d.is_dir() and RUN_NAME.match(d.name):
                names.add(d.name)
    # a launched campaign whose folder does not exist yet (still loading the ROM)
    with _lock:
        pending = {k: p for k, p in _children.items() if k not in names}
    for name in sorted(names):
        s = status(root / name)
        out.append({k: s.get(k) for k in ('run', 'name', 'state', 'phase', 'trials', 'budget_trials', 'started',
                                          'updated', 'stale', 'stopped', 'stop_requested', 'legacy')}
                   | {'signatures': len(s.get('signatures') or []),
                      'candidates': len(list((root / name).glob('candidates/*/card.json')))})
    for name, p in pending.items():
        code = p.poll()
        out.append({'run': name, 'name': name, 'state': 'starting' if code is None else 'crashed',
                    'phase': 'launch', 'trials': 0, 'signatures': 0, 'candidates': 0,
                    'started': getattr(p, 'started', time.time()), 'updated': time.time(), 'pending': True})
    out.sort(key=lambda r: (r['state'] not in ('running', 'starting'), -(r.get('started') or 0)))
    return out


def verdicts(d: Path) -> dict:
    out = {}
    q = d / 'queue.jsonl'
    if q.exists():
        for line in q.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                v = json.loads(line)
            except ValueError:
                continue
            if v.get('sig'):
                out[v['sig']] = v           # last line per signature wins
    return out


def cards(d: Path) -> list:
    out = []
    for cj in sorted(d.glob('candidates/*/card.json')):
        c = _read_json(cj)
        if c:
            out.append(c)
    out.sort(key=lambda c: (-c.get('score', 0), -c.get('hits', 0)))
    return out


def heat(d: Path) -> dict:
    h = _read_json(d / 'heat.json')
    if h is not None:
        return h
    # older runs: end cells and first-event cells from trials.jsonl (no per-sample path)
    ends, events, n = {}, {}, 0
    tf = d / 'trials.jsonl'
    if tf.exists():
        with tf.open(encoding='utf-8', errors='replace') as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                n += 1
                if rec.get('end'):
                    k = '%d,%d' % ((rec['end'][0] + 33) >> 4, (rec['end'][1] + 32) >> 4)
                    ends[k] = ends.get(k, 0) + 1
                for e in (rec.get('events') or [])[:4]:
                    k = '%d,%d' % (e['col'], e['row'])
                    dd = events.setdefault(k, {})
                    dd[e['det']] = dd.get(e['det'], 0) + 1
    return {'visits': {}, 'ends': ends, 'events': events, 'trials': n, 'legacy': True}


def tail(p: Path, n_bytes: int = 6000) -> str:
    try:
        with p.open('rb') as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - n_bytes))
            return fh.read().decode('utf-8', 'replace')
    except OSError:
        return ''


def campaigns() -> list:
    out = []
    for p in sorted(CAMPAIGNS.glob('*.json')):
        c = _read_json(p, {}) or {}
        b = c.get('budget', {})
        out.append({'file': p.name, 'name': c.get('name', p.stem), 'why': c.get('why', ''),
                    'state': c.get('state'), 'trials': b.get('trials'), 'minutes': b.get('minutes'),
                    'strategy': (c.get('strategy') or {}).get('name') if isinstance(c.get('strategy'), dict)
                    else c.get('strategy')})
    return out


def start_campaign(body: dict) -> dict:
    files = {c['file'] for c in campaigns()}
    fname = body.get('file')
    if fname not in files:
        raise ValueError('unknown campaign file')
    cfg = _read_json(CAMPAIGNS / fname, {}) or {}
    name = cfg.get('name', Path(fname).stem)
    if not RUN_NAME.match(name):
        raise ValueError('campaign name has characters a folder cannot use')
    run = '%s-%s' % (name, time.strftime('%Y%m%d-%H%M%S'))
    out = config.RUNS / run
    if out.exists() or run in _children:
        raise ValueError('a run named %s already exists; wait a second' % run)
    args = [sys.executable, str(config.LAB / 'lab.py'), 'campaign', str(Path('tools') / 'glitchlab' / 'campaigns' / fname),
            '--out', str(out)]
    for key, typ in (('trials', int), ('minutes', float), ('workers', int), ('seed', int)):
        v = body.get(key)
        if v not in (None, ''):
            v = typ(v)
            if v <= 0 and key != 'seed':
                raise ValueError('%s must be positive' % key)
            args += ['--' + key, str(v)]
    LOGS.mkdir(parents=True, exist_ok=True)
    log = _log_path(run).open('wb')
    env = dict(os.environ, PYTHONUNBUFFERED='1')
    p = subprocess.Popen(args, cwd=str(config.REPO), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=CREATE_NO_WINDOW, env=env)
    log.close()
    p.started = time.time()
    with _lock:
        _children[run] = p
    return {'run': run, 'pid': p.pid, 'cmd': ' '.join(args[1:])}


def stop_run(name: str) -> dict:
    d = run_dir(name)
    if d is None:
        raise ValueError('no such run')
    (d / 'stop').write_text('requested from the dashboard at %s\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
    return {'run': name, 'stop': True}


def save_verdict(body: dict) -> dict:
    d = run_dir(body.get('run', ''))
    if d is None:
        raise ValueError('no such run')
    sig = str(body.get('sig', ''))
    if not sig or not (d / 'candidates' / sig / 'card.json').exists():
        raise ValueError('no such candidate')
    v = body.get('verdict', '')
    if v not in VERDICTS:
        raise ValueError('verdict must be one of real, needs-work, junk')
    card = _read_json(d / 'candidates' / sig / 'card.json', {}) or {}
    prev = verdicts(d).get(sig, {})
    rec = {'sig': sig, 'campaign': card.get('campaign'), 'detector': card.get('detector'),
           'verdict': v if 'verdict' in body else prev.get('verdict', ''),
           'note': str(body['note'])[:2000] if 'note' in body else prev.get('note', ''),
           't': time.strftime('%Y-%m-%dT%H:%M:%S')}
    with _lock, (d / 'queue.jsonl').open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(rec) + '\n')
    return rec


# --- HTTP ----------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = 'GlitchLabDash/1'

    def log_message(self, fmt, *args):     # quiet; errors still go through log_error
        pass

    def _host_ok(self) -> bool:
        """Only answer requests addressed to this machine (stops DNS-rebinding pages from reading the API)."""
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0].strip('[]').lower()
        return host in ('127.0.0.1', 'localhost', '::1')

    def _send(self, code, body: bytes, ctype: str, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode('utf-8'), 'application/json; charset=utf-8')

    def _err(self, code, msg):
        self._json({'error': msg}, code)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            return self._err(403, 'bad host')
        path = unquote(urlsplit(self.path).path)
        try:
            if path in ('/', '/index.html'):
                return self._send(200, PAGE.read_bytes(), 'text/html; charset=utf-8')
            if path == '/api/runs':
                return self._json({'runs': list_runs(), 'now': time.time()})
            if path == '/api/campaigns':
                return self._json({'campaigns': campaigns()})
            m = re.match(r'^/api/run/([^/]+)(/map|/heat|/log)?$', path)
            if m:
                name = m.group(1)
                d = run_dir(name)
                what = m.group(2)
                if d is None:
                    if what == '/log' and name in _children:
                        return self._json({'log': tail(_log_path(name))})
                    if name in _children:
                        return self._json({'status': {'run': name, 'name': name, 'state': 'starting',
                                                      'phase': 'launch', 'trials': 0, 'signatures': [],
                                                      'series': [], 'recent': [], 'detector_hits': {},
                                                      'has_log': True}, 'cards': [], 'verdicts': {}})
                    return self._err(404, 'no such run')
                if what == '/map':
                    return self._json(_read_json(d / 'map.json', {'valid': False, 'missing': True}))
                if what == '/heat':
                    return self._json(heat(d))
                if what == '/log':
                    return self._json({'log': tail(_log_path(name))})
                return self._json({'status': status(d), 'cards': cards(d), 'verdicts': verdicts(d),
                                   'now': time.time()})
            if path.startswith('/files/'):
                return self._file(path[len('/files/'):])
            return self._err(404, 'not found')
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _file(self, rel: str):
        root = runs_root()
        try:
            p = (root / rel).resolve()
        except (OSError, ValueError):
            return self._err(400, 'bad path')
        if root not in p.parents or not p.is_file():
            return self._err(404, 'not found')
        ctype = mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
        if p.suffix in ('.jsonl', '.csv', '.txt', '.log'):
            ctype = 'text/plain; charset=utf-8'
        elif p.suffix == '.html':
            ctype = 'text/plain; charset=utf-8'     # never run a run folder's page under this origin
        extra = {}
        if p.suffix == '.state':
            extra['Content-Disposition'] = 'attachment; filename="%s"' % p.name
        try:
            data = p.read_bytes()
        except OSError:
            return self._err(404, 'unreadable')
        self._send(200, data, ctype, extra)

    def do_POST(self):
        if not self._host_ok():
            return self._err(403, 'bad host')
        origin = self.headers.get('Origin')
        if origin and urlsplit(origin).hostname not in ('127.0.0.1', 'localhost', '::1'):
            return self._err(403, 'cross-origin request refused')
        if not (self.headers.get('Content-Type') or '').startswith('application/json'):
            return self._err(415, 'send application/json')
        try:
            n = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(min(n, 65536)) or b'{}')
            if not isinstance(body, dict):
                raise ValueError('expected an object')
        except ValueError as e:
            return self._err(400, 'bad json: %s' % e)
        path = urlsplit(self.path).path
        try:
            if path == '/api/start':
                return self._json(start_campaign(body))
            if path == '/api/stop':
                return self._json(stop_run(str(body.get('run', ''))))
            if path == '/api/verdict':
                return self._json(save_verdict(body))
        except (ValueError, TypeError) as e:
            return self._err(400, str(e))
        except OSError as e:
            return self._err(500, str(e))
        return self._err(404, 'not found')


def serve(port: int = 8765, host: str = '127.0.0.1'):
    if host not in ('127.0.0.1', 'localhost', '::1'):
        raise SystemExit('the dashboard only listens on this machine (127.0.0.1)')
    config.RUNS.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    print('Glitch Lab dashboard: http://127.0.0.1:%d/   (Ctrl+C to stop; runs in %s)' % (port, config.RUNS),
          flush=True)
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
