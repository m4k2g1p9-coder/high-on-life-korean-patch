# UE pak v11 reader (unencrypted). list / extract.
# usage: python pak.py list <pak> [regex]
#        python -I pak.py extract <pak> <regex> <outdir> [game_exe]
#        python -I pak.py extract <pak> <regex> <outdir> --stdlib
#        python -I pak.py pack <output.pak> <inputdir>
import hashlib
import os, re, struct, sys, zlib
from pathlib import Path, PurePosixPath

def rd_fstring(b, p):
    n = struct.unpack_from('<i', b, p)[0]; p += 4
    if n == 0:
        return '', p
    if n < 0:
        n = -n * 2
        s = b[p:p + n].decode('utf-16-le').rstrip('\0'); return s, p + n
    s = b[p:p + n].decode('utf-8', 'replace').rstrip('\0'); return s, p + n

class Pak:
    def __init__(self, path):
        self.path = path
        self.f = open(path, 'rb')
        f = self.f
        f.seek(0, 2); size = f.tell()
        # footer: guid16 enc1 magic4 ver4 off8 size8 hash20 methods 5*32
        foot_len = 16 + 1 + 4 + 4 + 8 + 8 + 20 + 5 * 32
        f.seek(size - foot_len); ft = f.read(foot_len)
        magic, ver, ioff, isz = struct.unpack_from('<IiQQ', ft, 17)
        assert magic == 0x5A6F12E1, hex(magic)
        assert ft[16] == 0, 'encrypted index'
        self.version = ver
        self.methods = [''] + [ft[61 + i * 32:61 + (i + 1) * 32].split(b'\0')[0].decode() for i in range(5)]
        f.seek(ioff); idx = f.read(isz)
        if hashlib.sha1(idx).digest() != ft[41:61]:
            raise ValueError('Invalid pak primary index hash')
        self.mount, p = rd_fstring(idx, 0)
        mount_prefix = self.mount[9:] if self.mount.startswith('../../../') else self.mount
        nentries, seed = struct.unpack_from('<iQ', idx, p); p += 12
        has_phi = struct.unpack_from('<i', idx, p)[0]; p += 4
        if has_phi:
            p += 8 + 8 + 20
        has_fdi = struct.unpack_from('<i', idx, p)[0]; p += 4
        if not has_fdi:
            raise ValueError('Pak full directory index is required')
        fdi_off, fdi_size = struct.unpack_from('<qq', idx, p); p += 8 + 8 + 20
        fdi_hash = idx[p - 20:p]
        enc_size = struct.unpack_from('<i', idx, p)[0]; p += 4
        self.enc = idx[p:p + enc_size]
        f.seek(fdi_off); fdi = f.read(fdi_size)
        if hashlib.sha1(fdi).digest() != fdi_hash:
            raise ValueError('Invalid pak full directory index hash')
        q = 0
        ndirs = struct.unpack_from('<i', fdi, q)[0]; q += 4
        self.files = {}
        for _ in range(ndirs):
            d, q = rd_fstring(fdi, q)
            nf = struct.unpack_from('<i', fdi, q)[0]; q += 4
            for _ in range(nf):
                fn, q = rd_fstring(fdi, q)
                eo = struct.unpack_from('<i', fdi, q)[0]; q += 4
                directory = '' if d == '/' else d
                self.files[mount_prefix + directory + fn] = eo

    def read_stdlib(self, name):
        """Read an entry using the pure Python Oodle decoder when needed."""
        if __package__:
            from . import ooz
        else:
            import ooz
        return self.read(name, ooz)

    def entry(self, eo):
        b = self.enc; p = eo
        v = struct.unpack_from('<I', b, p)[0]; p += 4
        bsz = (v & 0x3f) << 11
        nblk = (v >> 6) & 0xffff
        encrypted = (v >> 22) & 1
        meth = (v >> 23) & 0x3f
        if (v & 0x3f) == 0x3f:
            bsz = struct.unpack_from('<I', b, p)[0]; p += 4
        def num(bit):
            nonlocal p
            if (v >> bit) & 1:
                x = struct.unpack_from('<I', b, p)[0]; p += 4
            else:
                x = struct.unpack_from('<Q', b, p)[0]; p += 8
            return x
        off = num(31); usize = num(30)
        csize = num(29) if meth else usize
        hdr = 8 + 8 + 8 + 4 + 20 + 1 + 4 + ((4 + 16 * nblk) if meth else 0)
        blocks = []
        if nblk == 1 and not encrypted:
            blocks = [(hdr, hdr + csize)]
        elif nblk:
            s = hdr
            for _ in range(nblk):
                n = struct.unpack_from('<I', b, p)[0]; p += 4
                blocks.append((s, s + n))
                s += (n + 15) & ~15 if encrypted else n
        return dict(off=off, usize=usize, csize=csize, meth=self.methods[meth], blocks=blocks,
                    bsz=bsz, encrypted=encrypted)

    def read(self, name, oodle=None):
        e = self.entry(self.files[name])
        assert not e['encrypted']
        f = self.f
        f.seek(e['off'] + 28)
        expected_hash = f.read(20)
        if not e['meth']:
            f.seek(e['off'] + 53)
            data = f.read(e['usize'])
            if len(data) != e['usize'] or hashlib.sha1(data).digest() != expected_hash:
                raise ValueError(f'Invalid pak payload: {name}')
            return data
        out = bytearray(); left = e['usize']
        compressed_hash = hashlib.sha1()
        block_size = e['bsz'] or e['usize']
        for s, t in e['blocks']:
            f.seek(e['off'] + s); cb = f.read(t - s)
            compressed_hash.update(cb)
            want = min(block_size, left)
            if e['meth'] == 'Zlib':
                ub = zlib.decompress(cb)
            elif e['meth'] == 'Oodle':
                if oodle is None:
                    raise RuntimeError('Game executable required for Oodle emulation')
                ub = oodle.decompress(cb, want)
            else:
                raise RuntimeError(e['meth'])
            if len(ub) != want:
                raise ValueError(f'Invalid decompressed block size: {name}')
            out += ub; left -= len(ub)
        if left or compressed_hash.digest() != expected_hash:
            raise ValueError(f'Invalid compressed pak payload: {name}')
        return bytes(out)


def _fstring(value):
    if value.isascii():
        data = value.encode('ascii') + b'\0'
        return struct.pack('<i', len(data)) + data
    data = value.encode('utf-16-le') + b'\0\0'
    return struct.pack('<i', -(len(data) // 2)) + data


def _index_location(offset, data):
    return struct.pack('<QQ', offset, len(data)) + hashlib.sha1(data).digest()


def write_pak(destination, files):
    """Write unencrypted, uncompressed pak v11 from {mounted_path: bytes}."""
    encoded = bytearray()
    directories = {'/': {}}
    destination = Path(destination)
    with destination.open('xb') as stream:
        for name, data in sorted(files.items()):
            path = PurePosixPath(name)
            if path.is_absolute() or path.as_posix() != name or '..' in path.parts or '\\' in name or not path.name:
                raise ValueError(f'Invalid mounted path: {name!r}')
            parent = path.parent
            for directory in reversed(path.parents):
                if directory.parts:
                    directories.setdefault(directory.as_posix() + '/', {})
            directory = parent.as_posix() + '/' if parent.parts else '/'
            directories[directory][path.name] = len(encoded)
            offset, size = stream.tell(), len(data)
            flags = (0x80000000 if offset <= 0xFFFFFFFF else 0) | (0x40000000 if size <= 0xFFFFFFFF else 0)
            encoded += struct.pack('<I', flags)
            encoded += struct.pack('<I' if flags & 0x80000000 else '<Q', offset)
            encoded += struct.pack('<I' if flags & 0x40000000 else '<Q', size)
            stream.write(struct.pack('<QQQI20sBI', 0, size, size, 0, hashlib.sha1(data).digest(), 0, 0))
            stream.write(data)
        directory_index = bytearray(struct.pack('<i', len(directories)))
        for directory, entries in directories.items():
            directory_index += _fstring(directory) + struct.pack('<i', len(entries))
            for filename, entry in entries.items():
                directory_index += _fstring(filename) + struct.pack('<i', entry)
        index_offset = stream.tell()
        index_prefix = _fstring('../../../') + struct.pack('<iQii', len(files), 0, 0, 1)
        index_suffix = struct.pack('<i', len(encoded)) + encoded + struct.pack('<i', 0)
        directory_offset = index_offset + len(index_prefix) + 36 + len(index_suffix)
        index = index_prefix + _index_location(directory_offset, directory_index) + index_suffix
        stream.write(index)
        stream.write(directory_index)
        stream.write(bytes(17) + struct.pack('<Ii', 0x5A6F12E1, 11)
                     + _index_location(index_offset, index) + bytes(160))


def main():
    cmd, path = sys.argv[1], sys.argv[2]
    if cmd == 'pack':
        root = Path(sys.argv[3])
        files = {file.relative_to(root).as_posix(): file.read_bytes() for file in root.rglob('*') if file.is_file()}
        write_pak(path, files)
        print('packed', len(files))
        return
    pk = Pak(path)
    rx = re.compile(sys.argv[3] if len(sys.argv) > 3 else '.', re.I)
    if cmd == 'list':
        print('version', pk.version, 'mount', pk.mount, 'methods', pk.methods, 'files', len(pk.files))
        for n in sorted(pk.files):
            if rx.search(n):
                e = pk.entry(pk.files[n]); print(n, e['usize'], e['meth'] or 'none')
    elif cmd == 'extract':
        outdir = sys.argv[4]
        stdlib = sys.argv[5:] == ['--stdlib']
        oodle = None
        if len(sys.argv) > 5:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
        if len(sys.argv) > 5 and not stdlib:
            from oodle import OodleDecoder
            oodle = OodleDecoder(sys.argv[5])
        n = 0
        for name in sorted(pk.files):
            if rx.search(name):
                data = pk.read_stdlib(name) if stdlib else pk.read(name, oodle)
                dst = os.path.join(outdir, name.replace('/', os.sep))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                open(dst, 'wb').write(data); n += 1
        print('extracted', n)

if __name__ == '__main__':
    main()
