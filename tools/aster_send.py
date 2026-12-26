#!/usr/bin/env python3
"""aster_send — ship a file to SD over the shared shell UART or legacy USB-CDC.

Protocol (device: firmware/services/aster_file_svc.c):
    ASTERPUT <abs-path> <len> <crc32-hex>\n  + raw bytes (only after ACK)
    -> "OK" | "ERR <code>\r\n"
Small chunk + inter-chunk pacing because raw CDC has no flow control; the
device verifies length + crc32, so any glitch fails fast (send_file raises
RetryError -> caller resends the whole file).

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
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw.decode(errors="replace"))
    # Shell may redraw a prompt before a service response; logs are never tokens.
    text = text.rsplit("aster:~$", 1)[-1].strip()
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


def _token(s, tmo):
    """Read a protocol line without reconfiguring a live Windows CDC port."""
    deadline = time.monotonic() + tmo
    buf = b""
    while time.monotonic() < deadline:
        # Keep the port configuration fixed, but return short ACK lines
        # immediately rather than waiting 0.5 s to fill a 64-byte read.
        buf += s.read(min(64, s.in_waiting) or 1)
        while b"\n" in buf:
            raw, buf = buf.split(b"\n", 1)
            token = protocol_line(raw)
            if re.fullmatch(r"ACK [0-9]+|OK|ERR .+|RESUME [0-9]+", token):
                return token
    return None


def send_file(port, local, remote=None, chunk=None, gap=None, retries=3,
              wait=None, ack_tmo=30, target=None, connection=None, *,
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
    if wait is None:
        wait = 120.0 if n > 1024 * 1024 else 15.0
    crc = zlib.crc32(data) & 0xFFFFFFFF
    FRAME = 512            # must match device BUF_SZ

    attempt = 0
    resume_from = 0
    # A flaky card can wedge then recover: allow many no-progress RESUME rounds
    # (stall) but still bound them. hard_cap is the absolute send budget.
    stall = 0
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
            s.write(f"ASTERPUT {remote} {n} {crc:08x} {resume_from}\n".encode())
            s.flush()

            tok = _token(s, ack_tmo)          # go-token (or early verdict)
            if tok is None:
                raise TimeoutError("no ACK to ASTERPUT header")
            if tok == "OK":                   # .part already complete+valid
                return "OK"
            m = re.match(r"RESUME (\d+)", tok)
            if m:
                # .part complete (or clamped) but the device's verify-read
                # glitched: keep offset, re-PUT now so it retries the crc.
                resume_from = min(int(m.group(1)), n)
                stall += 1
                if stall > 8:
                    raise RetryError(f"stalled at {resume_from}: {tok}")
                continue
            if tok == "ERR retry":
                attempt += 1
                stall = 0
                resume_from = 0
                if attempt >= retries:
                    raise RetryError(f"still failing after {retries} restarts")
                continue
            if not tok.startswith("ACK "):
                return tok                    # hard error: report to caller

            pos = int(tok[4:])                # device-truth start offset
            if pos >= n:
                raise RuntimeError(f"invalid ASTERPUT ACK {pos} for {n} bytes")
            next_report = pos + 64 * 1024
            while pos < n:
                s.write(data[pos:min(pos + FRAME, n)])
                s.flush()
                pos = min(pos + FRAME, n)
                if pos < n:
                    tok = _token(s, ack_tmo)
                    if tok is None:
                        raise TimeoutError(f"no ASTERPUT ACK at {pos}/{n}")
                    if tok.startswith("ACK "):
                        # Only RESUME can change the offset between frames.
                        if int(tok[4:]) != pos:
                            raise RuntimeError(f"invalid ASTERPUT {tok}, expected ACK {pos}")
                        if pos >= next_report:
                            print(f"  {pos}/{n}", file=sys.stderr, flush=True)
                            next_report = pos + 64 * 1024
                        continue
                    if tok == "OK":
                        raise RuntimeError(f"premature ASTERPUT OK at {pos}/{n}")
                    status = tok              # RESUME / ERR after a frame
                    break
                status = _token(s, wait)      # final verdict after last frame
                if status is None:
                    raise TimeoutError(f"no ASTERPUT verdict after {n} bytes")
                if status.startswith("ACK "):
                    raise RuntimeError(f"invalid ASTERPUT {status} instead of final verdict")
                break

            print(f"  [{resume_from}->{pos if status != 'OK' else n}/{n}] "
                  f"-> {status[:60]}", file=sys.stderr, flush=True)
            last = status
            if last == "OK":
                return "OK"
            m = re.match(r"RESUME (\d+)", last)
            if m:
                new_off = int(m.group(1))
                if new_off > resume_from:     # progress: keep resuming
                    resume_from = new_off
                    stall = 0
                    continue
                stall += 1                    # wedged: stay, let the card
                if stall > 8:                 # recover (flaky FAT bursts)
                    attempt += 1
                    stall = 0
                    resume_from = 0
                continue
            elif last == "ERR retry":         # crc: device dropped .part
                attempt += 1
                stall = 0
                resume_from = 0
            else:
                return last                   # hard error
            if attempt >= retries:
                raise RetryError(f"still failing after {retries} restarts: {last}")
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
