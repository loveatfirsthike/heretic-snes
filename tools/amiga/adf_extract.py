"""Minimal Amiga ADF (OFS/FFS) reader/extractor.

Usage:
  py adf_extract.py list  <disk.adf|disk.zip>
  py adf_extract.py extract <disk.adf|disk.zip> <outdir>

A .zip containing exactly one .adf is accepted directly.
"""
import io
import os
import struct
import sys
import zipfile

BSIZE = 512
T_HEADER, T_DATA, T_LIST = 2, 8, 16
ST_ROOT, ST_USERDIR, ST_FILE = 1, 2, -3
BAD_WIN = '<>:"|?*\\'


def load_image(path):
    if path.lower().endswith('.zip'):
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith('.adf')]
            if len(names) != 1:
                raise SystemExit(f'{path}: expected one .adf, found {names}')
            return zf.read(names[0]), names[0]
    with open(path, 'rb') as f:
        return f.read(), os.path.basename(path)


class ADF:
    def __init__(self, data):
        self.d = data
        if data[:3] != b'DOS':
            raise ValueError('not an AmigaDOS disk (bootblock %r)' % data[:4])
        self.dostype = data[3]
        self.ffs = bool(self.dostype & 1)
        self.intl = bool(self.dostype & 6)
        nblocks = len(data) // BSIZE
        self.root = nblocks // 2

    def blk(self, n):
        return self.d[n * BSIZE:(n + 1) * BSIZE]

    def l(self, b, off):
        return struct.unpack_from('>l', b, off)[0]

    def L(self, b, off):
        return struct.unpack_from('>L', b, off)[0]

    def name(self, b):
        n = b[0x1B0]
        return b[0x1B1:0x1B1 + n].decode('latin-1')

    def sectype(self, b):
        return self.l(b, BSIZE - 4)

    def dir_entries(self, n):
        b = self.blk(n)
        out = []
        for i in range(72):
            k = self.L(b, 24 + 4 * i)
            while k:
                eb = self.blk(k)
                out.append(k)
                k = self.L(eb, BSIZE - 16)  # hash_chain
        return out

    def file_data(self, n):
        hdr = self.blk(n)
        size = self.L(hdr, 0x144)
        blocks = []
        cur = hdr
        while True:
            cnt = self.L(cur, 8)
            for i in range(cnt):
                blocks.append(self.L(cur, 24 + 4 * (71 - i)))
            ext = self.L(cur, BSIZE - 8)
            if not ext:
                break
            cur = self.blk(ext)
        out = bytearray()
        for k in blocks:
            b = self.blk(k)
            if self.ffs:
                out += b
            else:
                ds = self.L(b, 12)
                out += b[24:24 + ds]
        return bytes(out[:size])

    def walk(self, n=None, prefix=''):
        if n is None:
            n = self.root
        for k in sorted(self.dir_entries(n), key=lambda k: self.name(self.blk(k)).lower()):
            b = self.blk(k)
            nm = self.name(b)
            st = self.sectype(b)
            path = prefix + nm
            if st == ST_USERDIR:
                yield path, None
                yield from self.walk(k, path + '/')
            elif st == ST_FILE:
                yield path, k
            # links (soft/hard) are skipped


def safe(component):
    return ''.join('%%%02x' % ord(c) if c in BAD_WIN or ord(c) < 32 else c for c in component)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    cmd, src = sys.argv[1], sys.argv[2]
    data, nm = load_image(src)
    adf = ADF(data)
    vol = adf.name(adf.blk(adf.root))
    if cmd == 'list':
        print(f'# {nm}: volume "{vol}" DOS{adf.dostype} ({"FFS" if adf.ffs else "OFS"})')
        for path, k in adf.walk():
            print(('      <dir> ' if k is None else '%11d ' % adf.L(adf.blk(k), 0x144)) + path)
    elif cmd == 'extract':
        out = sys.argv[3]
        nfiles = 0
        for path, k in adf.walk():
            dest = os.path.join(out, *[safe(p) for p in path.split('/')])
            if k is None:
                os.makedirs(dest, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, 'wb') as f:
                    f.write(adf.file_data(k))
                nfiles += 1
        print(f'{nm}: volume "{vol}" -> {out} ({nfiles} files)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
