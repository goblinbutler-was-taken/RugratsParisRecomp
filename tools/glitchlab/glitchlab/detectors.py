"""Anomaly detectors. Each is a small function over one trial's RAM samples:

    detector(samples, ctx, plan) -> list of events {'det', 'f', 'x', 'y', 'col', 'row', 'w', 'info'}

`ctx` (see campaign.Context) carries the level map, the settle frame (ignore the warp's own movement), the
baseline, the counters to watch and the air region around the start. Weights: skip-type > clip > oddity.
To add a detector: write the function, add it to DETECTORS with a default weight.
"""
from __future__ import annotations

from . import ram

JUMP_ST, FALL_ST, STAND_ST = 0x25B0, 0x2732, 0x215E

WEIGHTS = {
    'exit_without_quota': 90,
    'counter_anomaly': 70,
    'oob': 60,
    'in_wall': 50,
    'unreachable_cell': 45,
    'crash': 40,
    'zip': 30,
    'height_gain': 25,
    'softlock': 15,
    'odd_state': 8,
    'novel_state': 4,
    'left_stage': 6,
}


def _ev(det, s, ctx, info, w=None):
    cx, fy = ram.centre(s)
    return {'det': det, 'f': s['f'], 'x': s['x'], 'y': s['y'], 'col': cx >> 4, 'row': (s['y'] + 32) >> 4,
            'w': w if w is not None else ctx.weights.get(det, WEIGHTS[det]), 'info': info}


def _active(s, ctx):
    """Player object running on the campaign's own level map (a tube into a minigame, a stage exit or a death
    screen clears the player state routine to 0000 or swaps the map)."""
    return s['st'] != 0 and s['mapbank'] == ctx.mapbank and s['width'] == ctx.mapwidth


def _live(samples, ctx):
    out = []
    for s in samples:
        if s['f'] < ctx.settle:
            continue
        if not _active(s, ctx):
            break
        out.append(s)
    return out


def left_stage(samples, ctx, plan):
    """The player object stopped running on this level (stage exit, tube to a minigame, fail screen)."""
    for s in samples:
        if s['f'] >= ctx.settle and not _active(s, ctx):
            return [_ev('left_stage', s, ctx, 'player inactive/map changed (st %04X, bank %02X, game %02X)'
                        % (s['st'], s['mapbank'], s['game']))]
    return []


def in_wall(samples, ctx, plan):
    """A centre body point (feet or middle) sits in a solid cell (D500 type 01, from the sample's own table) for
    2+ samples, when the settled start wasn't already in a wall. The game never pushes the player out.
    Side points alone (l/r) don't count: the body is never collision-checked, so they overlap step edges."""
    m = ctx.map
    if not m or not m.valid:
        return []
    live = _live(samples, ctx)
    if not live or m.body_in_wall(live[0]['x'], live[0]['y'], live[0]['d500']):
        return []
    run, first, hits, min_y, last_in = 0, None, 0, None, None
    for i, s in enumerate(live):
        h = m.body_in_wall(s['x'], s['y'], s['d500'])
        if 'f' in h or 'm' in h:
            run += 1
            hits += 1
            last_in = i
            min_y = s['y'] if min_y is None else min(min_y, s['y'])
            if run == 2 and first is None:
                first = (s, h)
        else:
            run = 0
    if not first:
        return []
    s, h = first
    climbed = (s['y'] - min_y) // 16 if min_y is not None else 0
    # Did he come out on the far side (2+ rows from where he went in), and stand again afterwards?
    after = live[last_in + 1:]
    passed = ''
    bonus = 0
    if after:
        rows = (after[-1]['y'] - s['y']) // 16
        if abs(rows) >= 2:
            landed = any(a['st'] == STAND_ST for a in after)
            passed = ', came out %d rows %s%s' % (abs(rows), 'below' if rows > 0 else 'above',
                                                  ' and landed' if landed else '')
            bonus = 10 + (5 if landed else 0)
    e = _ev('in_wall', s, ctx, 'points %s, %d samples in a wall, min y %d (%d rows above entry)%s'
            % (h, hits, min_y, climbed, passed))
    e['w'] += min(10, hits // 20) + min(60, 3 * climbed) + bonus    # deeper/longer/through clips rank higher
    e['min_y'] = min_y
    e['through'] = (after[-1]['y'] - s['y']) // 16 if (after and passed) else 0   # rows, + = below
    e['landed'] = bool(passed) and passed.endswith('landed')
    return [e]


def oob(samples, ctx, plan):
    """Centre outside the map's columns, feet below the decoded rows, above y=-16, or a coordinate wrap."""
    m = ctx.map
    out = []
    for s in _live(samples, ctx):
        cx, fy = ram.centre(s)
        why = None
        if m and m.valid and not (0 <= cx >> 4 < m.width):
            why = 'column %d outside 0..%d' % (cx >> 4, m.width - 1)
        elif m and m.valid and fy >> 4 >= m.rows:
            why = 'feet row %d past the map (%d rows)' % (fy >> 4, m.rows)
        elif s['y'] < -16:
            why = 'y=%d above the level' % s['y']
        if why:
            out.append(_ev('oob', s, ctx, why))
            break
    return out


def zip_(samples, ctx, plan):
    """Position jump bigger than walking/falling allows between two samples (energy and stage unchanged)."""
    live = _live(samples, ctx)
    for a, b in zip(live, live[1:]):
        gap = max(1, b['f'] - a['f'])
        dx, dy = b['x'] - a['x'], b['y'] - a['y']
        if a['energy'] != b['energy'] or a['act'] != b['act'] or a['game'] != b['game']:
            continue
        if abs(dx) > 3 * gap + 10 or abs(dy) > 3 * gap + 10:   # lift beams snap X by ~11 px
            return [_ev('zip', b, ctx, 'moved (%+d,%+d) px in %d frames' % (dx, dy, gap))]
    return []


_SOLID_ONLY = bytes(1 if v == 1 else 0 for v in range(256))


def _region(ctx, d500: bytes):
    """Air region for this solid table, cached by which metatiles are solid. Some stages (cave) rewrite other
    D500 entries every few frames (animated tiles), which would otherwise force a fresh flood fill per sample."""
    cache = ctx.__dict__.setdefault('_solid_regions', {})
    key = d500.translate(_SOLID_ONLY)
    r = cache.get(key)
    if r is None and ctx.map and ctx.map.valid:
        r = ctx.map.air_region(ctx.start_cell, d500)
        if len(cache) < 256:
            cache[key] = r
    return r


def unreachable_cell(samples, ctx, plan):
    """Body centre in an open cell that is not 4-connected (through open cells) to the start: a pocket that
    can only be entered through a solid. Uses the sample's own solid table, so opened doors count."""
    m = ctx.map
    if not m or not m.valid:
        return []
    for s in _live(samples, ctx):
        cx = s['x'] + 33
        c, r = cx >> 4, (s['y'] + 32) >> 4
        if not m.inside(c, r) or m.is_solid(c, r, s['d500']):
            continue
        region = _region(ctx, s['d500'])
        if region and (c, r) not in region:
            return [_ev('unreachable_cell', s, ctx, 'cell (%d,%d) is sealed off from the start' % (c, r))]
    return []


def counter_anomaly(samples, ctx, plan):
    """A watched counter rises with no collectible tile at the player (tile-based counters: the cell the game's
    own probe reads, column (x+32)>>4, row (y+16)>>4, +-reach), or the same tile is credited twice, or a counter
    jumps by more than 1 / wraps."""
    out = []
    m = ctx.map
    for cfg in ctx.counters:
        name = cfg['name']
        credited = set()
        prev = None
        for s in _live(samples, ctx):
            if prev is not None and name in s:
                d = s[name] - prev[name]
                if d < -200 or d > 1:
                    out.append(_ev('counter_anomaly', s, ctx, '%s jumped %d -> %d' % (name, prev[name], s[name])))
                    break
                if d == 1 and cfg.get('types') and m and m.valid:
                    col, row = (s['x'] + 32) >> 4, (s['y'] + 16) >> 4
                    reach = cfg.get('reach', 0)
                    hit = None
                    # the count may have happened up to dump_every-1 frames before this sample: check both
                    for q in (s, prev):
                        qc, qr = (q['x'] + 32) >> 4, (q['y'] + 16) >> 4
                        for dc in range(-reach, reach + 1):
                            for dr in (0, -1, 1):
                                if m.special(qc + dc, qr + dr, prev['d600']) in cfg['types']:
                                    hit = (qc + dc, qr + dr)
                                    break
                            if hit:
                                break
                        if hit:
                            break
                    if hit is None:
                        out.append(_ev('counter_anomaly', s, ctx, '%s +1 (%d) with no collectible at the player '
                                       '(probe cell %d,%d)' % (name, s[name], col, row)))
                        break
                    if hit in credited:
                        out.append(_ev('counter_anomaly', s, ctx, '%s +1 (%d): collectible %s credited twice'
                                       % (name, s[name], hit)))
                        break
                    credited.add(hit)
            prev = s
    return out


def height_gain(samples, ctx, plan):
    """Feet higher above the last ground (any non-jump, non-fall state) than one full jump allows (46 px)."""
    limit = ctx.params.get('max_rise', 60)
    ground = None
    for s in _live(samples, ctx):
        fy = s['y'] + 48
        # ground = any state but jump/fall, or a fall with vy 0 (carried by a lift car or standing on an object)
        if s['st'] not in (JUMP_ST, FALL_ST) or (s['st'] == FALL_ST and s['vy'] == 0):
            ground = fy
            continue
        if ground is not None and ground - fy > limit:
            return [_ev('height_gain', s, ctx, 'rose %d px above the last ground' % (ground - fy))]
    return []


def softlock(samples, ctx, plan):
    """No movement for the last N frames while buttons were being pressed and energy > 0."""
    n = ctx.params.get('softlock_frames', 240)
    live = _live(samples, ctx)
    if not live or live[-1]['f'] - live[0]['f'] < n:
        return []
    end = live[-1]['f']
    tail = [s for s in live if s['f'] >= end - n]
    if any((s['x'], s['y']) != (tail[0]['x'], tail[0]['y']) for s in tail) or tail[-1]['energy'] == 0:
        return []
    held = [b for f, b in plan['inputs'] if end - n <= f <= end]
    before = [b for f, b in plan['inputs'] if f < end - n]
    if before:
        held.append(before[-1])
    if not any(b != '-' for b in held):
        return []
    return [_ev('softlock', tail[0], ctx, 'frozen at (%d,%d) for the last %d frames with input'
                % (tail[0]['x'], tail[0]['y'], n))]


def exit_without_quota(samples, ctx, plan):
    """Stage-clear result (CF8C=2) while collectibles < quota."""
    prev = None
    for s in samples:
        if prev and s['result'] == 2 and prev['result'] != 2 and s['coll'] < s['quota']:
            return [_ev('exit_without_quota', s, ctx, 'cleared with %d of %d' % (s['coll'], s['quota']))]
        prev = s
    return []


def odd_state(samples, ctx, plan):
    """Standing routine with vertical speed != 0 for 2+ samples (neutral-drop family)."""
    run = 0
    for s in _live(samples, ctx):
        if s['st'] == STAND_ST and s['vy'] != 0:
            run += 1
            if run == 2:
                return [_ev('odd_state', s, ctx, 'standing routine with vy=%d' % s['vy'])]
        else:
            run = 0
    return []


def novel_state(samples, ctx, plan):
    """A player state routine never seen in the baseline or the known list."""
    for s in _live(samples, ctx):
        if s['st'] not in ctx.known_states:
            e = _ev('novel_state', s, ctx, 'state routine %04X' % s['st'])
            e['key'] = '%04X' % s['st']
            return [e]
    return []


DETECTORS = {
    'in_wall': in_wall, 'oob': oob, 'zip': zip_, 'unreachable_cell': unreachable_cell,
    'counter_anomaly': counter_anomaly, 'height_gain': height_gain, 'softlock': softlock,
    'exit_without_quota': exit_without_quota, 'odd_state': odd_state, 'novel_state': novel_state,
    'left_stage': left_stage,
}


def run_all(samples, ctx, plan, exit_code=0) -> list:
    events = []
    if exit_code not in (0,):
        events.append({'det': 'crash', 'f': samples[-1]['f'] if samples else 0, 'x': 0, 'y': 0, 'col': 0, 'row': 0,
                       'w': ctx.weights.get('crash', WEIGHTS['crash']), 'info': 'exit code %d' % exit_code})
    if not samples:
        return events
    for name in ctx.enabled:
        events += DETECTORS[name](samples, ctx, plan)
    return events


def score(events) -> int:
    best = {}
    for e in events:
        best[e['det']] = max(best.get(e['det'], 0), e['w'])
    return sum(best.values())
