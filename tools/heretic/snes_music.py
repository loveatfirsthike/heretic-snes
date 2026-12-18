"""DOOM-FX / Sculptured Software SNES music blob: reader, APU-image builder, BMUS disassembler.

Blob files (RLDATA:MUSIC/, built into the ROM by musicdrv.a / MUSICDAT.A):
  MUSIC_I  word per module: byte offset into MUSIC_L
  MUSIC_L  per module: groups [APU dest.W, chunk#.W ..., $FFFF] ..., dest 0 = end of module
  MUSIC_T  5 bytes per chunk: ROM address (3, bank $47+), size.W (bit 15 = RLC-compressed)
  MUSIC_C  the chunk data, ORG $470000
Module 0 is uploaded at boot and stays resident (driver tables, effects); a song module is uploaded on
top of it (musicdrv.a _LoadModule). Song id = (module << 8) | song index (rllevels.a EMSONGTable).
"""
import itertools
import struct

ROM_BASE = 0x470000


# --- BRR (S-DSP sample format) -----------------------------------------------------------------------
def _clamp16(v):
    return -32768 if v < -32768 else 32767 if v > 32767 else v


def _brr_predict(f, p1, p2):
    if f == 0:
        return 0
    if f == 1:
        return p1 + ((-p1) >> 4)
    if f == 2:
        return (p1 << 1) + ((-((p1 << 1) + p1)) >> 5) - p2 + (p2 >> 4)
    return (p1 << 1) + ((-(p1 + (p1 << 2) + (p1 << 3))) >> 6) - p2 + (((p2 << 1) + p2) >> 4)


def _brr_sample(nib, shift, f, p1, p2):
    s = (nib << shift) >> 1 if shift <= 12 else (-2048 if nib < 0 else 0)
    s = _clamp16(s + _brr_predict(f, p1, p2))
    return ((s << 1) & 0xFFFF ^ 0x8000) - 0x8000 >> 1     # 15-bit wrap like the DSP


def brr_decode(data):
    """-> list of samples (15-bit range, as the DSP sees them). Stops at the END block."""
    out, p1, p2 = [], 0, 0
    for o in range(0, len(data) - 8, 9):
        h = data[o]
        shift, f = h >> 4, (h >> 2) & 3
        for i in range(16):
            b = data[o + 1 + i // 2]
            nib = (b >> 4) if i % 2 == 0 else (b & 15)
            nib = nib - 16 if nib >= 8 else nib
            s = _brr_sample(nib, shift, f, p1, p2)
            out.append(s)
            p2, p1 = p1, s
        if h & 1:
            break
    return out


def brr_encode(pcm, loop_block=None):
    """pcm: samples (len % 16 == 0, 15-bit range). loop_block: block index the loop restarts at (or None).
    Greedy per-block search over filter x shift; blocks 0 and loop_block use filter 0 (no history)."""
    out = bytearray()
    p1 = p2 = 0
    nblk = len(pcm) // 16
    for k in range(nblk):
        blk = pcm[16 * k:16 * k + 16]
        best = None
        filters = (0,) if k == 0 or k == loop_block else (0, 1, 2, 3)
        for f in filters:
            for shift in range(13):
                q1, q2, err, nibs = p1, p2, 0, []
                for x in blk:
                    pred = _brr_predict(f, q1, q2)
                    n = max(-8, min(7, int(round((x - pred) / ((1 << shift) / 2.0)))))
                    s = _brr_sample(n, shift, f, q1, q2)
                    err += (s - x) ** 2
                    if best is not None and err >= best[0]:
                        break
                    nibs.append(n)
                    q2, q1 = q1, s
                else:
                    best = (err, f, shift, nibs, q1, q2)
        err, f, shift, nibs, q1, q2 = best
        h = (shift << 4) | (f << 2)
        if k == nblk - 1:
            h |= 1 | (2 if loop_block is not None else 0)
        out.append(h)
        for i in range(0, 16, 2):
            out.append(((nibs[i] & 15) << 4) | (nibs[i + 1] & 15))
        p1, p2 = q1, q2
    return bytes(out)


def unpack_rl(src, out_len):
    """Port of comp.a UnPackRL: LZ bitstream read backwards from the end, output written backwards."""
    out = bytearray(out_len)
    p = len(src) - 2                       # CDPtr -> last word
    st = {'a': struct.unpack_from('<H', src, p)[0], 'p': p}

    def bit():
        a = st['a']
        c = a & 1
        a >>= 1
        if a == 0:                         # sentinel shifted out: next word
            st['p'] -= 2
            w = struct.unpack_from('<H', src, st['p'])[0]
            c = w & 1
            a = (w >> 1) | 0x8000
        st['a'] = a
        return c

    def bits(n):
        v = 0
        for _ in range(n):
            v = (v << 1) | bit()
        return v

    d = out_len
    while d > 0:
        if not bit():
            if bit():                              # %01: 2 bytes from 8-bit offset
                n, off = 2, bits(8)
            else:                                  # %00: 1-8 literals
                for _ in range(bits(3) + 1):
                    d -= 1
                    out[d] = bits(8)
                continue
        else:
            v = bits(2)
            if v < 2:                              # %100 / %101: 3/4 bytes, 9/10-bit offset
                n, off = 3 + v, bits(9 + v)
            elif v == 3:                           # %111: 9-264 literals
                for _ in range(bits(8) + 9):
                    d -= 1
                    out[d] = bits(8)
                continue
            else:                                  # %110: 5-260 bytes, 12-bit offset
                n = bits(8) + 5
                off = bits(12)
        s = d + off
        for _ in range(n):
            d -= 1
            s -= 1
            out[d] = out[s]
    return bytes(out)


def pack_rl(data):
    """Inverse of unpack_rl (greedy backward LZ). Returns the compressed stream (without the size word)."""
    n = len(data)
    bits = []

    def put(v, w):
        for i in range(w - 1, -1, -1):
            bits.append((v >> i) & 1)

    # candidate positions by the 2 bytes *ending* at index j: key (data[j-1], data[j])
    heads = {}
    lits = []

    def flush():
        while lits:
            k = len(lits)
            if k >= 9:
                k = min(k, 264)
                bits.extend((1, 1, 1))
                put(k - 9, 8)
            else:
                bits.extend((0, 0))
                put(k - 1, 3)
            for b in lits[:k]:
                put(b, 8)
            del lits[:k]

    def add_heads(lo, hi):          # register end-positions e in [lo, hi) (source ends after d)
        for e in range(hi - 1, lo - 1, -1):
            if e >= 1:
                heads.setdefault((data[e - 1], data[e]), []).append(e)

    d = n
    registered = n                   # positions >= registered are in the table
    while d > 0:
        # sources must lie at higher addresses: end index s-1 = d-1+off, off>=1
        add_heads(d, registered)
        registered = min(registered, d)
        best_len, best_off = 0, 0
        if d >= 2:
            for e in itertools.islice(reversed(heads.get((data[d - 2], data[d - 1]), ())), 512):
                off = e - (d - 1)
                if off >= 4096:
                    break
                L = 2
                lim = min(d, 260)
                while L < lim and data[d - 1 - L] == data[e - L]:
                    L += 1
                if (L > best_len and (off < 256 or L >= 3 and off < 512 or L >= 4 and off < 1024 or L >= 5)):
                    best_len, best_off = L, off
                    if L == lim:
                        break
        L, off = best_len, best_off
        if L >= 5:
            pass
        elif L == 4 and off >= 1024 or L == 3 and off >= 512:
            L = 2 if off < 256 else 0
        elif L == 2 and off >= 256:
            L = 0
        if L >= 2:
            flush()
            if L == 2:
                bits.extend((0, 1))
                put(off, 8)
            elif L <= 4 and off < (512 if L == 3 else 1024):
                bits.extend((1, 0, L - 3))
                put(off, 9 + (L - 3))
            else:
                bits.extend((1, 1, 0))
                put(L - 5, 8)
                put(off, 12)
            d -= L
        else:
            d -= 1
            lits.append(data[d])
    flush()
    # pack: first word = 15 bits + sentinel, then 16-bit words; stream is read from its end backwards
    words = []
    k = min(15, len(bits))
    w = 1 << k
    for i in range(k):
        w |= bits[i] << i
    words.append(w)
    for j in range(k, len(bits), 16):
        w = 0
        for i, b in enumerate(bits[j:j + 16]):
            w |= b << i
        words.append(w)
    return b''.join(struct.pack('<H', w) for w in reversed(words))


class Blob:
    def __init__(self, files):
        """files: dict name -> bytes for MUSIC_I, MUSIC_L, MUSIC_T, MUSIC_C."""
        self.I, self.L, self.T, self.C = (files[k] for k in ('MUSIC_I', 'MUSIC_L', 'MUSIC_T', 'MUSIC_C'))
        self.chunks = []
        for i in range(len(self.T) // 5):
            addr = self.T[i * 5] | self.T[i * 5 + 1] << 8 | self.T[i * 5 + 2] << 16
            size = struct.unpack_from('<H', self.T, i * 5 + 3)[0]
            self.chunks.append((addr, size))
        self.index = list(struct.unpack('<%dH' % (len(self.I) // 2), self.I))

    @classmethod
    def load(cls, folder):
        import os
        return cls({k: open(os.path.join(folder, k), 'rb').read() for k in ('MUSIC_I', 'MUSIC_L', 'MUSIC_T', 'MUSIC_C')})

    def chunk(self, n):
        addr, size = self.chunks[n]
        o = addr - ROM_BASE
        if size & 0x8000:
            clen = size & 0x7FFF
            full = struct.unpack_from('<H', self.C, o)[0]
            return unpack_rl(self.C[o + 2:o + 2 + clen], full)
        return self.C[o:o + size]

    def groups(self, m):
        """[(apu_dest, [chunk#...])] for module m."""
        x = self.index[m]
        out = []
        while x + 2 <= len(self.L):
            dest = struct.unpack_from('<H', self.L, x)[0]
            if dest == 0:
                break
            x += 2
            cl = []
            while True:
                c = struct.unpack_from('<h', self.L, x)[0]
                x += 2
                if c < 0:
                    break
                cl.append(c)
            out.append((dest, cl))
        return out

    def module_blocks(self, m):
        """[(apu_addr, bytes)] uploaded by module m (chunks of a group are contiguous)."""
        blocks = []
        for dest, cl in self.groups(m):
            data = b''.join(self.chunk(c) for c in cl)
            blocks.append((dest, data))
        return blocks

    def apu_image(self, m, base=None):
        """64 KB APU RAM after module 0 (+ module m). Returns (bytearray, written-mask)."""
        ram = bytearray(0x10000) if base is None else bytearray(base)
        mask = bytearray(0x10000)
        for mod in ([0] if m == 0 else [0, m]):
            for addr, data in self.module_blocks(mod):
                ram[addr:addr + len(data)] = data
                mask[addr:addr + len(data)] = b'\x01' * len(data)
        return ram, mask


# ---------------------------------------------------------------------------
# driver data structures (turbo.all)
ARRAYBASE = 0x1EE0
ARRAYS = {'echo': 0, 'bsn': 2, 'ampenv': 4, 'pitchenv': 6, 'stereoenv': 8, 'toneenv': 10,
          'echospec': 12, 'bfx': 14, 'melody': 16, 'song': 26}
SOURCEDIR = 0x1F00          # DSP DIR page: 4 bytes per source (start.W, loop.W)
WAVEBLKOFS = 3              # 3 bytes before each wave: tune.W, mode flags


def w16(ram, a):
    return ram[a] | ram[a + 1] << 8


def item(ram, array, n):
    return w16(ram, w16(ram, ARRAYBASE + ARRAYS[array]) + 2 * n)


def song(ram, n):
    """-> list of melody (track) addresses."""
    p = item(ram, 'song', n)
    cnt = ram[p]
    return [w16(ram, p + 1 + 2 * i) for i in range(cnt)]


CMD = {0xE0: ('hwdetune', 2), 0xE1: ('ampart', 1), 0xE2: ('stereoart', 1), 0xE3: ('toneart', 1),
       0xE4: ('pitchart', 1), 0xE5: ('chanalloc', 3), 0xE6: ('stdalloc', 0), 0xE7: ('resettrack', 0),
       0xE9: ('effectsmask', 1), 0xEA: ('release', 0), 0xEB: ('pitchbend', 0), 0xEC: ('pitchbend+rel', 0),
       0xED: ('velocity', 1), 0xEE: ('ext', 2), 0xEF: ('absnote', 2),
       0xF0: ('end', 0), 0xF1: ('deltaex', 2), 0xF2: ('absoex', 1), 0xF3: ('priority', 1),
       0xF4: ('tie', 0), 0xF5: ('sound', 1), 0xF6: ('callphrase', 10), 0xF7: ('detune', 2),
       0xF8: ('wait32', 0), 0xF9: ('loop', 0), 0xFA: ('tempo', 1), 0xFB: ('pan', 1),
       0xFC: ('noretrigger', 0), 0xFD: ('wait64', 0), 0xFE: ('wait128', 0), 0xFF: ('wait256', 0)}


def disasm(ram, addr, limit=4000):
    """Decode a melody byte stream -> list of (addr, op, args). Stops at end/loop."""
    out = []
    a = addr
    pb = False
    while len(out) < limit:
        b = ram[a]
        if pb:                                   # pitch-bend sub-stream (DoPlay_PitchBend)
            hi, lo = b >> 4, b & 15
            if hi:
                out.append((a, 'pb', (hi - 8, lo)))
                a += 1
                continue
            if b == 0:
                out.append((a, 'pbend', ()))
                a += 1
                pb = False
                continue
            if b == 1:
                out.append((a, 'pbwait', (ram[a + 1],)))
                a += 2
                continue
            if b == 2:
                out.append((a, 'pbrelease', ()))
                a += 1
                continue
            out.append((a, 'pblong', (struct.unpack('b', ram[a + 1:a + 2])[0], lo)))
            a += 2
            continue
        if b < 0x80:
            out.append((a, 'rel', ((b >> 3) - 8, (b & 7) + 1)))
            a += 1
        elif b < 0xC0:
            out.append((a, 'note', (b - 96, ram[a + 1])))
            a += 2
        elif b < 0xE0:
            out.append((a, 'rest', (b - 0xBF,)))
            a += 1
        else:
            name, n = CMD.get(b, ('?%02X' % b, 0))
            if b == 0xF6:                        # Begin.W End.W NumLoops FreqOfs.W VolScale.W NumInsts insts...
                n = 10 + ram[a + 10]
            args = tuple(ram[a + 1:a + 1 + n])
            out.append((a, name, args))
            a += 1 + n
            if name in ('pitchbend', 'pitchbend+rel'):
                pb = True
            if name in ('end', 'loop'):
                break
    return out
