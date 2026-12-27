"""Exercise the CLI through the first write to an in-memory serial peer."""
import contextlib
import hashlib
import io
from itertools import count
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zlib
from unittest.mock import Mock, patch

from test_service_abi import module

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import aster
import asset_reuse
import aster_board
import aster_send
import deploy
import pack_ast
import verify_ast
import windows_device

P4 = "osptek-p4-st7102"
S31 = "fakepod-s31"
S3 = "aster.esp32s3.lckfb"
INFO = ("APP info id=test.app version=0.9 slot=1 abi_compatible=1 aot=1 state=0 "
        "permissions=0x00 launch_check=0\r\nAPP command result=0\r\n")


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
            self.buffer = (f"ACK {self.size - self.remaining}\n".encode()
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
            self.size = self.remaining = int(data.split()[2])
            self.buffer = b"ACK 0\n"


class DeviceDeployment(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.replies, self.probes, self.puts, self.payload = {}, [], [], bytearray()
        self.retry = False
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        stack.enter_context(patch("time.sleep"))
        stack.enter_context(patch("serial.tools.list_ports.comports", side_effect=lambda: [
            SimpleNamespace(device=p) for p in self.replies]))
        stack.enter_context(patch.object(aster_send, "open_serial",
                                         side_effect=lambda p, **kw: Peer(self, p)))
        stack.enter_context(patch.object(aster, "tool_command", return_value=["device"]))
        stack.enter_context(patch.object(aster.subprocess, "call",
                                         side_effect=lambda cmd: windows_device.main(cmd[1:])))
        self.send_shell = deploy.shell_command
        self.shell = Mock(side_effect=["installed OK\n", "started test.app\n"])
        self.inventory = Mock(return_value=INFO)
        def answer(port, line, **kwargs):
            if line.startswith("aster app info "):
                return self.inventory(port, line, **kwargs)
            return self.shell(port, line, **kwargs)
        stack.enter_context(patch.object(deploy, "shell_command", side_effect=answer))
        self.package = self.pack()

    def pack(self, boards=(P4,), image=aot(), target="riscv", cpu="riscv", assets=()):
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
        for i, (name, data) in enumerate(assets):
            f = self.root / f"asset{i}"
            f.write_bytes(data)
            cmd += ["--asset", f"{name}={f}"]
        self.assertEqual(pack_ast.main(cmd), 0)
        return out

    def deploy(self, *options):
        return aster.main(["deploy", str(self.package), "--target", "riscv", *options])

    def no_transfer(self):
        self.assertFalse(self.puts or self.payload)
        self.shell.assert_not_called()
        self.inventory.assert_not_called()

    def asset_image(self):
        return self.pack(assets=[("res/big.bin", b"x" * 12003),
                                 ("res/small.bin", b"new")]).read_bytes()

    def test_asset_reuse_requires_opt_in_and_matching_firmware(self):
        supported = pong() + " transfer=packages drop=crc32 reuse=1"
        image = self.asset_image()
        for peer, opts in [(pong(), ["--reuse-assets"]), (supported, [])]:
            self.replies["A"] = [peer]*4
            self.shell.side_effect = ["installed OK\n"]
            self.payload.clear()
            self.assertEqual(self.deploy("--port", "A", *opts), 0)
            self.assertEqual(self.payload, image)
            self.assertIn("aster app install ", self.shell.call_args.args[1])
            self.inventory.assert_not_called()

    def test_no_reuse_source_sends_one_normal_package_only(self):
        image = self.asset_image()
        peer = pong() + " transfer=packages drop=crc32 reuse=1"
        for response in ("APP command result=-6\r\n", INFO.replace("slot=1", "slot=-1")):
            self.replies["A"] = [peer]*5
            self.inventory.reset_mock()
            self.inventory.return_value = response
            self.shell.reset_mock()
            self.shell.side_effect = ["installed OK\n"]
            self.puts.clear()
            self.payload.clear()
            self.assertEqual(self.deploy("--reuse-assets", "--port", "A"), 0)
            self.assertEqual(self.payload, image)
            self.assertEqual(len(self.puts), 1)
            self.inventory.assert_called_once()
            self.assertEqual(self.inventory.call_args.args[1], "aster app info test.app")
            self.assertEqual(self.inventory.call_args.kwargs["attempts"], 1)
            self.shell.assert_called_once()
            self.assertIn("aster app install ", self.shell.call_args.args[1])

    def test_slot_probe_accepts_descriptive_version_without_ambiguous_fields(self):
        for version in ('1.0 beta', '2 开发版', 'v' * 23):
            with self.subTest(version=version):
                line = INFO.replace("0.9", version)
                self.assertTrue(asset_reuse.has_source('test.app', line))
                self.assertFalse(asset_reuse.has_source('test.app', line.replace("slot=1", "slot=-1")))
        for version in ('1.0\nalpha', 'x' * 24, 'v2 slot=0', 'v3 id=bad', 'v4 state=0'):
            with self.subTest(version=version), self.assertRaises(RuntimeError):
                asset_reuse.has_source('test.app', INFO.replace("0.9", version))

    def test_bad_busy_or_unconfirmed_inventory_never_sends(self):
        self.asset_image()
        peer = pong() + " transfer=packages drop=crc32 reuse=1"
        for info in (INFO.replace("test.app", "test.app.child"), INFO.replace("slot=1", "slot=2"),
                     INFO.replace("state=0", "state=1"), INFO.replace("state=0", "state=2"),
                     INFO+INFO, INFO+"APP command result=-6\n", "", "APP command result=-7\n",
                     TimeoutError("lost inventory")):
            self.replies["A"] = [peer]*3
            self.inventory.side_effect = [info]
            with self.subTest(info=info), self.assertRaises((RuntimeError, TimeoutError)):
                self.deploy("--reuse-assets", "--port", "A", "--run")
            self.assertFalse(self.puts or self.payload)
            self.shell.assert_not_called()

    def test_device_change_after_inventory_stops_before_first_byte(self):
        self.asset_image()
        peer = pong() + " transfer=packages drop=crc32 reuse=1"
        self.replies["A"] = [peer]*3 + [pong(S31)]
        with self.assertRaises(ValueError):
            self.deploy("--reuse-assets", "--port", "A")
        self.inventory.assert_called_once()
        self.assertFalse(self.puts or self.payload)
        self.shell.assert_not_called()

    def test_asset_reuse_rechecks_resume_and_never_sends_on_changed_transport(self):
        self.asset_image()
        self.retry = True
        self.replies["A"] = [pong()+" transfer=packages drop=crc32 reuse=1"]*4 + [pong()]
        with self.assertRaisesRegex(ValueError, "transport changed"):
            self.deploy("--reuse-assets", "--port", "A")
        self.assertEqual(len(self.puts), 1)
        self.assertFalse(self.payload)
        self.shell.assert_not_called()

    def test_asset_reuse_preserves_original_bytes_and_runs_only_after_confirmation(self):
        image = self.asset_image()
        packet = asset_reuse.packet(image)
        self.assertNotIn(b"x" * 128, packet)
        self.assertEqual(packet[24:56], hashlib.sha256(image).digest())
        digest = hashlib.sha256(packet).hexdigest()
        remote = f"/SD:/aster/install/{digest[:24]}.ast"
        self.replies["A"] = [pong()+" transfer=packages drop=crc32 reuse=1"]*7
        self.shell.side_effect = [f"reuse {digest[:24]} ok\ninstalled OK\n", "DROP 0\n", "started test.app\n"]
        self.assertEqual(self.deploy("--reuse-assets", "--port", "A", "--run"), 0)
        self.assertEqual(self.payload, packet)
        self.assertEqual([c.args[1] for c in self.shell.call_args_list], [
            "aster app reuse " + digest, f"ASTERDROP {remote} {len(packet)} {zlib.crc32(packet):08x}",
            "aster app start test.app"])
        self.assertEqual(self.shell.call_args_list[0].kwargs['timeout'], 180)
        for call in self.shell.call_args_list:
            self.assertEqual(call.kwargs['attempts'], 1)

    def test_changed_subset_and_explicit_cache_miss_fallback(self):
        image = self.asset_image()
        for responses, expected in [(["need 0000000000000002", "ok"], [0, 2]),
                                    (["need 0000000000000003"], [0, None]),
                                    (["need 0000000000000002", "need 0000000000000001"], [0, 2, None])]:
            self.replies["A"] = [pong()+" transfer=packages drop=crc32 reuse=1"] * 20
            replies = iter(responses)
            def shell(port, command, **kwargs):
                self.assertEqual(kwargs["attempts"], 1)
                if command.startswith("ASTERDROP "):
                    return "DROP 0\n"
                self.assertEqual(kwargs["timeout"], 180)
                if command.startswith("aster app install "):
                    return "installed OK\n"
                token, status = command.split()[-1][:24], next(replies)
                return f"reuse {token} {status}\n" + ("installed OK\n" if status == "ok" else "")
            self.shell.side_effect = shell
            with patch.object(aster_send, "send_file", return_value="OK") as send:
                self.assertEqual(self.deploy("--reuse-assets", "--port", "A"), 0)
            self.assertEqual([c.kwargs['data'] for c in send.call_args_list],
                             [image if mask is None else asset_reuse.packet(image, mask) for mask in expected])

    def test_reuse_never_falls_back_on_lost_ack_or_install_rejection(self):
        image = self.asset_image()
        token = hashlib.sha256(asset_reuse.packet(image)).hexdigest()[:24]
        for reply in [TimeoutError(), "installed OK\n", f"reuse {token} ok\n", f"reuse {token} failed -13\n",
                      f"reuse {token} need 0000000000000003\ninstalled OK\n",
                      f"reuse {token} ok\nreuse {token} ok\n"]:
            self.replies["A"] = [pong()+" transfer=packages drop=crc32 reuse=1"]*6
            self.shell.side_effect = [reply, "DROP 0\n"]
            with patch.object(aster_send, "send_file", return_value="OK") as send:
                with self.assertRaises((RuntimeError, TimeoutError)):
                    self.deploy("--reuse-assets", "--port", "A", "--run")
                send.assert_called_once()

    def test_missing_echo_never_replays_a_mutation(self):
        for line in ["aster app install /SD:/test.ast", "aster app start test.app",
                     "aster app reuse abc", "ASTERDROP /SD:/test.ast 1 11111111"]:
            with self.subTest(line=line), patch("time.monotonic", side_effect=count(0, 5)):
                link = Mock()
                link.read.return_value = b"installed OK\naster:~$ "
                with self.assertRaisesRegex(RuntimeError, "timed out"):
                    self.send_shell("A", line, connection=link)
                self.assertEqual([call.args[0] for call in link.write.call_args_list],
                                 [b"\x03\n", (line + "\n").encode()])

    def test_small_package_and_cache_miss_lost_echo_never_retry_or_start(self):
        peer = pong() + " transfer=packages drop=crc32 reuse=1"
        for miss in (False, True):
            with self.subTest(miss=miss):
                self.replies["A"] = [peer]*10
                self.shell.reset_mock()
                replies = []
                if miss:
                    token = hashlib.sha256(asset_reuse.packet(self.asset_image())).hexdigest()[:24]
                    replies = [f"reuse {token} need 0000000000000003\n", "DROP 0\n"]
                self.shell.side_effect = replies + [RuntimeError("lost echo")]
                with patch.object(aster_send, "send_file", return_value="OK") as send:
                    with self.assertRaisesRegex(RuntimeError, "lost echo"):
                        self.deploy("--reuse-assets", "--port", "A", "--run")
                self.assertEqual(send.call_count, 2 if miss else 1)
                self.assertEqual(self.shell.call_count, len(replies) + 1)
                self.assertIn("aster app install ", self.shell.call_args.args[1])
                self.assertEqual(self.shell.call_args.kwargs["attempts"], 1)
                self.assertEqual(self.shell.call_args.kwargs["timeout"], 180)

    def test_reuse_cleanup_does_not_undo_a_confirmed_install(self):
        token = hashlib.sha256(asset_reuse.packet(self.asset_image())).hexdigest()[:24]
        peer = pong() + " transfer=packages drop=crc32 reuse=1"
        for failure, run in [("DROP -7\n", True), (RuntimeError("lost echo"), False),
                             (TimeoutError(), True), (OSError("disconnected"), False)]:
            with self.subTest(failure=failure), contextlib.redirect_stderr(io.StringIO()) as warning:
                self.replies["A"] = [peer]*(7 if run else 6)
                self.shell.reset_mock()
                self.shell.side_effect = [f"reuse {token} ok\ninstalled OK\n", failure, "started test.app\n"]
                args = ["--run"] if run else []
                self.assertEqual(self.deploy("--reuse-assets", "--port", "A", *args), 0)
                self.assertIn("APP installed but staged transfer cleanup incomplete", warning.getvalue())
                self.assertEqual(self.shell.call_count, 3 if run else 2)
                self.assertTrue(self.shell.call_args_list[1].args[1].startswith("ASTERDROP "))
                if run:
                    self.assertEqual(self.shell.call_args.args[1], "aster app start test.app")

    def test_reuse_rejects_board_change_before_cleanup_or_start(self):
        token = hashlib.sha256(asset_reuse.packet(self.asset_image())).hexdigest()[:24]
        peer = pong() + " transfer=packages drop=crc32 reuse=1"
        for phase in ("cleanup", "start", "start-after-drop-timeout", "transport"):
            with self.subTest(phase=phase):
                self.shell.reset_mock()
                changed = pong() if phase == "transport" else pong(S31)
                self.replies["A"] = [peer]*(5 if phase == "cleanup" else 6) + [changed, peer]
                drop = TimeoutError() if phase.endswith("timeout") else "DROP 0\n"
                self.shell.side_effect = [f"reuse {token} ok\ninstalled OK\n", drop]
                with self.assertRaisesRegex(ValueError, "start skipped|changed"):
                    self.deploy("--reuse-assets", "--port", "A", "--run")
                self.assertEqual(self.shell.call_count, 1 if phase == "cleanup" else 2)
                self.assertEqual(self.replies["A"], [peer])
        self.assertIn("APP installed but staged transfer cleanup incomplete", self.stderr.getvalue())

    def test_full_package_rechecks_console_before_install_and_start(self):
        for confirmed in (0, 1):
            for changed in [pong(S31), pong(shared=False), pong(caps="1")]:
                with self.subTest(confirmed=confirmed, changed=changed):
                    self.replies = {"A": [pong(shared=False)]*3, "C": [pong()]*(confirmed+1) + [changed]}
                    self.shell.reset_mock()
                    self.shell.side_effect = ["installed OK\n", "started test.app\n"]
                    with self.assertRaises(ValueError):
                        self.deploy("--port", "A", "--console", "C", "--run")
                    self.assertEqual(self.shell.call_count, confirmed)

    def test_asset_transport_is_canonical_and_preserves_signed_trailer(self):
        signed = bytearray(self.asset_image())
        signed[8] |= 1
        signed.extend(bytes(range(64)))
        packet = asset_reuse.packet(signed, 2)
        self.assertEqual(packet[-64:], signed[-64:])
        self.assertEqual(packet[-68:-64], b"new\0")
        self.assertIsNone(asset_reuse.packet(signed, 3))
        self.assertIsNone(asset_reuse.packet(signed[:-1]))
        self.assertIsNone(asset_reuse.packet(self.pack().read_bytes()))
        for name in ("RES/a", "res/a/b", "res/x.", "res/aux~1"):
            image = self.pack(assets=[("res/a", b"a"*1024), (name, b"b")]).read_bytes()
            self.assertIsNone(asset_reuse.packet(image))
        with self.assertRaisesRegex(ValueError, "request mask"):
            asset_reuse.packet(signed, 4)

    def test_old_capability_and_transfer_refusal_never_install_the_candidate(self):
        image = self.asset_image()
        self.replies["A"] = [pong()+" transfer=packages drop=crc32 reuse=1"] * 4
        with patch.object(aster_send, "send_file", side_effect=["ERR -1", "OK"]) as send:
            self.assertEqual(self.deploy("--reuse-assets", "--port", "A"), 0)
        self.assertEqual(send.call_args_list[1].kwargs['data'], image)
        self.assertIn("aster app install ", self.shell.call_args.args[1])

    def test_reuse_requires_full_device_admission_first(self):
        self.pack(assets=[("res/a", b"a"*4096)], boards=(S31,))
        self.replies["A"] = [pong()+" transfer=packages drop=crc32 reuse=1"]
        with self.assertRaisesRegex(ValueError, "supported_boards"):
            self.deploy("--reuse-assets", "--port", "A")
        self.no_transfer()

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
        self.replies = {"wrong": [pong(S31)], "missing": [pong(caps="1")], "ok": [pong()]*5}
        self.assertEqual(aster.main(["deploy", str(self.package), "--hardware", "osptek-p4", "--run"]), 0)
        self.assertEqual(self.probes, ["wrong", "missing"] + ["ok"]*5)
        self.assertEqual(self.payload, self.package.read_bytes())
        self.assertEqual(len(self.puts), 1)
        self.assertEqual(self.shell.call_count, 2)
        self.assertEqual(self.shell.call_args_list[0].kwargs["timeout"], 180)
        for call in self.shell.call_args_list:
            self.assertIs(call.kwargs["connection"], self.puts[0])
            self.assertEqual(call.kwargs["attempts"], 1)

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
        self.replies["A"] = [pong("new-vendor.r1")]*4
        discover = aster_send.find_port
        def replace(*a, **kw):
            self.package.write_bytes(b"replacement")
            return discover(*a, **kw)
        with patch.object(aster_send, "find_port", side_effect=replace):
            self.assertEqual(self.deploy("--port", "A"), 0)
        self.assertEqual(self.payload, original)

    def test_no_hardware_auto_filters_against_manifest(self):
        self.replies = {"not-permitted": [pong(S31)], "ok": [pong()]*4}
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

    def test_inconsistent_or_missing_ack_never_retries_or_installs(self):
        image = self.asset_image()
        size = len(asset_reuse.packet(image))
        peer = pong() + " transfer=packages drop=crc32 reuse=1"
        self.assertGreater(size, 512)
        acks = [f"ACK {pos}" for pos in range(0, size, 512)]
        for tokens in ([None], [f"ACK {size}"], [f"ACK {size+1}"], ["ACK 0", None],
                       ["ACK 0", "ACK 0"], ["ACK 0", "ACK 513"], ["ACK 0", "OK"],
                       acks + [None], acks + [f"ACK {size}"]):
            with self.subTest(tokens=tokens), patch.object(aster_send, "_token", side_effect=tokens):
                self.replies["A"] = [peer]*4
                self.puts.clear()
                self.payload.clear()
                with self.assertRaisesRegex((RuntimeError, TimeoutError), "ASTERPUT"):
                    self.deploy("--reuse-assets", "--port", "A", "--run")
                self.assertEqual(len(self.puts), 1)
                self.assertEqual(len(self.payload), min(size, (len(tokens)-1)*512))
                self.shell.assert_not_called()

    def test_resume_accepts_durable_offsets_and_complete_verdict(self):
        payload = b"x"*1200
        for offset, tokens in [(300, ["ACK 0", "RESUME 300", "ACK 300", "ACK 812", "OK"]),
                               (1200, ["ACK 0", "ACK 512", "ACK 1024", "RESUME 1200", "OK"])]:
            with self.subTest(tokens=tokens), patch.object(aster_send, "_token", side_effect=tokens):
                link = Mock()
                with patch.object(aster_send, "_probe", return_value=pong()) as probe:
                    self.assertEqual(aster_send.send_file("A", self.package, data=payload, connection=link), "OK")
                self.assertEqual(probe.call_count, 2)
                headers = [call.args[0] for call in link.write.call_args_list if call.args[0].startswith(b"ASTERPUT")]
                self.assertEqual(len(headers), 2)
                self.assertEqual(int(headers[1].split()[-1]), offset)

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
        self.replies = {"A": [pong(shared=False)]*3, "C": [pong()]*2}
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
        self.replies = {"COM3": [data]*3, "COM4": [shell]*3, "COM5": [data],
                        "COM6": [pong("aster.esp32s3.waveshare35b", target="xtensa")]}
        self.assertEqual(self.deploy_split("auto"), 0)
        self.assertEqual(self.probes.count("COM3"), 3)
        self.assertEqual(self.probes.count("COM4"), 3)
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
