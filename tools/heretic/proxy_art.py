"""Temporary 'proxy art' for geometry milestones: rename every Heretic wall
texture / flat in a converted map to the closest-coloured Doom texture /
flat that the DOOM-FX ROM already contains (TEXTURELIST / FLOORLIST), so a
Heretic level can be built and played before the Heretic art pipeline exists.
"""
import struct


def _lumps(wad_bytes):
    _, n, off = struct.unpack_from('<4sII', wad_bytes, 0)
    out = []
    for i in range(n):
        pos, size, name = struct.unpack_from('<II8s', wad_bytes, off + 16 * i)
        out.append((name.rstrip(b'\0').decode('ascii', 'replace').upper(), wad_bytes[pos:pos + size]))
    return out


def _palette(lumps):
    pal = dict(lumps)['PLAYPAL'][:768]
    return [tuple(pal[i * 3:i * 3 + 3]) for i in range(256)]


def _patch_avg(data, pal):
    """Sum of colours and pixel count of a Doom-format patch."""
    if len(data) < 8:
        return (0, 0, 0), 0
    w = struct.unpack_from('<H', data, 0)[0]
    r = g = b = n = 0
    for x in range(w):
        p = struct.unpack_from('<I', data, 8 + 4 * x)[0]
        while p < len(data) and data[p] != 0xFF:
            length = data[p + 1]
            for c in data[p + 3:p + 3 + length]:
                cr, cg, cb = pal[c]
                r += cr; g += cg; b += cb; n += 1
            p += length + 4
    return (r, g, b), n


def texture_colours(wad_bytes):
    """{TEXTURE NAME: (r,g,b)} averaged over its patches."""
    lumps = _lumps(wad_bytes)
    pal = _palette(lumps)
    by = {}
    for n, d in lumps:
        by.setdefault(n, d)
    pn = by['PNAMES']
    pnames = [pn[4 + 8 * i:12 + 8 * i].rstrip(b'\0').decode('ascii', 'replace').upper()
              for i in range(struct.unpack_from('<I', pn, 0)[0])]
    cache = {}
    out = {}
    for tl in ('TEXTURE1', 'TEXTURE2'):
        d = by.get(tl)
        if not d or len(d) < 4:
            continue
        count = struct.unpack_from('<I', d, 0)[0]
        for i in range(count):
            o = struct.unpack_from('<I', d, 4 + 4 * i)[0]
            name = d[o:o + 8].rstrip(b'\0').decode('ascii', 'replace').upper()
            npatch = struct.unpack_from('<H', d, o + 20)[0]
            R = G = B = N = 0
            for k in range(npatch):
                _, _, pidx = struct.unpack_from('<hhH', d, o + 22 + 10 * k)
                pname = pnames[pidx] if pidx < len(pnames) else None
                if pname not in cache:
                    cache[pname] = _patch_avg(by.get(pname, b''), pal)
                (r, g, b), n = cache[pname]
                R += r; G += g; B += b; N += n
            if N:
                out[name] = (R / N, G / N, B / N)
    return out


def flat_colours(wad_bytes):
    lumps = _lumps(wad_bytes)
    pal = _palette(lumps)
    out, inside = {}, False
    for n, d in lumps:
        if n in ('F_START', 'FF_START'):
            inside = True
        elif n in ('F_END', 'FF_END'):
            inside = False
        elif inside and len(d) == 4096:
            r = g = b = 0
            for c in d:
                cr, cg, cb = pal[c]
                r += cr; g += cg; b += cb
            out[n] = (r / 4096, g / 4096, b / 4096)
    return out


def parse_texturelist(text):
    """Names in DOOM-FX TEXTURELIST that resolve to a real wall (have patches)."""
    lines = text.replace('\r', '').split('\n')
    names, i = [], 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        name = lines[i].split(',')[0].strip().upper()
        i += 1
        has_patch = i < len(lines) and lines[i].startswith(' ')
        while i < len(lines) and lines[i].startswith(' '):
            i += 1
        if has_patch:
            names.append(name)
        i += 2                      # wall translation + misc line
    return names


def parse_floorlist(text):
    """[(FLATNAME, palette index)] from DOOM-FX FLOORLIST."""
    lines = [l.strip() for l in text.replace('\r', '').split('\n')]
    out, i = [], 0
    while i < len(lines):
        if not lines[i]:
            i += 1
            continue
        name = lines[i].upper()
        try:
            idx = int(lines[i + 2])
        except (IndexError, ValueError):
            idx = None
        out.append((name, idx))
        i += 3
    return out


# Never used as colour stand-ins (they mean something specific in Doom).
EXCLUDE = {'SKY1', 'SKY2', 'SKY3', 'EXITSIGN', 'DOORBLU', 'DOORRED', 'DOORYEL',
           'EXITDOOR', 'DOORTRAK'}
# Functional textures: keep switches toggling (SW1x <-> SW2x pairs) and doors as doors.
EXPLICIT = {'SW1OFF': 'SW1GSTON', 'SW1ON': 'SW2GSTON', 'SW2OFF': 'SW1GARG', 'SW2ON': 'SW2GARG',
            'DOORSTON': 'BIGDOOR2', 'DOORWOOD': 'DOOR3', 'DOOREXIT': 'EXITDOOR',
            'METL1': 'DOORTRAK', 'METL2': 'DOORTRAK'}


def _nearest(c, table):
    return min(table, key=lambda kv: (kv[1][0] - c[0]) ** 2 + (kv[1][1] - c[1]) ** 2 + (kv[1][2] - c[2]) ** 2)[0]


class ProxyArt:
    def __init__(self, heretic_wad, doom_wad, texturelist_text, floorlist_text):
        doom_pal = _palette(_lumps(doom_wad))
        self.h_tex = texture_colours(heretic_wad)
        self.h_flat = flat_colours(heretic_wad)
        d_tex = texture_colours(doom_wad)
        rl_walls = set(parse_texturelist(texturelist_text))
        self.walls = [(n, c) for n, c in d_tex.items()
                      if n in rl_walls and n not in EXCLUDE and not n.startswith('SW')]
        self.explicit = {k: v for k, v in EXPLICIT.items() if v in rl_walls}
        self.flats = [(n, doom_pal[i]) for n, i in parse_floorlist(floorlist_text)
                      if i is not None and n != 'F_SKY1']
        if not self.walls or not self.flats:
            raise SystemExit('proxy art: no usable Doom walls/flats found')
        self.tex_map, self.flat_map = {}, {}

    def tex(self, name):
        if name in ('-', '') or name not in self.h_tex:
            return name
        if name not in self.tex_map:
            self.tex_map[name] = self.explicit.get(name) or _nearest(self.h_tex[name], self.walls)
        return self.tex_map[name]

    def flat(self, name):
        if name == 'F_SKY1' or name not in self.h_flat:
            return name
        if name not in self.flat_map:
            self.flat_map[name] = _nearest(self.h_flat[name], self.flats)
        return self.flat_map[name]

    def apply(self, m):
        sd = bytearray(m['SIDEDEFS'])
        for i in range(0, len(sd), 30):
            for off in (4, 12, 20):
                n = sd[i + off:i + off + 8].rstrip(b'\0').decode('ascii', 'replace').upper()
                sd[i + off:i + off + 8] = self.tex(n).encode('ascii')[:8].ljust(8, b'\0')
        se = bytearray(m['SECTORS'])
        for i in range(0, len(se), 26):
            for off in (4, 12):
                n = se[i + off:i + off + 8].rstrip(b'\0').decode('ascii', 'replace').upper()
                se[i + off:i + off + 8] = self.flat(n).encode('ascii')[:8].ljust(8, b'\0')
        m['SIDEDEFS'], m['SECTORS'] = bytes(sd), bytes(se)
