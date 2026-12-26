import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import build


class ToolOutput(unittest.TestCase):
    def test_windows_checkout_of_linux_wasi_compiler_links(self):
        with tempfile.TemporaryDirectory() as work, patch.object(build._platform, "system", return_value="Linux"):
            folder = Path(work)
            for name, target in (("clang", "clang-18"), ("wasm-ld", "lld")):
                path = folder / name
                path.write_bytes(target.encode())
                self.assertEqual(build._linux_tool_alias(path), path)
                binary = folder / target
                binary.touch()
                binary.chmod(0o755)
                self.assertEqual(build._linux_tool_alias(path), binary)
                self.assertEqual(path.read_bytes(), target.encode())
                for text in (b"../clang-18", b"other", b"#!/bin/sh\nexec clang-18"):
                    path.write_bytes(text)
                    self.assertEqual(build._linux_tool_alias(path), path)

    def test_native_ansi_diagnostics_survive_utf8_python(self):
        raw = '警告：中文路径'.encode('gbk')
        command = [sys.executable, '-c', f'import os; os.write(2, {raw!r})']
        with patch.object(build.locale, 'getencoding', return_value='gbk'):
            result = build.capture_tool(command)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, '警告：中文路径')

    def test_invalid_bytes_preserve_compiler_failure(self):
        command = [sys.executable, '-c', 'import os; os.write(2, b"bad \\xff diagnostic"); raise SystemExit(7)']
        output = io.StringIO()
        with patch.object(build.locale, 'getencoding', return_value='utf-8'):
            with contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as error:
                build.run(command, 'compiler')
        self.assertEqual(error.exception.code, 1)
        self.assertIn('diagnostic', output.getvalue())
        self.assertIn('[FAIL] compiler', output.getvalue())
