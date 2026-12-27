#!/usr/bin/env python3
"""aster_send — ship a file to SD over the shared shell UART or legacy USB-CDC.

ASTERFS 3 (ESP-IDF and Zephyr):
    ASTERPUT <abs-path> <len> <crc32-hex> <offset>\n
    ACK <offset> gates each 512-byte frame. RESUME reports durable bytes.
    OK follows verification of the complete file.

CLI:
    aster_send.py [--port auto] <local-file> [<sd-path>]
    aster_send.py --ping
"""
import argparse
from contextlib import nullcontext
import glob
import os
import re
import sys
import time
import zlib
from pathlib import Path

import serial

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aster_board  # noqa: E402
import asset_reuse
from target_checks import validate_device  # noqa: E402


class RetryError(Exception):
    """integrity failed (crc/length); safe to resend the whole file."""


# Firmware waits 30 s for the next frame before syncing .part and sending RESUME.
ACK_TIMEOUT = 40.0


class _WindowsNativeUsbSerial(serial.Serial):
    """Release the ESP32 native CDC control lines together before closing."""

    def close(self):
        try:
            if self.is_open:
                import ctypes
                from serial import win32

                dcb = win32.DCB()
                dcb.DCBlength = ctypes.sizeof(dcb)
                if win32.GetCommState(self._port_handle, ctypes.byref(dcb)):
                    # Closing usbser.sys with asserted controls can pulse reset.
                    # Separate DTR and RTS calls can also leave an intermediate state.
                    dcb.fDtrControl = win32.DTR_CONTROL_DISABLE
                    dcb.fRtsControl = win32.RTS_CONTROL_DISABLE
                    win32.SetCommState(self._port_handle, ctypes.byref(dcb))
        finally:
            super().close()


def open_serial(port, **kwargs):
    """Open and close without pulsing ESP32 reset through DTR/RTS transitions."""
    from serial.tools import list_ports
    bridge = next((p for p in list_ports.comports() if p.device == port), None)
    native_usb = bridge is not None and (bridge.vid, bridge.pid) == (0x303a, 0x1001)
    serial_type = _WindowsNativeUsbSerial if native_usb and os.name == "nt" else serial.Serial
    connection = serial_type(port=None, baudrate=115200, **kwargs)
    # Match the asserted pair established by these drivers on open; changing
    # one line alone transiently requests a reset. POSIX native USB also
    # disables HUPCL below so close does not drop this stable pair.
    asserted = native_usb or (bridge is not None and bridge.vid == 0x1a86)
    connection.dtr = asserted
    connection.rts = asserted
    connection.port = port
    connection.open()
    # Linux CDC-ACM otherwise drops modem lines on the final close. On the
    # ESP32 native USB Serial/JTAG bridge that can trigger a USB-UART reset,
    # including during post-reboot recovery. Keep explicit SDK line states.
    if os.name == "posix" and native_usb and callable(getattr(connection, "fileno", None)):
        import termios
        attributes = termios.tcgetattr(connection.fileno())
        attributes[2] &= ~termios.HUPCL
        termios.tcsetattr(connection.fileno(), termios.TCSANOW, attributes)
    return connection


def protocol_line(raw):
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw.decode(errors="replace")).strip()
    # Shell may redraw a prompt before a service response; logs are never tokens.
    while text.startswith("aster:~$"):
        text = text.removeprefix("aster:~$").lstrip()
    return text


def _probe(s):
    """Send ASTERPING, retrying when USB CDC drops the first write on reopen."""
    for _ in range(3):
        s.reset_input_buffer()
        s.write(b"ASTERPING\n")
        s.flush()
        deadline = time.monotonic() + 1.0
        buf = b""
        while time.monotonic() < deadline:
            buf += s.read(64)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                token = protocol_line(line)
                if token.startswith("PONG "):
                    return token
        time.sleep(0.15)
    return None


def find_port(prefer=None, brd=None, *, manifest=None, console_for=None):
    """Select a compatible endpoint before writing anything beyond ASTERPING."""
    brd = brd or aster_board.get(None)
    data_port, previous = console_for or (None, None)
    explicit = prefer and prefer != "auto"
    if explicit:
        cands = [prefer]
    elif console_for or os.name == "nt" or not (brd["console"] or brd["data"]["glob"]):
        from serial.tools import list_ports
        cands = [port.device for port in list_ports.comports()]
    else:
        cands = [brd["console"]] + sorted(glob.glob(brd["data"]["glob"]))
    matches, shared = [], []
    boards = set()
    rejected = None
    for p in dict.fromkeys(filter(None, cands)):
        if data_port and p.casefold() == data_port.casefold():
            continue
        try:
            with open_serial(p, timeout=0.5, write_timeout=3) as s:
                pong = _probe(s)
        except (OSError, ValueError):
            if explicit:
                raise
            continue
        if not pong:
            continue
        try:
            fields = validate_device(pong, brd, manifest=manifest, previous=previous)
        except ValueError as error:
            if explicit:
                raise
            rejected = error
            continue
        boards.add(fields.get("board"))
        if fields.get("serial") == "shared":
            shared.append((p, pong))
        else:
            matches.append((p, pong))
    if console_for:
        if len(shared) != 1:
            raise ValueError("expected one matching serial=shared shell, specify --console")
        return shared[0]
    eligible = shared or matches
    if len(eligible) > 1 or len(boards) > 1:
        raise ValueError("multiple compatible devices, select --port: " +
                         ", ".join(p for p, _ in shared + matches))
    if not eligible and rejected:
        raise rejected
    return eligible[0] if eligible else (None, None)


def _token(s, tmo, pending=None):
    """Read a protocol line without reconfiguring a live Windows CDC port."""
    deadline = time.monotonic() + tmo
    buf = pending if pending is not None else bytearray()
    # A read can include part of the next log line or shell prompt.
    buffered = len(buf)
    reply = None
    while time.monotonic() < deadline:
        # Once a reply is complete, drain only that read's original backlog.
        # A stream of new console logs must not keep renewing the budget.
        if reply is None:
            queued = s.in_waiting or 1
        chunk = s.read(min(64, queued))
        queued -= len(chunk)
        buf.extend(chunk)
        while (end := buf.find(b"\n")) >= 0:
            raw = buf[:end]
            del buf[:end + 1]
            prior, buffered = buffered, 0
            token = protocol_line(raw)
            if not re.fullmatch(r"ACK [0-9]+|OK|ERR .+|RESUME [0-9]+", token):
                continue
            # A prompt may predate the write, the token itself may not.
            if prior and raw.find(token.encode()) < prior:
                continue
            # The board can time out after sending an ACK while the host is
            # suspended. No second ACK or OK can precede our next write.
            if reply and not (reply.startswith("ACK ") and token.startswith(("RESUME ", "ERR "))):
                raise RuntimeError("conflicting ASTERPUT responses")
            reply = token
        if reply and (not queued or not chunk):
            return reply
    return None


def _put_write(s, packet):
    written = s.write(packet)
    if isinstance(written, int) and written != len(packet):
        raise RuntimeError(f"short ASTERPUT write: {written}/{len(packet)} bytes")
    s.flush()


def send_file(port, local, remote=None, chunk=None, gap=None, retries=3,
              wait=None, ack_tmo=ACK_TIMEOUT, target=None, connection=None, *,
              manifest=None, previous=None, data=None, reuse=False):
    """Push one file with stop-and-wait flow control + crc32 + resume.

    ASTERFS 3: the device answers the PUT header with a go-token "ACK <off>",
    then one "ACK <cum>" per 512-byte frame it has written. We never have a
    second frame in flight, so a slow fs_write can no longer overflow the CDC
    RX ring (the old dropped-byte/CRC-mismatch root cause). "RESUME <n>"
    mid-stream keeps <n> durable bytes in <remote>.part; we re-PUT from n.
    "ERR retry" (crc mismatch) means the .part was dropped -> restart at 0.
    """
    if data is None:
        data = Path(local).read_bytes()
    if remote is None:
        remote = "/SD:/" + os.path.basename(local)
    n = len(data)
    if not n:
        raise ValueError("empty ASTERPUT payload")
    if wait is None:
        wait = 120.0 if n > 1024 * 1024 else ACK_TIMEOUT
    crc = zlib.crc32(data) & 0xFFFFFFFF
    FRAME = 512            # must match device BUF_SZ

    attempt = 0
    resume_from = 0
    # A flaky card can wedge then recover: allow many no-progress RESUME rounds
    # (stall) but still bound them. hard_cap is the absolute send budget.
    stall = high_water = 0
    hard_cap = 20 + 4 * ((n + 65535) // 65536)
    last = ""
    with (nullcontext(connection) if connection is not None else
          open_serial(port, timeout=0.5, write_timeout=10)) as s:
        for _step in range(hard_cap):
            # RESUME and retry start another PUT. Recheck the same device
            # before each header, while keeping the original link open.
            pong = _probe(s)
            if not pong:
                raise RuntimeError(f"{port} not answering ASTERPING")
            if target is not None:
                fields = validate_device(pong, target, manifest=manifest, previous=previous)
                if reuse and not asset_reuse.supported(fields):
                    raise ValueError("asset transport changed between probes")
                if previous and fields.get("serial") != previous.get("serial"):
                    raise ValueError("device transport changed between probes")
                previous = fields
            # Give the USB CDC service time to finish its PONG before ASTERPUT.
            time.sleep(0.5)
            s.reset_input_buffer()
            _put_write(s, f"ASTERPUT {remote} {n} {crc:08x} {resume_from}\n".encode())
            pending = bytearray()
            pos = resume_from
            header = True
            while True:
                # A PUT at EOF rechecks the whole file; it may also discover
                # fewer durable bytes and ask us to send the missing tail.
                last = _token(s, wait if pos == n else ack_tmo, pending)
                if last is None:
                    raise TimeoutError(f"no ASTERPUT response at {pos}/{n}")
                if not last.startswith("ACK "):
                    break
                ack = int(last[4:])
                if ack >= n or ack > pos or (not header and ack != pos):
                    raise RuntimeError(f"invalid ASTERPUT {last} at {pos}/{n}")
                if header:
                    pos = ack
                    next_report = pos + 64 * 1024
                    header = False
                elif pos >= next_report:
                    print(f"  {pos}/{n}", file=sys.stderr, flush=True)
                    next_report = pos + 64 * 1024
                frame = data[pos:pos + FRAME]
                _put_write(s, frame)
                pos += len(frame)

            if last == "OK" and pos != n:
                raise RuntimeError(f"premature ASTERPUT OK at {pos}/{n}")
            print(f"  [{resume_from}->{pos}/{n}] -> {last[:60]}", file=sys.stderr, flush=True)
            if last == "OK":
                return "OK"
            if last.startswith("RESUME "):
                resume_from = int(last[7:])
                if resume_from > pos:
                    raise RuntimeError(f"invalid ASTERPUT {last} at {pos}/{n}")
                # Follow even a lower durable offset, but oscillating offsets
                # must not continually renew the no-progress budget.
                if resume_from > high_water:
                    high_water, stall = resume_from, 0
                else:
                    stall += 1
                if stall <= 8:
                    continue
                if header:
                    raise RetryError(f"stalled at {resume_from}: {last}")
            elif last != "ERR retry":
                return last                   # hard error
            attempt += 1
            if attempt >= retries:
                raise RetryError(f"still failing after {attempt} attempts: {last}")
            resume_from = high_water = stall = 0
    raise RetryError(f"no progress after {hard_cap} sends: {last}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("local", nargs="?")
    ap.add_argument("remote", nargs="?", default=None)
    ap.add_argument("--port", default="auto")
    ap.add_argument("--target")
    ap.add_argument("--hardware")
    ap.add_argument("--ping", action="store_true")
    ap.add_argument("--chunk", type=int, default=512,
                    help="(fixed frame size = device BUF_SZ; ignored)")
    args = ap.parse_args()
    target = (aster_board.get_hardware(args.hardware, args.target) if args.hardware
              else aster_board.get(args.target))

    if args.ping or not args.local:
        port, pong = find_port(args.port, brd=target)
        print(f"{port}: {pong}" if port
              else "no compatible ASTER file service")
        return 0 if port else 2

    port = args.port
    previous = None
    if port == "auto":
        port, pong = find_port(brd=target)
        if not port:
            print("no file service found", file=sys.stderr)
            return 2
        print(f"port {port}: {pong}")
        previous = validate_device(pong, target)
    reply = send_file(port, args.local, args.remote, chunk=args.chunk, target=target,
                      previous=previous)
    print(f"{args.remote or ''} -> {reply}")
    return 0 if reply == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
