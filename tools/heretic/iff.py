"""Minimal IFF ILBM reader/writer (ByteRun1 + planar), enough for DOOM-FX art."""
import struct


def chunks(data):
    if data[:4] != b'FORM':
        raise ValueError('not an IFF FORM')
    p, out = 12, []
    while p + 8 <= len(data):
        cid = data[p:p + 4].decode('latin-1')
        n = struct.unpack('>I', data[p + 4:p + 8])[0]
        out.append((cid, data[p + 8:p + 8 + n]))
        p += 8 + n + (n & 1)
    return out


def _unpack_byterun1(src, size):
    out, i = bytearray(), 0
    while len(out) < size and i < len(src):
        n = src[i]; i += 1
        if n < 128:
            out += src[i:i + n + 1]; i += n + 1
        elif n > 128:
            out += bytes([src[i]]) * (257 - n); i += 1
    return bytes(out[:size])


def _pack_byterun1(row):
    out, i, n = bytearray(), 0, len(row)
    while i < n:
        j = i
        while j + 1 < n and row[j + 1] == row[i] and j - i < 127:
            j += 1
        if j > i:                                   # run of j-i+1 >= 2
            out += bytes([257 - (j - i + 1), row[i]]); i = j + 1
            continue
        j = i
        while j < n and j - i < 128 and not (j + 1 < n and row[j + 1] == row[j]):
            j += 1
        j = max(j, i + 1)
        out += bytes([j - i - 1]) + row[i:j]; i = j
    return bytes(out)


class ILBM:
    def __init__(self, w, h, pixels, cmap, planes=8, extra=None):
        self.w, self.h, self.pixels, self.cmap, self.planes = w, h, pixels, cmap, planes
        self.extra = extra or []          # other chunks to preserve [(id, bytes)]

    @classmethod
    def read(cls, data):
        cs = chunks(data)
        d = dict(cs)
        w, h, x, y, planes, masking, comp, _, transp, xa, ya, pw, ph = struct.unpack('>HHhhBBBBHBBhh', d['BMHD'])
        cmap = d.get('CMAP', b'')
        rowbytes = ((w + 15) // 16) * 2
        nplanes = planes + (1 if masking == 1 else 0)
        body = d.get('BODY', b'')
        size = rowbytes * nplanes * h
        raw = _unpack_byterun1(body, size) if comp == 1 else body[:size]
        px = bytearray(w * h)
        for yy in range(h):
            for pl in range(planes):
                base = (yy * nplanes + pl) * rowbytes
                bit = 1 << pl
                for xx in range(w):
                    if raw[base + (xx >> 3)] & (0x80 >> (xx & 7)):
                        px[yy * w + xx] |= bit
        extra = [(k, v) for k, v in cs if k not in ('BMHD', 'CMAP', 'BODY')]
        return cls(w, h, bytes(px), [tuple(cmap[i * 3:i * 3 + 3]) for i in range(len(cmap) // 3)], planes, extra)

    def write(self, compress=True):
        rowbytes = ((self.w + 15) // 16) * 2
        body = bytearray()
        for yy in range(self.h):
            row = self.pixels[yy * self.w:(yy + 1) * self.w]
            for pl in range(self.planes):
                bits = bytearray(rowbytes)
                bit = 1 << pl
                for xx, c in enumerate(row):
                    if c & bit:
                        bits[xx >> 3] |= 0x80 >> (xx & 7)
                body += _pack_byterun1(bytes(bits)) if compress else bits
        bmhd = struct.pack('>HHhhBBBBHBBhh', self.w, self.h, 0, 0, self.planes, 0,
                           1 if compress else 0, 0, 0, 10, 11, self.w, self.h)
        cmap = b''.join(bytes(c) for c in self.cmap)

        def ck(i, d):
            return i.encode('latin-1') + struct.pack('>I', len(d)) + d + (b'\0' if len(d) & 1 else b'')
        inner = b'ILBM' + ck('BMHD', bmhd) + ck('CMAP', cmap)
        for k, v in self.extra:
            inner += ck(k, v)
        inner += ck('BODY', bytes(body))
        return b'FORM' + struct.pack('>I', len(inner)) + inner
