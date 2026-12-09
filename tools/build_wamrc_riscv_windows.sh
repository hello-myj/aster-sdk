#!/usr/bin/env bash
# Build the SDK's self-contained Windows RV32 compiler on a Linux release worker.
set -euo pipefail

sdk_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
firmware_root=${ASTER_WAMR_FIRMWARE:-"$sdk_root/../aster-firmware"}
build_cache=${1:-"/tmp/aster-wamrc-riscv-windows"}
output=${2:-"$sdk_root/build/windows-downloads/wamrc-riscv-aster/wamrc.exe"}
parallel_jobs=${ASTER_WAMRC_BUILD_JOBS:-4}
mingw_cc=${ASTER_MINGW_CC:-x86_64-w64-mingw32-gcc-posix}
mingw_cxx=${ASTER_MINGW_CXX:-x86_64-w64-mingw32-g++-posix}
mingw_rc=${ASTER_MINGW_RC:-x86_64-w64-mingw32-windres}
mingw_strip=${ASTER_MINGW_STRIP:-x86_64-w64-mingw32-strip}
llvm_ml=${ASTER_LLVM_ML:-}
if [[ -z "$llvm_ml" ]]; then
    llvm_ml=$(command -v llvm-ml || command -v llvm-ml-18 || command -v llvm-ml-15 || true)
fi
for tool in cmake ninja git curl tar sha256sum "$mingw_cc" "$mingw_cxx" "$mingw_rc" "$mingw_strip"; do
    command -v "$tool" >/dev/null || { printf 'Missing build tool: %s\n' "$tool" >&2; exit 1; }
done
if [[ ! -x "$llvm_ml" ]]; then
    printf 'Set ASTER_LLVM_ML to a host llvm-ml executable.\n' >&2
    exit 1
fi

mkdir -p -- "$build_cache"
build_cache=$(cd -- "$build_cache" && pwd)
firmware_revision=$(git -C "$firmware_root" rev-parse --verify "${ASTER_WAMR_REVISION:-HEAD}^{commit}")

download_pinned() {
    local name=$1 url=$2 hash=$3
    if [[ ! -r "$name" ]] || ! printf '%s  %s\n' "$hash" "$name" | sha256sum --check --status; then
        curl --fail --location --retry 2 --output "$name.part" "$url"
        printf '%s  %s\n' "$hash" "$name.part" | sha256sum --check
        mv -f -- "$name.part" "$name"
    fi
}

llvm_version=18.1.8
llvm_release="llvm-project-$llvm_version.src"
llvm_archive="$build_cache/$llvm_release.tar.xz"
download_pinned "$llvm_archive" \
    "https://github.com/llvm/llvm-project/releases/download/llvmorg-$llvm_version/$llvm_release.tar.xz" \
    0b58557a6d32ceee97c8d533a59b9212d87e0fc4d2833924eb6c611247db2f2a
if [[ ! -f "$build_cache/$llvm_release/.aster-extracted" ]]; then
    tar -xf "$llvm_archive" -C "$build_cache" "$llvm_release/llvm" \
        "$llvm_release/cmake" "$llvm_release/third-party"
    touch "$build_cache/$llvm_release/.aster-extracted"
fi

# Jammy's MinGW headers predate Windows AF_UNIX. Use the public-domain
# upstream header if the installed cross toolchain does not provide it.
if ! printf '#include <winsock2.h>\n#include <afunix.h>\n' | "$mingw_cxx" -x c++ -E - >/dev/null 2>&1; then
    mingw_compat="$build_cache/mingw-headers"
    mkdir -p -- "$mingw_compat"
    download_pinned "$mingw_compat/afunix.h" \
        "https://raw.githubusercontent.com/mingw-w64/mingw-w64/v12.0.0/mingw-w64-headers/include/afunix.h" \
        0122c46286ceff44c1894fc5b397c4cb4e96accee315f4267b73a3e01713964a
    export CPATH="$mingw_compat${CPATH:+:$CPATH}"
fi

cmake_host=(
    -G Ninja -DCMAKE_SYSTEM_NAME=Windows -DCMAKE_BUILD_TYPE=Release
    "-DCMAKE_C_COMPILER=$(command -v "$mingw_cc")"
    "-DCMAKE_CXX_COMPILER=$(command -v "$mingw_cxx")"
    "-DCMAKE_RC_COMPILER=$(command -v "$mingw_rc")"
)
llvm_build="$build_cache/llvm-$llvm_version-windows"
cmake -S "$build_cache/$llvm_release/llvm" -B "$llvm_build" "${cmake_host[@]}" \
    -DCMAKE_CXX_FLAGS_RELEASE=-O1 -DCMAKE_C_FLAGS_RELEASE=-O1 \
    -DLLVM_TARGETS_TO_BUILD=RISCV -DLLVM_HOST_TRIPLE=x86_64-w64-windows-gnu \
    -DLLVM_DEFAULT_TARGET_TRIPLE=riscv32-unknown-elf \
    -DLLVM_ENABLE_TERMINFO=OFF -DLLVM_ENABLE_ZLIB=OFF -DLLVM_ENABLE_ZSTD=OFF \
    -DLLVM_ENABLE_LIBXML2=OFF -DLLVM_ENABLE_DIA_SDK=OFF -DLLVM_ENABLE_LIBEDIT=OFF \
    -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF \
    -DLLVM_INCLUDE_DOCS=OFF -DLLVM_ENABLE_BINDINGS=OFF -DLLVM_BUILD_UTILS=OFF \
    -DLLVM_INCLUDE_TOOLS=OFF -DLLVM_INCLUDE_UTILS=OFF
cmake --build "$llvm_build" --parallel "$parallel_jobs"

wamr_source="$build_cache/firmware-$firmware_revision"
if [[ ! -f "$wamr_source/.aster-extracted" ]]; then
    mkdir -p -- "$wamr_source"
    git -C "$firmware_root" archive "$firmware_revision" modules/wamr | tar -x -C "$wamr_source"
    touch "$wamr_source/.aster-extracted"
fi
wamr_build="$wamr_source/wamrc-windows"
cmake -S "$wamr_source/modules/wamr/wamr-compiler" -B "$wamr_build" "${cmake_host[@]}" \
    "-DCMAKE_ASM_MASM_COMPILER=$llvm_ml" \
    -DCMAKE_C_FLAGS=-D_WIN32_WINNT=0x0A00 -DCMAKE_CXX_FLAGS=-D_WIN32_WINNT=0x0A00 \
    -DCMAKE_LINK_SEARCH_START_STATIC=ON -DCMAKE_LINK_SEARCH_END_STATIC=ON \
    "-DCMAKE_EXE_LINKER_FLAGS=-static -static-libstdc++ -static-libgcc -Wl,--no-insert-timestamp" \
    -DWAMR_BUILD_PLATFORM=windows -DWAMR_BUILD_TARGET=X86_64 -DWAMR_BUILD_WITH_CUSTOM_LLVM=1 \
    "-DLLVM_DIR=$llvm_build/lib/cmake/llvm" -DWAMR_DISABLE_HW_BOUND_CHECK=1 \
    -DWAMR_BUILD_LIBC_WASI=0 -DWAMR_BUILD_LIB_PTHREAD=0 -DWAMR_BUILD_LIB_WASI_THREADS=0
cmake --build "$wamr_build" --parallel "$parallel_jobs" --target wamrc

mkdir -p -- "$(dirname -- "$output")"
"$mingw_strip" --strip-all -o "$output" "$wamr_build/wamrc.exe"
printf 'Windows RV32 wamrc built from firmware %s and LLVM %s\n' "$firmware_revision" "$llvm_version"
sha256sum "$output"
