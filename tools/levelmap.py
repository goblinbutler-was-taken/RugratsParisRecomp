import sys, struct, zlib
rom = open(sys.argv[1],'rb').read(); d = open(sys.argv[2],'rb').read(); out = sys.argv[3]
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
cam = (rd(0xC117) | rd(0xC118) << 8) - rows[0]
camr, camc = divmod(cam, width)
S = 4
W, H = width*S, len(rows)*S
col = {1:(220,40,40), 7:(40,200,40), 14:(60,60,255), 15:(60,60,255), 16:(60,60,255), 17:(60,60,255)}
spc = {2:(240,220,0), 4:(255,0,255), 5:(0,230,230), 6:(255,140,0), 7:(150,60,255), 0x16:(255,255,255)}
img = bytearray()
used = {}
for y in range(H):
    img.append(0)
    for x in range(W):
        r, c = y//S, x//S
        mt = rom[bank*0x4000 + rows[r] + c - 0x4000]
        t, s = rd(0xD500+mt), rd(0xD600+mt)
        px = col.get(t) or spc.get(s) or ((40,40,48) if mt == 0 else (70,70,80))
        if t or s: used[(t,s)] = used.get((t,s),0)+1
        if camr <= r < camr+9 and camc <= c < camc+10 and (r in (camr, camr+8) or c in (camc, camc+9)) and (x%S==0 or y%S==0):
            px = (255,255,255)
        img += bytes(px)
def chunk(t, b): return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t+b) & 0xffffffff)
png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(bytes(img), 9)) + chunk(b'IEND', b'')
open(out,'wb').write(png)
print('level bank %02X width %d rows %d map %04X-%04X; camera row %d col %d' % (bank, width, len(rows), rows[0], rows[-1]+width, camr, camc))
print('cells by (solid type, special type):', sorted(used.items()))
