# SPDX-License-Identifier: MIT
"""Optional ASTERFS transport for canonical SDK-built P4 packages.

ARD1 is private transfer data, never an installable AST. Keep the signed ASTP
prefix, padded changed files and signature verbatim. The receiver reconstitutes
all other file bytes from the selected application's versioned assets.
"""
import hashlib
import re
import struct

BOARD = 'osptek-p4-st7102'
HEADER = struct.Struct('<4sIIIQ32s40s')  # magic, AST size, prefix size, count, literal mask, SHA, board
MAX_PACKAGE = 32 * 1024 * 1024


def supported(fields):
    return (fields.get('board') == BOARD and fields.get('target') == 'riscv'
            and fields.get('serial') == 'shared' and fields.get('transfer') == 'packages'
            and fields.get('drop') == 'crc32' and fields.get('reuse') == '1')


def has_source(app_id, reply):
    """Avoid uploading the program twice on first install or a flat layout."""
    results = re.findall(r'(?m)^APP command result=(-?\d+)\r?$', reply)
    info = [line for line in reply.splitlines() if line.startswith('APP info ')]
    if results == ['-6'] and not info:  # ASTER_ENOENT
        return False
    if results != ['0'] or len(info) != 1:
        raise RuntimeError('unconfirmed application inventory; no package sent')
    # Private builds may use labels such as "1.0 beta". The firmware's
    # version[24] is descriptive and must not hide a second protocol field.
    match = re.fullmatch(
        r'APP info id=(?P<id>\S+) version=(?P<version>[^\x00-\x1f\x7f]{0,23}) '
        r'slot=(?P<slot>-1|0|1) abi_compatible=[01] aot=[01] '
        r'state=(?P<state>[0-3]) permissions=0x[0-9a-fA-F]+ launch_check=-?\d+', info[0])
    if not match or match['id'] != app_id or re.search(r' \w+=', match['version']):
        raise RuntimeError('unexpected application inventory; no package sent')
    if match['state'] in ('1', '2'):
        raise RuntimeError('application running or paused; stop it before deployment')
    return match['slot'] != '-1'


def _assets(image):
    """Accept only the unambiguous subset also accepted by the device."""
    if not 72 <= len(image) <= MAX_PACKAGE:
        return
    magic, fmt, header, flags = struct.unpack_from('<4sHHI', image)
    if (magic, fmt, header) != (b'ASTP', 1, 72) or flags not in (4, 5):
        return
    end = len(image) - (64 if flags & 1 else 0)
    cursor = 72
    for pos in (12, 20, 28, 40):
        offset, size = struct.unpack_from('<II', image, pos)
        if (size and offset != cursor) or (not size and (offset or pos != 40)):
            return
        cursor += (size + 3) & ~3
    start, length = struct.unpack_from('<II', image, 64)
    if start != cursor or start + length != end or length < 16:
        return
    tag, version, count = struct.unpack_from('<4sHH', image, start)
    if tag != b'ASTR' or version != 1 or not 1 <= count <= 64 or 16 + 12 * count > length:
        return
    names, records = set(), []
    cursor = start + 16 + 12 * count
    for i in range(count):
        path, offset, size = struct.unpack_from('<III', image, start + 16 + 12 * i)
        stop = image.find(b'\0', cursor, min(end, cursor + 96))
        if start + path != cursor or stop < 0:
            return
        name = bytes(image[cursor:stop]).lower()
        if (not re.fullmatch(rb'[a-z0-9_-][a-z0-9._-]*(/[a-z0-9_-][a-z0-9._-]*)*', name)
                or name.endswith(b'.') or b'./' in name or b'..' in name
                or any(name == old or name.startswith(old + b'/') or old.startswith(name + b'/')
                       for old in names)):
            return
        names.add(name)
        cursor = stop + 1
        records.append((start + offset, size))
    cursor = prefix = (cursor + 3) & ~3
    for offset, size in records:
        if offset != cursor or size > end - cursor:
            return
        cursor += (size + 3) & ~3
        if any(image[offset + size:cursor]):
            return
    if cursor == end:
        return prefix, end, records


def packet(image, literals=0):
    """Return a compact candidate or None when a full transfer is preferable."""
    layout = _assets(image)
    if not layout:
        return
    prefix, end, files = layout
    n = len(files)
    if not 0 <= literals < (1 << n):
        raise ValueError('invalid asset request mask')
    data = memoryview(image)
    payloads = [data[p:p + ((size + 3) & ~3)] for i, (p, size) in enumerate(files)
                if literals & (1 << i)]
    size = HEADER.size + n * 32 + prefix + sum(map(len, payloads)) + len(image) - end
    if size >= len(image):
        return
    head = HEADER.pack(b'ARD1', len(image), prefix, n, literals,
                       hashlib.sha256(data).digest(), BOARD.encode())
    hashes = [hashlib.sha256(data[p:p + size]).digest() for p, size in files]
    return b''.join([head, *hashes, data[:prefix], *payloads, data[end:]])
