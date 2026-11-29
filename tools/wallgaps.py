import sys
rom = open(sys.argv[1],'rb').read(); d = open(sys.argv[2],'rb').read()
def rd(a):
    if a >= 0xFF80: return d[0x8000 + a - 0xFF80]
    if a < 0xD000: return d[a-0xC000]
    return d[0x1000 + a-0xD000]
bank, width = rd(0xC1C5), rd(0xFFA9)
rows = []
for i in range(1, 256):
    p = rd(0xD300+i) | rd(0xD400+i) << 8
    if rows and p != rows[-1] + width: break
    rows.append(p)
mt = lambda r,c: rom[bank*0x4000 + rows[r] + c - 0x4000]
st = lambda r,c: rd(0xD500 + mt(r,c))
# level extent: last row with anything non-zero
last = max(r for r in range(len(rows)) if any(mt(r,c) for c in range(width)))
print('level rows 0..%d' % last)
ch = lambda r,c: {0:'.',1:'#',7:'=',14:'/',15:'/',16:'\\',17:'\\'}.get(st(r,c),'?')
gaps = []
for r in range(last+1):
    line = ''.join(ch(r,c) for c in range(width))
    lw = len(line) - len(line.lstrip('#')); rw = len(line) - len(line.rstrip('#'))
    if line[0] != '#' or line[-1] != '#':
        gaps.append((r, line))
print('rows where the outer wall column is not solid: %d' % len(gaps))
for r, line in gaps[:60]: print('%3d %s' % (r, line))
