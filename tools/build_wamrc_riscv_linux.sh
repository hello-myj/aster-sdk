#!/usr/bin/env bash
# Build the private-memory RV32 AOT compiler for the portable Linux x64 SDK.
set -euo pipefail

sdk_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
firmware_root=${ASTER_WAMR_FIRMWARE:-"$sdk_root/../aster-firmware"}
firmware_revision=$(git -C "$firmware_root" rev-parse --verify "${ASTER_WAMR_REVISION:-HEAD}^{commit}")
output=${1:-"$sdk_root/build/linux-downloads/wamrc-riscv-aster/wamrc"}
llvm_config=${LLVM_CONFIG:-llvm-config-15}
llvm_version=$("$llvm_config" --version)
if [[ $llvm_version != 15.0.7 || $(uname -m) != x86_64 ]]; then
    echo "Expected LLVM 15.0.7 on Linux x86_64" >&2
    exit 1
fi
llvm_root=$("$llvm_config" --prefix)
build=$(mktemp -d "${TMPDIR:-/tmp}/aster-rv32.XXXXXXXX")
trap 'rm -rf -- "$build"' EXIT
mkdir -p "$build/fw-src" "$build/llvm-overlay/llvm/Config"
git -C "$firmware_root" archive "$firmware_revision" modules/wamr | tar -x -C "$build/fw-src"

# Limit LLVM's generated target registration lists to RV32 and the x64 host.
# Use private include files so the system LLVM installation stays unchanged.
for name in Targets AsmPrinters; do
    grep -E '^(LLVM_[A-Z_]+\((RISCV|X86)\)|#undef LLVM_)' \
        "$llvm_root/include/llvm/Config/$name.def" > "$build/llvm-overlay/llvm/Config/$name.def"
done
flags="-I$build/llvm-overlay -ffile-prefix-map=$build=."
cmake -G Ninja -S "$build/fw-src/modules/wamr/wamr-compiler" -B "$build/wamrc-build" \
    -DCMAKE_BUILD_TYPE=Release -DWAMR_BUILD_WITH_CUSTOM_LLVM=1 \
    "-DLLVM_DIR=$llvm_root/lib/cmake/llvm" "-DCMAKE_C_FLAGS=$flags" "-DCMAKE_CXX_FLAGS=$flags"
cmake --build "$build/wamrc-build" --parallel "${ASTER_WAMRC_BUILD_JOBS:-4}" --target wamrc

# Debian/Ubuntu's LLVMConfig links the shared LLVM library. Relink with the
# packaged archives so installing LLVM on the APP developer's PC is optional.
(
    cd "$build/wamrc-build"
    c++ -O3 -DNDEBUG -Wl,--gc-sections -fPIE -pie -Wl,--build-id=none -s \
        -o "$build/wamrc" CMakeFiles/wamrc.dir/main.c.o libaotclib.a libvmlib.a \
        -Wl,--start-group "$llvm_root"/lib/libLLVM*.a -Wl,--end-group \
        -lrt -lm -lpthread -ldl -lz -l:libtinfo.so.6 -l:libxml2.so.2
)
"$build/wamrc" --version
mkdir -p "$(dirname -- "$output")"
install -m 755 "$build/wamrc" "$output"
printf 'Linux RV32 wamrc built from firmware %s and LLVM %s\n' "$firmware_revision" "$llvm_version"
sha256sum "$output"
