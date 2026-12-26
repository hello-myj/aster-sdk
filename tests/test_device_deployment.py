"""Exercise the CLI through the first write to an in-memory serial peer."""
import contextlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_service_abi import module

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import aster
import aster_board
import aster_send
import deploy
import pack_ast
import verify_ast
import windows_device

P4 = "osptek-p4-st7102"
S31 = "fakepod-s31"
S3 = "aster.esp32s3.lckfb"


def pong(board=P4, caps="3", target="riscv", shared=True):
    return (f"PONG product=aster target={target} abi=5.0 sd=1 board={board} caps={caps}"
            + (" serial=shared" if shared else ""))


def aot(arch=b"riscv32", version=6, flags=1):
    # Only the WAMR target and memory sections used by the deployment checks.
    header = bytearray(64)
    struct.pack_into("<4sIII", header, 0, b"\0aot", version, 0, 48)
    header[32] = 4
    header[39] = 128
    header[48:48 + len(arch)] = arch
    return header + struct.pack("<8I", 1, 24, 0, 1, flags, 65536, 1, 8)


class Peer:
    """Answer real ASTERPING and ASTERPUT calls without opening any hardware."""

    def __init__(self, host, name):
        self.host, self.name = host, name
        self.buffer = b""
        self.remaining = 0

    def __enter__(self): return self
    def __exit__(self, *args): pass
    def reset_input_buffer(self): self.buffer = b""
    def flush(self): pass
    @property
    def in_waiting(self): return len(self.buffer)

    def read(self, n):
        data, self.buffer = self.buffer[:n], self.buffer[n:]
        return data

    def write(self, data):
        if self.remaining:
            self.host.payload.extend(data)
            self.remaining -= len(data)
            self.buffer = (f"ACK {len(self.host.payload)}\n".encode()
                           if self.remaining else b"OK\n")
        elif data == b"ASTERPING\n":
            self.host.probes.append(self.name)
            self.buffer = (self.host.replies[self.name].pop(0) + "\n").encode()
        else:
            assert data.startswith(b"ASTERPUT "), data
            self.host.puts.append(self)
            if self.host.retry:
                self.host.retry = False
                self.buffer = b"RESUME 0\n"
                return
            self.remaining = int(data.split()[2])
            self.buffer = b"ACK 0\n"


class DeviceDeployment(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.replies, self.probes, self.puts, self.payload = {}, [], [], bytearray()
        self.retry = False
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        stack.enter_context(patch("time.sleep"))
        stack.enter_context(patch("serial.tools.list_ports.comports", side_effect=lambda: [
            SimpleNamespace(device=p) for p in self.replies]))
        stack.enter_context(patch.object(aster_send, "open_serial",
                                         side_effect=lambda p, **kw: Peer(self, p)))
        stack.enter_context(patch.object(aster, "tool_command", return_value=["device"]))
        stack.enter_context(patch.object(aster.subprocess, "call",
                                         side_effect=lambda cmd: windows_device.main(cmd[1:])))
        self.shell = stack.enter_context(patch.object(deploy, "shell_command", side_effect=[
            "installed OK\n", "started test.app\n"]))
        self.package = self.pack()

    def pack(self, boards=(P4,), image=aot(), target="riscv", cpu="riscv"):
        m = {"id": "test.app", "product": "aster", "version": "1.0", "name": "Test",
             "target_id": cpu, "abi": {"min": "5.0", "target": "5.0.0"},
             "requires": ["display", "touch"], "supported_boards": list(boards),
             "memory": {"initial": 65536, "stack": 8192}}
        manifest, wasm, code = [self.root / x for x in ("manifest.json", "app.wasm", "app.aot")]
        manifest.write_text(json.dumps(m))
        wasm.write_bytes(module())
        out = self.root / "dist/riscv/osptek-p4/test.app.ast"
        cmd = ["--manifest", str(manifest), "--wasm", str(wasm), "-o", str(out)]
        if image is not None:
            code.write_bytes(image)
            cmd += ["--aot", str(code), "--aot-target", target]
        self.assertEqual(pack_ast.main(cmd), 0)
        return out

    def deploy(self, *options):
        return aster.main(["deploy", str(self.package), "--target", "riscv", *options])

    def no_transfer(self):
        self.assertFalse(self.puts or self.payload)
        self.shell.assert_not_called()

    def test_run_hardware_reaches_final_probe_even_for_generic_package(self):
        self.pack(boards=())
        (self.root / "app.toml").write_text('[app]\nid="test.app"\n')
        for index in range(3):
            with self.subTest(index=index):
                self.replies["MOCK"] = [pong()] * index + [pong(S31)]
                with self.assertRaisesRegex(ValueError, "board"):
                    aster.main(["run", str(self.root), "--no-build", "--hardware",
                                "osptek-p4", "--port", "MOCK"])
                self.no_transfer()

    def test_explicit_port_never_falls_back_to_another_device(self):
        self.replies = {"wrong": [pong(S31)], "valid": [pong()]*3}
        with self.assertRaisesRegex(ValueError, "supported_boards"):
            self.deploy("--port", "wrong")
        self.assertEqual(self.probes, ["wrong"])
        self.no_transfer()

    def test_auto_skips_incompatible_devices_and_reuses_the_verified_connection(self):
        self.replies = {"wrong": [pong(S31)], "missing": [pong(caps="1")], "ok": [pong()]*3}
        self.assertEqual(aster.main(["deploy", str(self.package), "--hardware", "osptek-p4", "--run"]), 0)
        self.assertEqual(self.probes, ["wrong", "missing", "ok", "ok", "ok"])
        self.assertEqual(self.payload, self.package.read_bytes())
        self.assertEqual(len(self.puts), 1)
        self.assertEqual(self.shell.call_count, 2)
        for call in self.shell.call_args_list:
            self.assertIs(call.kwargs["connection"], self.puts[0])

    def test_auto_ambiguous_and_conflicting_hardware(self):
        self.replies = {"A": [pong()], "B": [pong()]}
        with self.assertRaisesRegex(ValueError, "multiple.*--port"):
            self.deploy("--hardware", "osptek-p4")
        with self.assertRaisesRegex(SystemExit, "requires --target"):
            aster.main(["deploy", str(self.package), "--hardware", "osptek-p4", "--target", "xtensa"])
        with self.assertRaisesRegex(ValueError, "supported_boards"):
            self.deploy("--hardware", "fakepod-s31")
        self.assertEqual(self.probes, ["A", "B"])
        self.no_transfer()

    def test_repeat_probes_reject_changed_identity_invalid_or_missing_fields(self):
        self.pack(boards=(P4, S31))
        good = pong()
        for invalid in [pong(S31), pong(caps="1"), pong(caps="-1"), pong(caps="f"*17),
                        pong(target="xtensa"), pong(shared=False), good.replace("sd=1", "sd=0"),
                        good.replace("abi=5.0", "abi=5.1"), good.replace("caps=3", ""),
                        good.replace("board="+P4, ""), good+" board="+P4]:
            for index in range(3):
                if not index and invalid in (pong(S31), pong(shared=False), good.replace("abi=5.0", "abi=5.1")):
                    continue
                with self.subTest(pong=invalid, index=index):
                    self.replies["A"] = [good] * index + [invalid]
                    with self.assertRaises(ValueError):
                        self.deploy("--port", "A")
                    self.no_transfer()

    def test_unknown_board_and_snapshot_survive_package_replacement(self):
        self.pack(boards=())
        original = self.package.read_bytes()
        self.replies["A"] = [pong("new-vendor.r1")]*3
        discover = aster_send.find_port
        def replace(*a, **kw):
            self.package.write_bytes(b"replacement")
            return discover(*a, **kw)
        with patch.object(aster_send, "find_port", side_effect=replace):
            self.assertEqual(self.deploy("--port", "A"), 0)
        self.assertEqual(self.payload, original)

    def test_no_hardware_auto_filters_against_manifest(self):
        self.replies = {"not-permitted": [pong(S31)], "ok": [pong()]*3}
        # Linux target defaults normally name the console and a device glob.
        with patch.dict("os.environ", {"ASTER_CONSOLE": "", "ASTER_CDC": ""}):
            self.assertEqual(self.deploy(), 0)
        self.assertEqual([device.name for device in self.puts], ["ok"])

    def test_probe_push_and_run_flags(self):
        self.replies["A"] = [pong(S31)]
        with self.assertRaisesRegex(ValueError, "board"):
            windows_device.main(["probe", "--hardware", "osptek-p4", "--port", "A"])
        self.replies["A"] = [pong(), pong(S31)]
        with self.assertRaisesRegex(ValueError, "changed"):
            windows_device.main(["push", str(self.package), "--target", "riscv", "--port", "A"])
        with self.assertRaises(SystemExit):
            aster.main(["run", "--no-aot", "--target", "riscv", "--port", "A"])
        self.no_transfer()

    def test_resume_rechecks_board_before_next_header(self):
        self.pack(boards=())
        self.retry = True
        self.replies["A"] = [pong()]*3 + [pong(S31)]
        with self.assertRaisesRegex(ValueError, "changed"):
            self.deploy("--port", "A")
        self.assertEqual(len(self.puts), 1)
        self.assertFalse(self.payload)
        self.shell.assert_not_called()

    def test_shared_data_cannot_drive_a_different_console(self):
        self.replies["A"] = [pong()]
        with self.assertRaisesRegex(ValueError, "same --port"):
            self.deploy("--port", "A", "--console", "B")
        self.assertEqual(self.probes, ["A"])
        self.no_transfer()

    def test_separate_console_is_checked_before_transfer(self):
        self.replies = {"A": [pong(shared=False)]*3, "C": [pong(S31)]}
        with self.assertRaisesRegex(ValueError, "board"):
            self.deploy("--port", "A", "--console", "C")
        self.no_transfer()
        self.replies = {"A": [pong(shared=False)]*3, "C": [pong()]}
        self.assertEqual(self.deploy("--port", "A", "--console", "C"), 0)
        self.assertEqual(self.shell.call_args.kwargs["connection"].name, "C")
        self.assertEqual(self.puts[0].name, "A")

    def deploy_split(self, console):
        self.pack(boards=(S3,), image=aot(b"xtensa"), target="xtensa-esp32s3", cpu="xtensa")
        with patch.object(deploy.sys, "platform", "win32"):
            return aster.main(["deploy", str(self.package), "--hardware", "lckfb-s3",
                               "--port", "COM3", "--console", console])

    def test_file_only_endpoint_cannot_be_an_explicit_console(self):
        data = pong(S3, target="xtensa", shared=False)
        self.replies = {"COM3": [data]*3, "COM4": [data]}
        with self.assertRaisesRegex(ValueError, "serial=shared"):
            self.deploy_split("COM4")
        self.no_transfer()

    def test_windows_split_auto_selects_the_only_matching_shell(self):
        data = pong(S3, target="xtensa", shared=False)
        shell = pong(S3, target="xtensa")
        self.replies = {"COM3": [data]*3, "COM4": [shell]*2, "COM5": [data],
                        "COM6": [pong("aster.esp32s3.waveshare35b", target="xtensa")]}
        self.assertEqual(self.deploy_split("auto"), 0)
        self.assertEqual(self.probes.count("COM3"), 3)
        self.assertEqual(self.probes.count("COM4"), 2)
        self.assertEqual(self.shell.call_args.kwargs["connection"].name, "COM4")
        self.assertEqual(self.puts[0].name, "COM3")

    def test_windows_split_requires_unique_shell_and_rechecks_after_reopen(self):
        data = pong(S3, target="xtensa", shared=False)
        shell = pong(S3, target="xtensa")
        for consoles in ({"COM4": [data]}, {"COM4": [shell], "COM5": [shell]},
                         {"COM4": [shell, data]}, {"COM4": [shell, pong(S3, caps="0", target="xtensa")]}):
            with self.subTest(consoles=consoles):
                self.replies = {"COM3": [data]*3, **consoles}
                with self.assertRaisesRegex(ValueError, "--console|serial=shared|capabilities"):
                    self.deploy_split("auto")
                self.no_transfer()

    def test_aot_required_only_for_deployment(self):
        self.pack(image=None)
        verify_ast.check(self.package, board="riscv")
        with self.assertRaisesRegex(ValueError, "requires AOT"):
            self.deploy("--port", "A")
        for image in [aot(b"xtensa"), aot(version=5), aot(flags=0), aot()[:64]]:
            with self.subTest(header=image[:8]):
                self.pack(image=image)
                with self.assertRaisesRegex(ValueError, "AOT"):
                    self.deploy("--port", "A")
        self.pack(target="xtensa-esp32s3")
        with self.assertRaisesRegex(ValueError, "aot target"):
            self.deploy("--port", "A")
        self.assertFalse(self.probes)
        self.no_transfer()


if __name__ == "__main__":
    unittest.main()
