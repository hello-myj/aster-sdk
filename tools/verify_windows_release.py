"""Verify the portable Windows SDK without external build tooling."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from aot_memory import require_interruptible_unshared
from check_docs import check as check_docs
from release_identity import identity


def bundled_env():
    # Isolate validation from another SDK, compiler or WSL override.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("ASTER_")}
    if os.name == "nt":
        system = Path(env.get("SystemRoot", r"C:\Windows"))
        env["PATH"] = os.pathsep.join(map(str, (system / "System32", system)))
    return env


def verify(directory):
    check_docs(directory)
    env = bundled_env()
    expected = identity()
    for line in (directory / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        path = (directory / name).resolve()
        if not path.is_relative_to(directory) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Packaged file checksum mismatch: " + name)
    for name in ("aster", "aster-toolchain", "aster-device"):
        output = subprocess.check_output(
            [str(directory / (name + ".exe")), "--version-json"], text=True, env=env)
        actual = json.loads(output)
        if any(actual.get(key) != value for key, value in expected.items()):
            raise RuntimeError(f"{name}: packaged identity differs from current SDK")
    runtime_probe = (
        "import serial, esptool; "
        "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey; "
        'key=Ed25519PrivateKey.generate(); key.public_key().verify(key.sign(b"release"), b"release")'
    )
    subprocess.run(
        [str(directory / "runtime/python.exe"), "-c", runtime_probe], check=True, env=env)
    cli = str(directory / "aster.exe")
    device_cli = str(directory / "aster-device.exe")
    subprocess.run([cli, "install"], check=True, env=env)

    metadata = json.loads((directory / "release.json").read_text(encoding="utf-8"))
    boards = metadata.get("boards") or [metadata.get("board", "xtensa")]
    profiles = json.loads((directory / "toolchain-profile.json").read_text(encoding="utf-8"))
    formats = {board: record["aot_format"]
               for record in profiles["profiles"].values() for board in record["boards"]}
    with tempfile.TemporaryDirectory(prefix="aster release ") as temporary:
        for board in boards:
            target = json.loads((directory / "targets" / (board + ".json")).read_text(encoding="utf-8"))
            for tool, flags in ((cli, ["--aot"]), (device_cli, [])):
                project = Path(temporary) / (board + "-" + Path(tool).stem)
                subprocess.run(
                    [cli, "init", str(project), "--template", "hello", "--id", "test.release.hello",
                     "--target", board], check=True, env=env)
                subprocess.run(
                    [tool, "build", str(project), "--target", board, *flags], check=True, env=env)
                package = project / "dist" / board / "test.release.hello.ast"
                subprocess.run([cli, "verify", str(package), "--target", board], check=True, env=env)
                image = project / "build" / board / "test.release.hello/app.aot"
                aot = image.read_bytes()
                if aot[:4] != b"\0aot" or int.from_bytes(aot[4:8], "little") != formats[board]:
                    raise RuntimeError("AOT format differs from board profile: " + board)
                if target.get("aot_profile") == "rv32-ilp32f-interruptible":
                    require_interruptible_unshared(image)
    print("PASS: packaged native AOT build and verification succeeded for " + ", ".join(boards))


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
