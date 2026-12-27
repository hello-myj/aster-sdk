#!/usr/bin/env python3
"""Verify device identity, transfer and install an APP; never builds/flashes firmware."""
import argparse
from contextlib import ExitStack, nullcontext
import hashlib
import re
import struct
import sys
import time
import zlib
from pathlib import Path

import aster_board
import asset_reuse
from target_checks import validate_device
from verify_ast import check


def device_package(path, pubkey, target):
    """Verify the SDK package and keep a stable payload across device discovery."""
    data = path.read_bytes()
    try:
        manifest = check(path, pubkey, target["id"], data=data)
    except (AssertionError, struct.error) as error:
        raise ValueError(f"invalid device package: {error}") from error
    offset, size = struct.unpack_from("<II", data, 28)
    aot = memoryview(data)[offset:offset + size]
    if not size:
        raise ValueError("device deployment requires AOT; rebuild with --aot")
    # Both shipping WAMR v6 backends use a 48-byte target-info section.
    # Check its architecture as well as the ASTP target tag checked above.
    if (size < 64 or struct.unpack_from("<4sIII", aot) != (b"\0aot", 6, 0, 48)
            or bytes(aot[48:64]).split(b"\0", 1)[0] != target["aot_target"].encode()):
        raise ValueError("invalid AOT format or CPU for selected target")
    if target.get("aot_profile") == "rv32-ilp32f-interruptible":
        # Match the runtime's shared or interruptible-private memory profiles.
        if size < 96 or not aot[32] & 4:
            raise ValueError("RV32 AOT requires an interruptible memory profile")
        kind, length, imports, memories, flags, unit, initial, maximum = struct.unpack_from("<8I", aot, 64)
        if (kind != 1 or not 24 <= length <= size - 72 or imports or memories != 1
                or not (flags == 3 or (flags == 1 and aot[39] & 0x80))
                or initial > maximum or not 0 < unit * maximum <= 0xffffffff):
            raise ValueError("RV32 AOT requires an interruptible memory profile")
    boards = manifest.get("supported_boards")
    if boards and target.get("board_id") and target["board_id"] not in boards:
        raise ValueError("package supported_boards excludes selected hardware")
    return manifest, data


def shell_command(port, command, timeout=45, connection=None, *, attempts=None):
    from aster_send import open_serial
    # Only read-only port discovery may be replayed after a lost echo.
    attempts = (attempts or 3) if command == "aster sys info" else 1
    with (nullcontext(connection) if connection is not None else
          open_serial(port, timeout=0.2, write_timeout=5)) as connection:
        for attempt in range(attempts):
            connection.write(b"\x03\n")
            time.sleep(0.2)
            connection.reset_input_buffer()
            connection.write((command + "\n").encode())
            connection.flush()
            output = bytearray()
            deadline = time.monotonic() + timeout / attempts
            while time.monotonic() < deadline:
                output.extend(connection.read(4096))
                reply = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", output.decode(errors="replace"))
                echo = reply.find(command)
                if echo >= 0 and "aster:~$" in reply[echo + len(command):]:
                    return reply
            if attempt + 1 < attempts:
                time.sleep(1)
    raise RuntimeError("device shell timed out waiting for command echo: " + command)


def installation_error(response):
    """Keep the actual command error and installer stage, never unrelated logs."""
    failures = re.findall(r"(?m)^\s*install failed:\s*([^\r\n]+)", response)
    details = re.findall(r"(?m)^.*install: stage=[^\r\n]+", response)
    if failures:
        reason = "APP installation failed: " + failures[-1].strip()
    else:
        reason = "device did not confirm installation (missing installed OK acknowledgement)"
    if details:
        reason += "\n" + "\n".join(line.strip() for line in details[-3:])
    if failures and re.match(r"-7(?:\s|$)", failures[-1]):
        reason += "\nCheck SD mounting, free space and write access; retry installation after correcting storage."
    if failures and re.match(r"-5(?:\s|$)", failures[-1]):
        reason += "\nReturn to the launcher and stop any running or paused APP before installing."
    return reason


def try_reuse(image, send, command, *, app_id, run=False):
    """Retry once with the requested literals. Never retry an ambiguous commit."""
    mask = sent = 0
    for attempt in range(2):
        payload = asset_reuse.packet(image, mask)
        if not payload or sent + len(payload) >= len(image):
            return None
        if not attempt:
            info = command(f"aster app info {app_id}", reuse=True, timeout=15)
            if not asset_reuse.has_source(app_id, info):
                return None
        sent += len(payload)
        digest = hashlib.sha256(payload).hexdigest()
        token = digest[:24]
        remote = f"/SD:/aster/install/{token}.ast"
        if send(remote, payload, True) != "OK":
            # No install command was sent. The normal path re-probes before PUT.
            return None
        reply = command(f"aster app reuse {digest}", reuse=True)
        results = re.findall(rf"(?m)^reuse {token} (ok|need [0-9a-f]{{16}}|failed -?[0-9]+)\r?$", reply)
        if len(results) != 1:
            raise RuntimeError("unconfirmed asset installation; check the device before retrying")
        result = results[0]
        installed = bool(re.search(r"(?m)^\s*installed OK\s*$", reply))
        if (result == "ok") != installed:
            raise RuntimeError("inconsistent asset installation acknowledgement")
        try:
            cleanup = command(f"ASTERDROP {remote} {len(payload)} {zlib.crc32(payload):08x}", reuse=True)
        except (ValueError, RuntimeError, OSError) as error:
            if result != "ok":
                raise
            print(f"warning: APP installed but staged transfer cleanup incomplete: {error}", file=sys.stderr)
            if run and isinstance(error, ValueError):
                # A changed endpoint must not become eligible again on the next probe.
                raise ValueError("APP installed, start skipped after identity check failed") from error
        else:
            if not re.search(r"(?m)^DROP 0\r?$", cleanup):
                status = "APP installed but " if result == "ok" else ""
                print(f"warning: {status}staged transfer cleanup incomplete", file=sys.stderr)
        if result == "ok":
            print(f"asset reuse: installed {len(image)} bytes from {sent} transferred bytes")
            return reply
        if result.startswith("failed"):
            raise RuntimeError("asset installation " + result)
        mask = int(result.split()[1], 16)
        if not mask or attempt:
            return None
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--target")
    parser.add_argument("--hardware", help="require this connected hardware model")
    parser.add_argument("--port", default="auto")
    parser.add_argument("--console")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--reuse-assets", action="store_true",
                        help="use matching installed assets on supported P4 devices")
    parser.add_argument("--pubkey", type=Path)
    args = parser.parse_args(argv)
    target = (aster_board.get_hardware(args.hardware, args.target) if args.hardware
              else aster_board.get(args.target))
    manifest, image = device_package(args.package, args.pubkey, target)
    import aster_send
    port, pong = aster_send.find_port(args.port, brd=target, manifest=manifest)
    if not port:
        raise RuntimeError("no device answered the deployment probe")
    selected = validate_device(pong, target, manifest=manifest)
    remote = target["deployment"]["package_dir"] + "/" + manifest["id"] + ".ast"
    shared = selected.get("serial") == "shared"
    console = args.console
    if console in (None, "auto"):
        if shared:
            console = port
        elif sys.platform == "win32":
            # Zephyr's file-only CDC endpoint has no shell. Board defaults
            # such as /dev/ttyUSB0 do not identify a Windows COM port.
            console, _ = aster_send.find_port(brd=target, manifest=manifest, console_for=(port, selected))
        else:
            console = target["console"]
    if shared and console != port:
        raise ValueError("shared transport requires the same --port and --console")
    if not shared and (not console or console == port):
        raise ValueError("separate file service requires a matching --console")
    with ExitStack() as stack:
        def probe(name, link):
            fields = validate_device(aster_send._probe(link) or "", target,
                                     manifest=manifest, previous=selected)
            if name == port and fields.get("serial") != selected.get("serial"):
                raise ValueError("device transport changed between probes")
            if name == console and fields.get("serial") != "shared":
                raise ValueError("--console must report serial=shared")
            return fields

        def connect(name):
            link = stack.enter_context(aster_send.open_serial(name, timeout=0.2, write_timeout=10))
            probe(name, link)
            return link

        data_link = connect(port)
        connection = data_link if shared else connect(console)

        def send(path, data, reuse=False):
            return aster_send.send_file(port, args.package, path, target=target, connection=data_link,
                                        manifest=manifest, previous=selected, data=data,
                                        **({"reuse": True} if reuse else {}))

        def command(line, *, reuse=False, timeout=180):
            fields = probe(console, connection)
            if reuse and not asset_reuse.supported(fields):
                raise ValueError("asset transport changed between probes")
            return shell_command(console, line, timeout=timeout, connection=connection, attempts=1)

        response = None
        if args.reuse_assets and asset_reuse.supported(selected):
            response = try_reuse(image, send, command, app_id=manifest["id"], run=args.run)
        reused = response is not None
        if not reused:
            reply = send(remote, image)
            if reply != "OK":
                raise RuntimeError("package transfer failed: " + str(reply))
            response = command("aster app install " + remote)
        print(response)
        # Background services may report failures during a successful install.
        # Match the shell command's acknowledgement, not unrelated log wording.
        if not re.search(r"(?m)^\s*installed OK\s*$", response):
            raise RuntimeError(installation_error(response))
        if args.run:
            response = command("aster app start " + manifest["id"], timeout=45, reuse=reused)
            print(response)
            # Recoverable driver diagnostics may contain "Error" even when the
            # shell confirms startup. Require the command result, not log wording.
            if not re.search(r"(?m)^\s*started " + re.escape(manifest["id"]) + r"\s*$", response):
                raise RuntimeError("device could not start the application")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError) as error:
        sys.exit(str(error))
