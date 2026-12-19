import base64
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import screenshot


class SerialReply(BytesIO):
    baudrate = 115200
    elapsed = 0
    read_size = 4096

    def write(self, data):
        return len(data)

    def reset_input_buffer(self):
        pass

    def read(self, size):
        self.elapsed += .39
        return super().read(min(size, self.read_size))


@contextmanager
def reply(data):
    serial = SerialReply(data)
    with (
        patch("aster_send.open_serial", return_value=serial) as open_serial,
        patch.object(screenshot.time, "monotonic", lambda: serial.elapsed),
        patch.object(screenshot.time, "sleep"),
    ):
        yield serial
        open_serial.assert_called_once()


class ScreenshotTest(unittest.TestCase):
    def test_default_timeout_accepts_full_raw_frame_on_uart(self):
        raw = bytes(range(256)) * 1800
        lines = [b"SHOT hdr 480x480 raw 460800"]
        for i in range(0, len(raw), 480):
            lines.append(f"SHOT b64 {i // 480} ".encode() + base64.b64encode(raw[i:i + 480]))
        lines.append(f"SHOT end {zlib.crc32(raw):08x}".encode())
        data = b"\r\n".join(lines) + b"\r\n"
        with reply(data) as serial:
            self.assertEqual(screenshot.capture("COM11"), (480, 480, raw))
            self.assertGreater(serial.elapsed, 45)
        with reply(data), self.assertRaises(TimeoutError):
            screenshot.capture("COM11", timeout=45)

    def test_split_lines_and_short_last_chunk(self):
        raw = bytes(range(241)) * 2
        header = b"SHOT hdr 241x1 raw 482\r\n"
        first = b"SHOT b64 0000 " + base64.b64encode(raw[:480]) + b"\r\n"
        last = b"SHOT b64 0001 " + base64.b64encode(raw[480:]) + b"\r\n"
        end = f"SHOT end {zlib.crc32(raw):08x}\r\n".encode()
        with reply(header + first + last + end) as serial:
            serial.read_size = 17
            self.assertEqual(screenshot.capture("COM11"), (241, 1, raw))
        with reply(header + last + end), self.assertRaisesRegex(RuntimeError, "missing screenshot chunks"):
            screenshot.capture("COM11")

    def test_firmware_rejection_does_not_retry_or_write_a_png(self):
        errors = (
            b"APP command result=-1\r\nCommand returned non-zero error code: 0x1 (ERROR)\r\n",
            b"screenshot: command not found\r\n",
            b"SHOT err no-frame\r\n",
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "screen.png"
            for data in errors:
                with self.subTest(data=data), reply(data) as serial:
                    with self.assertRaises(screenshot.ScreenshotUnavailable):
                        screenshot.save_png("COM11", output)
                    self.assertLess(serial.elapsed, 1)
                    self.assertFalse(output.exists())
