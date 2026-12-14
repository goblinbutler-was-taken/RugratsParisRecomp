"""Paths and the ROM lookup. Nothing here is game data; the ROM itself is never copied."""
from __future__ import annotations

import json
import os
import zlib
from pathlib import Path

PKG = Path(__file__).resolve().parent
LAB = PKG.parent                      # tools/glitchlab
REPO = LAB.parent.parent              # RugratsParisRecomp
CLI = REPO / 'build' / 'RugratsParis_cli.exe'
WORK = REPO / 'work' / 'glitchlab'    # ignored by git (work/), like every state file
RUNS = WORK / 'runs'
LOCAL = WORK / 'local.json'           # remembers the ROM path once found
TMP = Path(os.environ.get('GLITCHLAB_TMP') or (Path(os.environ.get('TEMP', str(WORK))) / 'glitchlab'))

ROM_CRC32 = 0x8B195237                # Rugrats in Paris - The Movie (USA), from recomplauncher.json
ROM_SIZE = 1048576

# Places a ROM has lived before (the old proto-lab used the first one). Checked last.
_KNOWN_ROM_PLACES = [
    r'E:\Google Drive\GAMES\roms\gbc\Rugrats in Paris - The Movie (U) [C][!].gbc',
    r'F:\roms\gbc\Rugrats in Paris - The Movie (U) [C][!].gbc',
]


class RomNotFound(RuntimeError):
    pass


def _rom_ok(p: str | os.PathLike) -> bool:
    try:
        b = Path(p).read_bytes()
    except OSError:
        return False
    return len(b) == ROM_SIZE and zlib.crc32(b) == ROM_CRC32


def _ini_rom() -> str | None:
    ini = REPO / 'build' / 'RugratsParis.ini'
    if ini.exists():
        for line in ini.read_text(errors='replace').splitlines():
            if line.startswith('rom='):
                return line[4:].strip()
    return None


def find_rom() -> Path:
    """GLITCHLAB_ROM, then work/glitchlab/local.json, then build/RugratsParis.ini, then known places.
    Every candidate must match the USA dump's CRC-32."""
    tried = []
    cands = [os.environ.get('GLITCHLAB_ROM')]
    if LOCAL.exists():
        try:
            cands.append(json.loads(LOCAL.read_text()).get('rom'))
        except ValueError:
            pass
    cands.append(_ini_rom())
    cands += _KNOWN_ROM_PLACES
    for c in cands:
        if not c:
            continue
        tried.append(c)
        if _rom_ok(c):
            WORK.mkdir(parents=True, exist_ok=True)
            data = {}
            if LOCAL.exists():
                try:
                    data = json.loads(LOCAL.read_text())
                except ValueError:
                    data = {}
            if data.get('rom') != str(c):
                data['rom'] = str(c)
                LOCAL.write_text(json.dumps(data, indent=1))
            return Path(c)
    raise RomNotFound('Rugrats in Paris (USA, CRC32 8b195237) ROM not found. Set GLITCHLAB_ROM=<path to .gbc> '
                      'or put {"rom": "<path>"} in ' + str(LOCAL) + '. Tried: ' + '; '.join(tried))


def rom_bytes() -> bytes:
    return find_rom().read_bytes()


def resolve(p: str | os.PathLike) -> Path:
    """Campaign paths are relative to the repo root."""
    p = Path(p)
    return p if p.is_absolute() else (REPO / p)


def default_workers() -> int:
    return max(1, (os.cpu_count() or 4) - 2)
