# Shift everything after the header by one 4 KB page: TEXT 0..9000, DATA 9000..a000, LINKEDIT a000 (2013 layout)
import struct,sys
d=bytearray(open(sys.argv[1],'rb').read()); S=0x1000
u=lambda o:struct.unpack_from('<I',d,o)[0]; p=lambda o,v:struct.pack_into('<I',d,o,v)
off=28; segs={}; sig=None; ends=[]
cmds=[]
for _ in range(u(16)):
    cmds.append((u(off),off,u(off+4))); off+=cmds[-1][2]
for c,o,n in cmds:
    if c==1: segs[bytes(d[o+8:o+24]).rstrip(b'\0').decode()]=(o,u(o+24),u(o+28),u(o+32),u(o+36))
_,dva,dvs,dfo,dfs=segs['__DATA']; _,lva,lvs,lfo,lfs=segs['__LINKEDIT']
assert dva==dfo==0x8000 and lfo==0xc000
data=bytearray(d[dfo:dfo+0x1000]); assert not any(d[dfo+0x1000:dfo+dfs])
for i in range(0,0x1000,4):
    v,=struct.unpack_from('<I',data,i)
    if 0x4000<=v<0xc000: struct.pack_into('<I',data,i,v+S)
link=bytes(d[lfo:]); head=bytes(d[:0x4000]); text=bytes(d[0x4000:0x8000])
new=lfo-0xa000                                  # link info moves down by this much
d=bytearray(head+bytes(S)+text+data+link)
for c,o,n in cmds:
    if c==1:
        name=bytes(d[o+8:o+24]).rstrip(b'\0').decode()
        if name=='__TEXT': p(o+28,0x9000); p(o+36,0x9000)
        if name=='__DATA': p(o+24,0x9000); p(o+28,0x1000); p(o+32,0x9000); p(o+36,0x1000)
        if name=='__LINKEDIT': p(o+24,0xa000); p(o+28,0x1000*((len(link)+0xfff)//0x1000)); p(o+32,0xa000); p(o+36,len(link))
        for k in range(u(o+48)):
            s=o+56+68*k; p(s+32,u(s+32)+S)
            if u(s+40): p(s+40,u(s+40)+S)
    elif c==2:                                   # LC_SYMTAB
        p(o+8,u(o+8)-new); p(o+16,u(o+16)-new)
        for k in range(u(o+12)):
            e=u(o+8)+12*k
            if d[e+4]&0xe==0xe: p(e+8,u(e+8)+S)
    elif c==0xb:
        for f in (8+4*6,8+4*8,8+4*10,8+4*12,8+4*14,8+4*16):
            if u(o+f): p(o+f,u(o+f)-new)
    elif c in (0x22,0x80000022):
        for f in (8,16,24,32,40):
            if u(o+f): p(o+f,u(o+f)-new)
    elif c in (0x26,0x29,0x1d,0x2b) and u(o+8): p(o+8,u(o+8)-new)
    elif c&0x7fffffff in (0x33,0x34): raise SystemExit('chained fixups')
open(sys.argv[2],'wb').write(d)
