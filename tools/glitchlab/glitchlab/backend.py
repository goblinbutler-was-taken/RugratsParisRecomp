"""Backend for the Rugrats recomp's headless CLI (build/RugratsParis_cli.exe).

Another emulator gets its own module with the same two things: a TrialSpec -> TrialResult `run_trial`
and a `describe(spec)` that prints the replay command. See README.md.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import config, ram

CREATE_NO_WINDOW = 0x08000000
_counter = 0
_lock = threading.Lock()


@dataclass
class TrialSpec:
    state: str                                   # savestate path (repo-relative or absolute)
    frames: int
    inputs: list = field(default_factory=list)   # [(frame, 'LEFT+B' | '-')], each holds until the next
    pokes: list = field(default_factory=list)    # [(frame, 'C780', 'HEXBYTES')]
    warp: tuple | None = None                    # (col, row): setup-only teleport
    warp_at: int = 10
    dump_every: int = 2
    shots_every: int = 0
    shots_prefix: str | None = None
    save_state: str | None = None
    overlay: str | None = None                   # 'collision,sprites' for review screenshots
    extra: dict = field(default_factory=dict)    # extra watched bytes {name: dump offset}
    keep_dumps: bool = False


@dataclass
class TrialResult:
    samples: list
    first_dump: bytes | None
    last_dump: bytes | None
    exit_code: int
    wall_ms: int
    stderr: str = ''


def input_text(inputs) -> str:
    lines = []
    for f, b in sorted(inputs, key=lambda e: e[0]):
        lines.append('%d %s' % (f, b or '-'))
    return '\n'.join(lines) + '\n'


def command(spec: TrialSpec, input_path: str | None, dump_prefix: str | None, rom: str | None = None) -> list:
    rom = rom or str(config.find_rom())
    cmd = [str(config.CLI), rom, '--headless', '--frames', str(spec.frames)]
    if spec.state:
        cmd += ['--load-state', str(config.resolve(spec.state))]
    if spec.warp:
        cmd += ['--warp', '%d,%d' % tuple(spec.warp), '--warp-at', str(spec.warp_at)]
    if input_path:
        cmd += ['--input', input_path]
    for f, a, h in spec.pokes:
        cmd += ['--poke', '%d:%s=%s' % (f, a, h)]
    if dump_prefix:
        cmd += ['--dump-ram', dump_prefix, '--dump-every', str(spec.dump_every)]
    if spec.shots_every and spec.shots_prefix:
        cmd += ['--screenshot', spec.shots_prefix, '--every', str(spec.shots_every)]
    if spec.overlay:
        cmd += ['--overlay', spec.overlay]
    if spec.save_state:
        cmd += ['--save-state', spec.save_state]
    return cmd


def describe(spec: TrialSpec, input_name: str = 'input.txt', state_name: str | None = None) -> str:
    """Human replay line (GUI build: drop --headless/--frames; the GUI takes the same flags)."""
    parts = ['build\\RugratsParis_cli.exe', '<rom>', '--headless', '--frames', str(spec.frames),
             '--load-state', state_name or str(spec.state)]
    if spec.warp:
        parts += ['--warp', '%d,%d' % tuple(spec.warp), '--warp-at', str(spec.warp_at)]
    parts += ['--input', input_name]
    for f, a, h in spec.pokes:
        parts += ['--poke', '%d:%s=%s' % (f, a, h)]
    return ' '.join('"%s"' % p if ' ' in p else p for p in parts)


def run_trial(spec: TrialSpec, workdir: str | None = None, timeout: float = 120) -> TrialResult:
    global _counter
    with _lock:
        _counter += 1
        n = _counter
    own = workdir is None
    wd = Path(workdir) if workdir else (config.TMP / ('t%d_%d' % (os.getpid(), n)))
    wd.mkdir(parents=True, exist_ok=True)
    inp = wd / 'input.txt'
    inp.write_text(input_text(spec.inputs or [(0, '-')]))
    prefix = str(wd / 'd') if spec.dump_every else None
    cmd = command(spec, str(inp), prefix)
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
                           cwd=str(config.REPO))
        code, err = p.returncode, p.stderr.decode('latin-1', 'replace')
    except subprocess.TimeoutExpired:
        code, err = -9, 'timeout'
    ms = int((time.perf_counter() - t0) * 1000)
    samples, first, last = [], None, None
    if prefix:
        files = sorted(wd.glob('d_*.bin'))
        for fp in files:
            d = fp.read_bytes()
            if len(d) < ram.DUMP_SIZE - 1:
                continue
            f = int(fp.stem.rsplit('_', 1)[1])
            samples.append(ram.sample(d, f, spec.extra))
            if first is None:
                first = d
            last = d
        if not spec.keep_dumps:
            for fp in files:
                try:
                    fp.unlink()
                except OSError:
                    pass
    if own:
        shutil.rmtree(wd, ignore_errors=True)
    return TrialResult(samples, first, last, code, ms, err[-2000:])


class Pool:
    """N hidden CLI processes at once (threads only wait on subprocesses and parse small dumps)."""

    def __init__(self, workers: int | None = None):
        self.workers = workers or config.default_workers()
        self.ex = ThreadPoolExecutor(max_workers=self.workers)

    def map(self, fn, items):
        return self.ex.map(fn, items)

    def submit(self, fn, *a):
        return self.ex.submit(fn, *a)

    def close(self):
        self.ex.shutdown(wait=True)
