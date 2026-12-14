"""Entry point: python tools\\glitchlab\\lab.py <command> ... (see glitchlab/__main__.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from glitchlab.__main__ import main  # noqa: E402

if __name__ == '__main__':
    main()
