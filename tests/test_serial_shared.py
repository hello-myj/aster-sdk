"""Protocol responses must survive shell prompt redraw and unrelated logs."""

import ctypes
import io
import os
import sys
import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import aster_send


class Stream:
    def __init__(self, data):
        self.data = io.BytesIO(data)

    @property
    def in_waiting(self):
        return 64

    def read(self, count):
        return self.data.read(count)


class SharedSerial(unittest.TestCase):
    def test_open_preserves_reset_lines_before_open_on_native_and_ch340(self):
        class Device:
            def __init__(self, **kwargs):
                self.options = kwargs
                self.dtr = self.rts = None
                self.port = None

            def open(self):
                self.at_open = (self.port, self.dtr, self.rts)

        class WindowsNativeDevice(Device):
            pass

        for vid, pid, expected in [
            (0x303A, 0x1001, True),
            (0x1A86, 0x7522, True),
            (0x1234, 0x5678, False),
        ]:
            with self.subTest(vid=vid, pid=pid):
                port = SimpleNamespace(device='TEST', vid=vid, pid=pid)
                with (
                    patch('serial.tools.list_ports.comports', return_value=[port]),
                    patch.object(aster_send.serial, 'Serial', Device),
                    patch.object(aster_send, '_WindowsNativeUsbSerial', WindowsNativeDevice),
                ):
                    device = aster_send.open_serial('TEST', timeout=0.2, write_timeout=3)
                expected_type = WindowsNativeDevice if os.name == 'nt' and vid == 0x303A else Device
                self.assertIs(type(device), expected_type)
                self.assertEqual(device.at_open, ('TEST', expected, expected))
                self.assertEqual(
                    device.options,
                    {'port': None, 'baudrate': 115200, 'timeout': 0.2, 'write_timeout': 3},
                )

    def test_native_windows_disables_both_controls_before_close(self):
        class Dcb(ctypes.Structure):
            _fields_ = [('DCBlength', ctypes.c_uint32), ('fDtrControl', ctypes.c_uint32),
                        ('fRtsControl', ctypes.c_uint32)]

        def get_state(handle, pointer):
            self.assertEqual(handle, 123)
            self.assertEqual(pointer._obj.DCBlength, ctypes.sizeof(Dcb))
            pointer._obj.fDtrControl = pointer._obj.fRtsControl = 1
            return True

        calls = []

        def set_state(handle, pointer):
            calls.append((handle, pointer._obj.fDtrControl, pointer._obj.fRtsControl))
            return True

        win32 = SimpleNamespace(DCB=Dcb, GetCommState=get_state, SetCommState=set_state,
                                DTR_CONTROL_DISABLE=0, RTS_CONTROL_DISABLE=0)
        device = aster_send._WindowsNativeUsbSerial(port=None)
        device._port_handle = 123
        device.is_open = True

        def close_port(self):
            calls.append('close')
            self.is_open = False

        with (
            patch.object(aster_send.serial, 'win32', win32, create=True),
            patch.object(aster_send.serial.Serial, 'close', close_port),
        ):
            device.close()
        self.assertEqual(calls, [(123, 0, 0), 'close'])
        self.assertFalse(device.is_open)

    def test_native_posix_disables_hangup_control_line_pulse(self):
        if os.name != 'posix':
            self.skipTest('POSIX terminal flag')
        import termios

        class Device:
            def __init__(self, **kwargs):
                pass

            def open(self):
                pass

            def fileno(self):
                return 123

        port = SimpleNamespace(device='TEST', vid=0x303A, pid=0x1001)
        attrs = [0, 0, termios.HUPCL | termios.CLOCAL, 0, 0, 0, []]
        with (
            patch('serial.tools.list_ports.comports', return_value=[port]),
            patch.object(aster_send.serial, 'Serial', Device),
            patch('termios.tcgetattr', return_value=attrs),
            patch('termios.tcsetattr') as update,
        ):
            aster_send.open_serial('TEST')
        self.assertFalse(update.call_args.args[2][2] & termios.HUPCL)
        self.assertTrue(update.call_args.args[2][2] & termios.CLOCAL)

    def test_log_and_ansi_do_not_hide_ack(self):
        stream = Stream(
            b'\x1b[1;32master:~$ ASTERPUT\n'
            b'[00:00:01] <inf> audio: OK ready\n'
            b'\x1b[0mACK 512\r\n'
        )
        self.assertEqual(aster_send._token(stream, 1), 'ACK 512')

    def test_final_verdict_with_prompt_redraw(self):
        stream = Stream(b'\x1b[9D\x1b[JOK\r\n')
        self.assertEqual(aster_send._token(stream, 1), 'OK')

    def test_probe_identity_is_preserved(self):
        self.assertEqual(
            aster_send.protocol_line(
                b'\x1b[32master:~$ \x1b[mPONG sd=1 target=lckfb-s3 serial=shared\r'
            ),
            'PONG sd=1 target=lckfb-s3 serial=shared',
        )

    def test_binary_upload_reuses_connection_and_lf_header(self):
        class Device:
            def __init__(self):
                self.pending = bytearray()
                self.writes = []
                self.received = 0

            @property
            def in_waiting(self):
                return len(self.pending)

            def reset_input_buffer(self):
                self.pending.clear()

            def flush(self):
                pass

            def read(self, count):
                result = bytes(self.pending[:count])
                del self.pending[:count]
                return result

            def write(self, data):
                self.writes.append(data)
                if data == b'ASTERPING\n':
                    self.pending.extend(b'PONG sd=1 serial=shared\n')
                elif data.startswith(b'ASTERPUT '):
                    self.pending.extend(b'aster:~$ ASTERPUT\nACK 0\n')
                else:
                    self.received += len(data)
                    self.pending.extend(b'[00:01] <inf> app: running\n')
                    self.pending.extend(b'OK\n' if self.received == 600 else b'ACK 512\n')

        device = Device()
        payload = bytes(range(256)) * 2 + bytes(range(88))
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / 'binary.bin'
            local.write_bytes(payload)
            with (
                patch.object(aster_send.time, 'sleep'),
                patch.object(aster_send, 'open_serial', side_effect=AssertionError('must reuse')),
            ):
                self.assertEqual(
                    aster_send.send_file('COM5', local, '/SD:/binary.bin', connection=device), 'OK'
                )
        self.assertTrue(device.writes[1].endswith(b'\n'))
        self.assertFalse(device.writes[1].endswith(b'\r\n'))
        self.assertEqual(b''.join(device.writes[2:]), payload)


if __name__ == '__main__':
    unittest.main()
