# SPDX-License-Identifier: MIT
"""Build Aster's optional, freestanding H.264 library. Never fetch media."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import urllib.request

HERE = Path(__file__).resolve().parent
REV = "42bcb5d753ad86d84903354bf3c68423c28adb7b"
URL = f"https://raw.githubusercontent.com/oneam/h264bsd/{REV}/"
# Only the codec compilation units and their headers are listed. The
# upstream test streams, samples and unused SEI parser are excluded.
FILES = {name: digest for digest, name in
         (line.split() for line in (HERE / "h264bsd.sha256").read_text().splitlines())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--download", action="store_true", help="fetch missing h264bsd files via HTTPS")
    args = parser.parse_args()
    out = args.output.resolve()
    cache = out / "h264bsd"
    includes = out / "include"
    for folder in (cache / "src", includes):
        folder.mkdir(parents=True, exist_ok=True)
    # Only freshly verified files may be visible on the codec include path.
    with TemporaryDirectory(dir=out, prefix="verified-") as tmp:
        build(out, cache, includes, Path(tmp), args.download)


def build(out, cache, includes, source, download):

    def check(name):
        path = cache / name
        if not path.is_file() and download:
            for attempt in range(5):
                try:
                    with urllib.request.urlopen(URL + name, timeout=30) as response:
                        data = response.read(128 * 1024)
                    break
                except OSError:
                    if attempt == 4:
                        raise
                    time.sleep(attempt + 1)
        elif path.is_file():
            data = path.read_bytes()
        else:
            raise SystemExit(f"missing {path}, pass --download or populate the source cache")
        if hashlib.sha256(data).hexdigest() != FILES[name]:
            raise SystemExit(f"h264bsd checksum mismatch: {name}")
        if not path.exists():
            path.write_bytes(data)
        (source / path.name).write_bytes(data)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check, FILES))

    # The SDK has no WASI libc. Redirect only the codec's allocations.
    (source / "stdlib.h").write_text("""#include <stddef.h>
void *aster_h264_alloc(size_t);
void aster_h264_free(void *);
#define malloc aster_h264_alloc
#define free aster_h264_free
""")
    (source / "memory.h").write_text('#include "aster_libc.h"\n')
    tools = Path(os.environ["ASTER_WASI_SDK"]) / "bin"
    suffix = ".exe" if os.name == "nt" else ""

    def compile_c(path):
        obj = source / (path.stem + ".o")
        subprocess.run([
            tools / ("clang" + suffix), "--target=wasm32-unknown-unknown", "-O3",
            "-ffreestanding", "-fvisibility=hidden", "-ffunction-sections", "-fdata-sections",
            "-fno-strict-aliasing", "-fwrapv", "-DNDEBUG", "-I", source, "-I", HERE.parent / "aster",
            "-I", HERE.parents[1] / "include", "-c", path, "-o", obj,
        ], check=True)
        return obj

    paths = [source / Path(name).name for name in FILES if name.endswith(".c")]
    paths.extend([HERE / "aster_h264.c", HERE / "aster_video.c"])
    with ThreadPoolExecutor(max_workers=6) as pool:
        objs = list(pool.map(compile_c, paths))
    tmp = source / "libaster_video.tmp"
    subprocess.run([tools / ("llvm-ar" + suffix), "rcs", tmp, *objs], check=True)
    tmp.replace(out / "libaster_video.a")
    shutil.copyfile(HERE / "aster_video.h", includes / "aster_video.h")
    print(f"h264bsd {REV}, {len(FILES)} files verified, built {out / 'libaster_video.a'}")


if __name__ == "__main__":
    main()
