#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build and verify the P4C5 service probes through Aster SDK 5.0."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
OUT = SDK / "build" / "services"
CASES = ("core", "mono", "stereo", "deny", "spin", "trap", "policy")
sys.path.insert(0, str(SDK / "tools"))
import aot_memory
import build
import verify_ast


def project(name):
    if name == "policy":
        return str(HERE / "permissions")
    path = OUT / "projects" / name
    path.mkdir(parents=True, exist_ok=True)
    source = Path(os.path.relpath(HERE / "probe.c", path)).as_posix()
    permissions = [] if name == "deny" else ["pcm"]
    config = f"""[app]
id = "aster.svc.{name}"
name = "Service {name}"
version = "0.1.0"
abi = "5.0.0"
abi_min = "5.0"
category = "system"
supported_boards = ["osptek-p4-st7102"]
permissions = {json.dumps(permissions)}
sources = ["{source}"]
initial_memory = 131072
max_memory = {131072 if name == "core" else 524288}
stack = 16384

[build]
defines = ['PROBE_{name.upper()}', 'PROBE_NAME="{name}"']
"""
    (path / "app.toml").write_text(config, encoding="utf-8")
    return str(path)


def verify_probe(name):
    app_id = "aster.svc." + name
    work = OUT / "build" / "riscv" / app_id
    package = OUT / "dist" / "riscv" / (app_id + ".ast")
    public = work / "signer-public.pem"
    manifest = verify_ast.check(package, pub_pem=public if public.exists() else None, board="riscv")
    assert manifest["id"] == app_id
    assert manifest["abi"] == {"min": "5.0", "target": "5.0.0"}
    assert manifest["supported_boards"] == ["osptek-p4-st7102"]
    assert manifest["memory"]["initial"] == 131072
    assert manifest["memory"]["max"] == (131072 if name == "core" else 524288)
    assert manifest.get("permissions", []) == {"deny": [], "policy": ["fs", "pcm"]}.get(name, ["pcm"])
    data = package.read_bytes()
    wo, wl, ao, al, target = struct.unpack_from("<5I", data, 20)
    assert al > 0 and target == verify_ast.expected_aot_id("riscv")
    wasm, aot = data[wo:wo+wl], data[ao:ao+al]
    assert wasm == (work / "app.wasm").read_bytes()
    assert aot == (work / "app.aot").read_bytes()
    aot_memory.require_interruptible_unshared(work / "app.aot")
    imports, exports = verify_ast.wasm_io_symbols(wasm)
    assert ("__aster_event_slot" in exports) == (name == "core")
    domains = {"aster_sys_call", "aster_media_call"}
    if name == "core":
        domains.update(("aster_hw_call", "aster_gfx_call", "aster_net_call", "aster_storage_call"))
    elif name == "policy":
        domains.update(("aster_hw_call", "aster_storage_call"))
    assert sorted(imports) == sorted(("env", symbol, 0) for symbol in domains), imports
    assert all(symbol.encode() in aot for symbol in domains)
    print(f"OK {app_id} RV32 AOT v6 imports={','.join(sorted(domains))} "
          f"sha256={hashlib.sha256(data).hexdigest()}")


def main():
    if not __debug__:
        raise SystemExit("verification requires Python without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=CASES, help="repeat or omit for all")
    parser.add_argument("--verify", action="store_true", help="verify existing build outputs")
    args = parser.parse_args()
    names = args.case or CASES
    if not args.verify:
        os.environ["ASTER_WORKSPACE"] = str(OUT)
        if build.main(["--target", "riscv", "--aot", *map(project, names)]):
            raise SystemExit("probe build failed")
    for name in names:
        verify_probe(name)


if __name__ == "__main__":
    main()
