"""Acceptance test: the lab must rediscover the known glitches on its own (docs/glitches.md,
docs/speedrun-tricks.md). Each campaign is plain macro fuzzing with no knowledge of the answer; a test stops at
the first trial that shows the glitch, then checks the saved candidate replays from its own files.

    python -m unittest discover -s tools\\glitchlab\\tests -v        (from the repo root; ~2-6 minutes)

Needs the ROM (see README) and the ignored work/ savestates. Missing states skip the test.
If a test fails, fix the detector or strategy, not the test.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from glitchlab import backend, campaign, config  # noqa: E402

CAMPAIGNS = config.LAB / 'campaigns'
OUT = config.WORK / 'tests'


def _run(name, stop, budget=2000):
    cfg = campaign.load(CAMPAIGNS / name)
    if not config.resolve(cfg['state']).exists():
        raise unittest.SkipTest('state missing: ' + cfg['state'])
    try:
        config.find_rom()
    except config.RomNotFound as e:
        raise unittest.SkipTest(str(e))
    return campaign.run(cfg, trials=budget, out=str(OUT / cfg['name']), stop=stop, quiet=True)


def _card(summary, pred):
    for c in summary['cards']:
        if pred(c):
            return c
    return None


class KnownAnswers(unittest.TestCase):
    def check_candidate(self, summary, pred):
        card = _card(summary, pred)
        self.assertIsNotNone(card, 'no candidate card matched; top: %s' % json.dumps(summary['top'][:5]))
        cdir = Path(summary['outdir']) / 'candidates' / card['sig']
        for f in ('setup.state', 'at_event.state', 'end.state', 'input.txt', 'ram.csv', 'strip.png'):
            self.assertTrue((cdir / f).exists(), f)
        self.assertTrue(card['replay_ok'], 'candidate does not replay identically')
        self.assertTrue(card['redetected'], 'replay no longer trips the detector')
        print('\n  %s: %d trials, %s (%s) -> %s' % (summary['name'], summary['trials'], card['sig'], card['info'],
                                                   cdir), flush=True)

    def test_wall_climb_into_the_void(self):
        """Factory, row-17 ledge (--warp 12,16): jumping into the stepped outer wall climbs inside it to y~0."""
        def deep(rec, prim):
            return prim['det'] == 'in_wall' and rec['min_y'] is not None and rec['min_y'] <= 16
        s = _run('known_wallclimb_fuzz.json', deep)
        self.assertEqual(s['stopped'], 'stop_when', 'no trial climbed to the top within budget')
        self.check_candidate(s, lambda c: c['detector'] == 'in_wall' and c['min_y'] is not None and c['min_y'] <= 16)

    def test_lift_clip_through(self):
        """Factory lift beam over the machine block (--warp 23,32): riding down sinks through rows 33-38 to 41."""
        def clip(rec, prim):
            return (prim['det'] == 'in_wall' and 33 <= prim['row'] <= 39 and rec['end']
                    and (rec['end'][1] + 48) >> 4 >= 41)
        s = _run('known_lift_fuzz.json', clip)
        self.assertEqual(s['stopped'], 'stop_when')
        self.check_candidate(s, lambda c: c['detector'] == 'in_wall' and 33 <= c['event_cell'][1] <= 39
                             and (c['end'][1] + 48) >> 4 >= 41)

    def test_lantern_dupe_at_F(self):
        """Warehouse, F tray with lanterns A,B,C,E lit: a jump from under F that lands in another cell counts again."""
        def dupe(rec, prim):
            return prim['det'] == 'counter_anomaly' and prim['info'].startswith('lit')
        s = _run('known_lantern_fuzz.json', dupe)
        self.assertEqual(s['stopped'], 'stop_when')
        self.check_candidate(s, lambda c: c['detector'] == 'counter_anomaly' and c['info'].startswith('lit'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
