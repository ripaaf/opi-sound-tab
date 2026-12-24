"""Takes the sound out of wrappers that neither the built-in reader nor Windows opens. The sound itself is not changed.

Returns (bytes, extension of what is inside) or None."""


def unpack(b):
    if b[:4] == b'OggS':
        return ogg_flac(b)
    if b[:4] == b'\0\0\1\xba':
        return mpeg(b)
    if b[:3] == b'FLV':
        return flv(b)
    return None


def ogg_flac(b):
    packets, part, i, serial = [], b'', 0, None
    while b[i:i + 4] == b'OggS' and i + 27 <= len(b):
        segs = b[i + 27:i + 27 + b[i + 26]]
        i, mine = i + 27 + len(segs), b[i + 14:i + 18]
        if serial is None:
            serial = mine
        for n in segs:
            if mine == serial:
                part += b[i:i + n]
                if n < 255:
                    packets.append(part)
                    part = b''
            i += n
    if not packets or packets[0][:5] != b'\x7fFLAC':
        return None
    return packets[0][9:] + b''.join(packets[1:]), '.flac'


def mpeg(b):
    out, ac3, i = {}, {}, 0
    while (i := b.find(b'\0\0\1', i)) >= 0 and i + 9 < len(b):
        kind = b[i + 3]
        if kind < 0xbb:
            i += 4
            continue
        n = int.from_bytes(b[i + 4:i + 6], 'big')
        if 0xc0 <= kind <= 0xdf or kind == 0xbd:
            p = b[i + 6:i + 6 + n]
            if p[:1] and p[0] & 0xc0 == 0x80:  # MPEG-2 header
                p = p[3 + p[2]:]
            else:  # MPEG-1 header
                while p[:1] == b'\xff':
                    p = p[1:]
                if p[:1] and p[0] & 0xc0 == 0x40:
                    p = p[2:]
                p = p[5:] if p[:1] and p[0] >> 4 == 2 else p[10:] if p[:1] and p[0] >> 4 == 3 else p[1:]
            if kind != 0xbd:
                out.setdefault(kind, []).append(p)
            elif p[:1] and 0x80 <= p[0] <= 0x87:
                ac3.setdefault(p[0], []).append(p[4:])
        i += 6 + n
    for d, ext in ((out, '.mp2'), (ac3, '.ac3')):
        if d:
            return b''.join(d[min(d)]), ext
    return None


def flv(b):
    i, out, head, ext = int.from_bytes(b[5:9], 'big') + 4, [], None, None
    while i + 11 <= len(b):
        n = int.from_bytes(b[i + 1:i + 4], 'big')
        p = b[i + 11:i + 11 + n]
        if b[i] & 31 == 8 and len(p) > 2:
            kind = p[0] >> 4
            if kind in (2, 14):
                ext = '.mp3'
                out.append(p[1:])
            elif kind == 10 and p[1] == 0 and len(p) >= 4:  # what the AAC that follows looks like
                head = (max(1, p[2] >> 3), (p[2] & 7) << 1 | p[3] >> 7, p[3] >> 3 & 15)
            elif kind == 10 and head:
                ext, size = '.aac', len(p) - 2 + 7
                kind_, rate, ch = head
                out.append(bytes((255, 0xf1, (min(kind_, 4) - 1) << 6 | rate << 2 | ch >> 2, (ch & 3) << 6 | size >> 11, size >> 3 & 255, (size & 7) << 5 | 31, 0xfc)) + p[2:])
        i += 11 + n + 4
    return (b''.join(out), ext) if out else None
