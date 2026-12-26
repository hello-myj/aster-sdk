"""ABI 5 application, WASM import and package checks without a device."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import aster_board
import build
import pack_ast
import target_checks
import verify_ast
from aot_memory import encode


I32 = b"\x7f"
DOMAINS = {
    "aster_sys_call": [1, 3, 4, 6, 12, 16, 18],
    "aster_storage_call": [8],
    "aster_hw_call": [7, 15, 17],
    "aster_gfx_call": [9, 10, 14],
    "aster_media_call": [2, 5],
    "aster_net_call": [11, 13],
}
SYS = ("env", "aster_sys_call", 1)
STRLEN = ("env", "strlen", 0)


def vector(data):
    return bytes(encode(len(data))) + data


def module(*imports, args=I32 * 6, result=I32, hooks=None):
    """Wasm fixture with a nonzero domain type index and four real exports."""
    def section(kind, data):
        return bytes([kind]) + vector(data)

    def func(params, results):
        return b"\x60" + vector(params) + vector(results)

    types = (func(I32, I32), func(args, result), func(b"", I32),
             func(b"", b""), func(I32, b""))
    entries = [vector(mod.encode()) + vector(name.encode()) + bytes([0, index])
               for mod, name, index in imports]
    if hooks is None:
        hooks = {"init": 0, "start": 1, "stop": 2, "event": 3}
    exports = [vector(("aster_app_" + name).encode()) + bytes([0, i + len(entries)])
               for name, i in hooks.items()]
    return (b"\0asm\1\0\0\0" + section(1, bytes([len(types)]) + b"".join(types))
            + section(2, bytes([len(entries)]) + b"".join(entries))
            + section(3, bytes([4, 2, 3, 3, 4]))
            + section(7, bytes([len(exports)]) + b"".join(exports))
            + section(10, b"\x04" + vector(b"\0\x41\0\x0b") + vector(b"\0\x0b") * 3))


class ServiceABI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = aster_board.get("riscv")
        self.project = self.root / "app.toml"
        self.project.write_text('[app]\nid = "test.domains"\npermissions = ["pcm"]\n'
                                'sources = ["probe.c"]\n')
        self.app = build.App(self.root)
        self.app.target = self.target

    def verify(self, wasm, abi=None):
        manifest = build.make_manifest(self.app)
        if abi is not None:
            manifest["abi"] = abi
        (self.root / "manifest.json").write_text(json.dumps(manifest))
        (self.root / "app.wasm").write_bytes(wasm)
        package = self.root / "test.ast"
        with redirect_stdout(StringIO()):
            self.assertEqual(pack_ast.main(["--manifest", str(self.root / "manifest.json"),
                                            "--wasm", str(self.root / "app.wasm"),
                                            "--out", str(package)]), 0)
            return verify_ast.check(package, board="riscv")

    def test_release_contract_and_libc(self):
        self.assertEqual(aster_board.API["domains"], DOMAINS)
        self.assertEqual(aster_board.API["signatures"], dict.fromkeys(DOMAINS, "(iiiiii)i"))
        self.assertCountEqual([s for s in aster_board.API["imports"]["env"] if s.startswith("aster_")],
                              DOMAINS.keys())
        all_calls = tuple(("env", name, 1) for name in DOMAINS)
        for imports in ((), (STRLEN,), (SYS,), (STRLEN, SYS), (STRLEN, *all_calls)):
            with self.subTest(imports=imports):
                manifest = self.verify(module(*imports))
                self.assertEqual(manifest["permissions"], ["pcm"])
                self.assertEqual(manifest["abi"], {"min": "5.0", "target": "5.0.0"})

    def test_lifecycle_signatures_and_optional_hooks(self):
        required = {"init": 0, "event": 3}
        optional = ("start", "stop", "destroy", "pause", "resume")
        for mask in range(1 << len(optional)):
            hooks = {**required, **{name: 1 for i, name in enumerate(optional) if mask & (1 << i)}}
            with self.subTest(mask=mask):
                self.verify(module(SYS, hooks=hooks))
        for name in required:
            with self.subTest(missing=name), self.assertRaisesRegex(AssertionError, "missing exports"):
                self.verify(module(hooks={k: v for k, v in required.items() if k != name}))
        for name in (*required, *optional):
            wrong = 1 if name in required else 3
            with self.subTest(wrong=name), self.assertRaisesRegex(AssertionError, name + " signature"):
                self.verify(module(SYS, hooks={**required, name: wrong}))

    def test_verify_immutable_package_snapshot(self):
        self.verify(module(SYS))
        path = self.root / "test.ast"
        package = path.read_bytes()
        path.write_bytes(b"not the original package")
        with redirect_stdout(StringIO()):
            self.assertEqual(verify_ast.check(path, board="riscv", data=package)["id"],
                             "test.domains")
            with self.assertRaisesRegex(AssertionError, "magic"):
                verify_ast.check(path, board="riscv")
            with self.assertRaises(TypeError):
                verify_ast.check(path, board="riscv", data=bytearray(package))

    def test_each_route_has_one_domain_and_one_operation(self):
        services = [sid for group in aster_board.API["domains"].values() for sid in group]
        self.assertCountEqual(services, range(1, 19))
        routes = set()
        for name, op in aster_board.API["operations"].items():
            with self.subTest(name=name):
                route = op["route"]
                self.assertIn(route >> 16, services)
                self.assertEqual((route >> 8) & 255, 1)
                self.assertIn(route & 255, range(1, 32))
                self.assertNotIn(route, routes)
                routes.add(route)

    def test_reject_stale_project_and_package_even_when_minimum_and_target_agree(self):
        original = self.project.read_text()
        for minimum, target in (("4.7", "4.7.0"), ("4.7", "5.0.0"), ("5.0", "4.7.0")):
            with self.subTest(minimum=minimum, target=target):
                self.project.write_text(original + f'abi_min = "{minimum}"\nabi = "{target}"\n')
                with self.assertRaisesRegex(SystemExit, "ABI"):
                    build.App(self.root)
                with self.assertRaisesRegex(ValueError, "ABI"):
                    self.verify(module(SYS), {"min": minimum, "target": target})

    def test_stale_target_cannot_reenable_an_old_abi(self):
        target = dict(self.target, abi="4.7.0")
        self.app.abi_min, self.app.abi = "4.7", "4.7.0"
        with self.assertRaisesRegex(ValueError, "ABI"):
            target_checks.validate_app(self.app, target)
        with self.assertRaisesRegex(ValueError, "ABI"):
            target_checks.validate_device("PONG sd=1 product=aster target=riscv abi=4.7.0", target)

    def test_implicit_initializers_cannot_run_before_the_watchdog(self):
        wasm = module(SYS)
        with self.assertRaisesRegex(AssertionError, "start section"):
            verify_ast.validate_wasm(wasm + b"\x08\x01\x02", self.target)
        for func in (b"__post_instantiate", b"__wasm_call_ctors"):
            exports = vector(b"\x01" + vector(func) + b"\0\x02")
            with self.assertRaisesRegex(AssertionError, "implicit initializer"):
                verify_ast.validate_wasm(wasm + b"\x07" + exports, self.target)

    def test_abi_components_are_bytes(self):
        for invalid in ("5.256", "5.0.256", "5.0x", "5.0.0.0", "5.0000", "５.0"):
            with self.subTest(version=invalid), self.assertRaises(ValueError):
                target_checks.version(invalid)

    def test_permissions_are_checked_before_build(self):
        self.app.permissions = ["fs", "pcm", "mic", "camera"]
        target_checks.validate_app(self.app, self.target)
        for invalid in (["fs", "fs"], ["bogus"], [{}]):
            with self.subTest(permissions=invalid), self.assertRaisesRegex(ValueError, "permissions"):
                self.app.permissions = invalid
                target_checks.validate_app(self.app, self.target)

    def test_handlers_survive_pack_and_validation(self):
        self.project.write_text('[app]\nid="test.handoff"\npermissions=["fs","sd","ipc","ime"]\n'
                                'file_types=["h264","264"]\ninput_method=true\nsources=["probe.c"]\n')
        self.app = build.App(self.root)
        self.app.target = self.target
        manifest = self.verify(module(SYS))
        self.assertEqual(manifest["file_types"], ["h264", "264"])
        self.assertIs(manifest["input_method"], True)
        self.assertEqual(manifest["permissions"], ["fs", "sd", "ipc", "ime"])

    def test_handler_boundary_matches_install_policy(self):
        for value in ["nes", ["NES"], [".nes"], ["a", "a"], ["a" * 13], ["中"],
                      ["a/b"], [""], [1], list("abcdefghi")]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "file_types"):
                target_checks.validate_access({"permissions": ["fs", "sd"], "file_types": value})
        for perms in ([], ["sd"], ["fs"]):
            with self.subTest(perms=perms), self.assertRaisesRegex(ValueError, "fs and sd"):
                target_checks.validate_access({"permissions": perms, "file_types": ["nes"]})
        for flag in (1, 0, "true", None, True):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "input_method"):
                target_checks.validate_access({"input_method": flag})
        self.project.write_text('[app]\nid="test.ime"\ninput_method=true\n')
        with self.assertRaisesRegex(SystemExit, "ime"):
            build.App(self.root)

    def test_component_selection_rejects_an_unrelated_family(self):
        import components
        contract = self.root / "contract"
        contract.mkdir(exist_ok=True)
        (contract / "lock.json").write_text(json.dumps(
            {"abi": "5.0.0", "sha256": {"contract/api.json": "fixture"}}))
        with patch.object(components, "sdk_root", return_value=self.root):
            for abi, sha in (("4.7.0", "fixture"), ("5.0.0", "other")):
                (contract / "release-family.json").write_text(json.dumps(
                    {"abi": abi, "contract_api_sha256": sha}))
                with self.assertRaisesRegex(ValueError, "No published"):
                    components.family()
            (contract / "release-family.json").write_text(json.dumps(
                {"abi": "5.0.0", "contract_api_sha256": "fixture"}))
            self.assertEqual(components.family()["abi"], "5.0.0")

    def test_target_can_only_restrict_aster_imports(self):
        target = dict(self.target, supported_imports=["aster_sys_call", "aster_log"])
        verify_ast.validate_wasm(module(STRLEN, SYS), target)
        for name in ("aster_media_call", "aster_log"):
            with self.subTest(name=name), self.assertRaisesRegex(AssertionError, name):
                verify_ast.validate_wasm(module(("env", name, 1)), target)

    def test_reject_legacy_unknown_wrong_module_and_duplicate_imports(self):
        for entry in (("env", "aster_log", 1), ("env", "aster_net_io", 1),
                      ("env", "aster_dispatch", 1), ("env", "unknown_builtin", 1),
                      ("other", "aster_sys_call", 1), SYS):
            with self.subTest(entry=entry), self.assertRaisesRegex(AssertionError, entry[1]):
                self.verify(module(SYS, entry))

    def test_domain_signatures_checked_before_aot_and_in_packages(self):
        for name in DOMAINS:
            for args, ret in ((I32 * 5, I32), (I32 * 5 + b"\x7e", I32), (I32 * 6, b""),
                              (I32 * 6, b"\x7e"), (I32 * 6, I32 * 2)):
                with self.subTest(domain=name, args=args, ret=ret):
                    wasm = module(("env", name, 1), args=args, result=ret)
                    with self.assertRaisesRegex(AssertionError, name + " signature"):
                        self.verify(wasm)
                    with self.assertRaisesRegex(AssertionError, name + " signature"):
                        verify_ast.validate_wasm(wasm, self.target)
        with self.assertRaisesRegex(AssertionError, "type index"):
            self.verify(module(("env", "aster_sys_call", 5)))

    def test_build_rejects_old_import_before_running_compiler_backend(self):
        def bad_link(app, obj, path):
            path.parent.mkdir()
            path.write_bytes(module(("env", "aster_time_now_ms", 2)))

        with (patch.object(build, "BUILD_ROOT", self.root),
              patch.object(build, "build_wasm", side_effect=bad_link),
              patch.object(build, "opt_wasm"),
              patch.object(build, "build_aot") as backend,
              self.assertRaisesRegex(AssertionError, "aster_time_now_ms")):
            build.build_app(self.app, True, "riscv32")
        backend.assert_not_called()
