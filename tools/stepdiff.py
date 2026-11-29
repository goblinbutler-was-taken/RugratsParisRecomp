#!/usr/bin/env python3
"""Compare a recompiled-mode step log against an interpreter-mode step log.

Every recompiled step (block start) must match the interpreter's state at the
same total cycle count. Prints the first mismatch and the block that preceded it.
usage: stepdiff.py rc_steplog interp_steplog
"""
import sys

rc_path, in_path = sys.argv[1], sys.argv[2]
interp = {}
order = []
with open(in_path) as f:
    for line in f:
        cyc = line.split(' ', 1)[0]
        if cyc not in interp:
            interp[cyc] = line.rstrip()
            order.append(cyc)
pos = {c: i for i, c in enumerate(order)}
prev = None
n = 0
with open(rc_path) as f:
    for line in f:
        line = line.rstrip()
        cyc = line.split(' ', 1)[0]
        n += 1
        ref = interp.get(cyc)
        if ref is None or ref != line:
            print('first mismatch after %d matching steps' % n)
            print('previous rc step : %s' % prev)
            print('rc               : %s' % line)
            print('interp same cyc  : %s' % ref)
            if prev:
                pc = prev.split()[0]
                i = pos.get(pc)
                if i is not None:
                    print('interp steps from previous rc step:')
                    for c in order[i:i + 40]:
                        print('   ', interp[c])
            sys.exit(1)
        prev = line
print('all %d recompiled steps match the interpreter' % n)
