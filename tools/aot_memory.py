"""Prepare bounded WASM memory for the experimental P4 AOT profile.

Keep compatible with aster-firmware/tools/p4_aot.py (WAMR AOT format 6).
"""


def uleb(data, position):
    value = 0
    for shift in range(0, 35, 7):
        if position >= len(data):
            raise ValueError("truncated WASM integer")
        byte = data[position]
        position += 1
        value |= (byte & 127) << shift
        if not byte & 128:
            if value > 0xffffffff:
                break
            return value, position
    raise ValueError("invalid WASM integer")


def encode(value):
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return out


WASM32_MAX_PAGES = 65535  # The package's maximum byte count is a uint32.


def interruptible_wasm(data, max_pages=WASM32_MAX_PAGES):
    """Bound the compiler copy without forcing up-front shared-memory allocation."""
    if data[:8] != b"\0asm\x01\0\0\0" or not 1 <= max_pages <= WASM32_MAX_PAGES:
        raise ValueError("expected WASM32 and a representable page limit")
    out = bytearray(data[:8])
    position, found = 8, False
    while position < len(data):
        section = data[position]
        size, begin = uleb(data, position + 1)
        end = begin + size
        if end > len(data):
            raise ValueError("truncated WASM section")
        payload = data[begin:end]
        if section == 5:
            count, p = uleb(payload, 0)
            if count != 1 or found:
                raise ValueError("P4 AOT requires one defined memory")
            flags, p = uleb(payload, p)
            initial, p = uleb(payload, p)
            if flags not in (0, 1):
                raise ValueError("unsupported WASM memory flags")
            maximum = max_pages
            if flags & 1:
                declared, p = uleb(payload, p)
                maximum = min(declared, max_pages)
            if initial > maximum or p != len(payload):
                raise ValueError("memory minimum exceeds the P4 cap")
            payload = bytes(encode(1) + encode(1) + encode(initial) + encode(maximum))
            found = True
        out.append(section)
        out += encode(len(payload)) + payload
        position = end
    if not found:
        raise ValueError("P4 AOT requires a defined WASM32 memory")
    return bytes(out)


def require_interruptible_unshared(path):
    """Reject output from stock WAMR, which skips watchdog polls on private memory."""
    data = path.read_bytes()
    if (len(data) < 40 or data[:4] != b"\0aot" or int.from_bytes(data[8:12], "little") != 0
            or int.from_bytes(data[12:16], "little") < 24 or not data[39] & 0x80):
        raise ValueError("RV32 AOT requires Aster's wamrc with interruptible unshared memory")
    if int.from_bytes(data[4:8], "little") != 6:
        raise ValueError("Interruptible RV32 AOT requires Aster's native format v6")
