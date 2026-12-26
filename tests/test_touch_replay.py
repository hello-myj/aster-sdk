"""Exercise the public CLI with a fragmented, noisy serial console."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import aster
import touch_replay
import windows_device


class Console:
    def __init__(self):
        self.data = b''
        self.commands = []
        self.port = SimpleNamespace(device='PORT', vid=0x1a86, serial_number='USB_PRIVATE')
        self.pong = 'PONG sd=1 product=aster target=riscv abi=5.0 caps=3 serial=shared board=osptek-p4-st7102'
        self.app = 'demo.game'
        self.state = 1
        self.active = self.delivered = self.pending = self.slot = self.action = self.x = self.y = 0
        self.ready = 1
        self.drop = self.switch = self.wrong = self.reject = None
        self.clock = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def reset_input_buffer(self):
        self.data = b''

    def flush(self):
        pass

    def read(self, count):
        self.clock += 0.001 if self.data else 0.1
        n = min(23, count)
        data, self.data = self.data[:n], self.data[n:]
        return data

    def sleep(self, delay):
        self.clock += delay

    def write(self, packet):
        text = packet.decode('ascii').strip()
        self.commands.append(text)
        result = ''
        status = 0
        if text == 'ASTERPING':
            result = self.pong
        elif text == 'aster app list':
            result = (f'game.other | PRIVATE_NAME | state=0 | 1.0\r\n'
                      f'{self.app} | Demo | state={self.state} | 1.0')
        else:
            assert text.startswith('aster app touch ')
            op, *values = text.split()[3:]
            v = list(map(int, values))
            if op == self.reject:
                status = -5
            elif op == 'state':
                result = (f'TOUCH ready={self.ready} width=480 height=480 slots=5 '
                          f'active={self.active:#x} pending={self.pending} delivered={self.delivered} '
                          f'slot={self.slot} action={self.action} x={self.x} y={self.y}')
                self.delivered += self.pending
                self.pending = 0
            elif op == 'cancel':
                self.delivered += self.active.bit_count()
                self.active = self.pending = 0
            elif op in ('swipe', 'tap'):
                self.slot, self.action = 0, 3
                self.x, self.y = v[2:4] if op == 'swipe' else v[:2]
                self.pending = 6 if op == 'swipe' else 2
            else:
                self.slot = v[0]
                self.action = {'down': 1, 'move': 2, 'up': 3}[op]
                if op == 'up':
                    self.active &= ~(1 << self.slot)
                else:
                    self.x, self.y = v[1:3]
                    self.active |= 1 << self.slot
                self.delivered += 1
            if op == self.wrong:
                self.active = 8
            if op == self.switch:
                self.app = 'other.app'
            if op == self.drop:
                return len(packet)
        response = f'{text}\r\nW (1): PRIVATE_SSID\r\n{result}\r\n'
        if text != 'ASTERPING':
            response += f'APP command result={status}\r\n'
        self.data = (response + '\x1b[0master:~$ ').encode()
        return len(packet)


class TouchReplay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.device = Console()
        self.ports = [self.device.port]

    def invoke(self, *args):
        argv = ['touch', '--hardware', 'osptek-p4', '--app', 'demo.game',
                '--usb-serial', 'USB_PRIVATE', *map(str, args)]
        with (patch.object(touch_replay.list_ports, 'comports', return_value=self.ports),
              patch.object(touch_replay.aster_send, 'open_serial', return_value=self.device) as opened,
              patch.object(touch_replay.time, 'monotonic', side_effect=lambda: self.device.clock),
              patch.object(touch_replay.time, 'sleep', side_effect=self.device.sleep),
              contextlib.redirect_stdout(io.StringIO()) as stdout):
            status = windows_device.main(argv)
        self.assertNotIn('PRIVATE', stdout.getvalue())
        reply = json.loads(stdout.getvalue())
        self.assertEqual(status, int(not reply['ok']))
        if opened.called:
            self.assertEqual(opened.call_count, 1)
            self.assertEqual(opened.call_args.args[0], 'PORT')
            self.assertTrue(opened.call_args.kwargs['exclusive'])
        return reply

    def replay(self, steps, *args):
        path = self.root / 'script.json'
        path.write_text(json.dumps({'steps': steps}))
        return self.invoke(*args, 'replay', path)

    def test_frontend(self):
        with patch.object(aster, 'tool_command', return_value=['device']), \
             patch.object(aster.subprocess, 'call', return_value=1) as call:
            self.assertEqual(aster.main(['touch', '--help']), 1)
            call.assert_called_once_with(['device', 'touch', '--help'])

    def test_multitouch_and_timed_steps(self):
        log = self.root / 'report.json'
        reply = self.replay([['down', 0, 100, 200], ['down', 1, 300, 200], ['move', 1, 330, 210],
                             ['wait', 100], ['check', {'active': 3, 'slot': 1, 'action': 2}],
                             ['up', 0], ['check', {'active': 2}], ['up', 1], ['tap', 0, 0],
                             ['swipe', 240, 479, 240, 0, 64], ['check', {'active': 0, 'x': 240}]],
                            '--log', log)
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(reply['abi'], '5.0')
        self.assertEqual(reply['state']['delivered'], 13)
        self.assertEqual(json.loads(log.read_text()), reply)
        self.assertGreaterEqual(reply['elapsed_ms'], 100)
        self.assertNotIn('aster app touch cancel', self.device.commands)
        self.device.commands.clear()
        self.assertFalse(self.invoke('--log', log, 'state')['ok'])
        self.assertFalse(self.device.commands)

    def test_documented_example_and_single_commands(self):
        doc = (ROOT / 'docs/touch-replay.md').read_text(encoding='utf-8')
        script = json.loads(doc.split('```json\n')[1].split('```')[0])
        result = self.replay(script['steps'])
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['state']['delivered'], 5)
        self.assertEqual(self.invoke('down', 4, 1, 2)['state']['active'], 16)
        self.assertEqual(self.invoke('move', 4, 3, 4)['state']['x'], 3)
        self.assertEqual(self.invoke('up', 4)['state']['active'], 0)
        self.assertEqual(self.invoke('state')['state']['delivered'], 8)
        self.device.reject = 'tap'
        rejected = self.invoke('tap', 10, 10)
        self.assertEqual(rejected['error'], 'firmware_result_-5')
        self.assertNotIn('aster app touch cancel', self.device.commands)

    def test_validate_before_open(self):
        for script in ([], [['down', 0, 1, 2]], [['move', 0, 1, 2]], [['tap', True, 2]],
                       [['tap', 0, -1]], [['down', 5, 0, 0], ['up', 5]], [['wait', 10001]],
                       [['tap', 0, 0], ['swipe', 0, 0, 480, 0, 5]], [['state']] * 129,
                       [['tap', 0, 0, 0]], [['check', {'shell': 1}]], [['shell\naster app stop']]):
            self.assertEqual(self.replay(script)['stage'], 'plan')
        self.assertFalse(self.invoke('tap', '1\naster app stop', 1)['ok'])
        self.assertFalse(self.invoke('--timeout', 'nan', 'state')['ok'])
        self.assertFalse(self.device.commands)

    def test_identity_required(self):
        self.ports.clear()
        self.assertEqual(self.invoke('tap', 1, 1)['stage'], 'usb')
        self.ports.extend([self.device.port] * 2)
        self.assertEqual(self.invoke('tap', 1, 1)['stage'], 'usb')
        self.assertFalse(self.device.commands)
        self.ports.pop()
        good = self.device.pong
        for old, new in [('abi=5', 'abi=4'), ('p4-st7102', 'p4-test'), ('caps=3', 'caps=0')]:
            self.device.pong = good.replace(old, new)
            self.assertEqual(self.invoke('tap', 1, 1)['stage'], 'probe')
        self.device.pong = good
        self.device.state = 2
        self.assertEqual(self.invoke('tap', 1, 1)['error'], 'wrong_app')
        self.device.state = 1
        self.device.app = 'demo.game.other'
        self.assertEqual(self.invoke('tap', 1, 1)['error'], 'wrong_app')
        self.assertFalse(any('touch' in c for c in self.device.commands))

    def test_failed_check_and_lost_ack(self):
        steps = [['down', 1, 20, 30], ['check', {'x': 10}], ['up', 1]]
        reply = self.replay(steps)
        self.assertEqual((reply['stage'], reply['cleanup']), ('check', 'released'))
        self.assertEqual(reply['state']['active'], 2)
        self.assertEqual(reply['cleanup_state']['active'], 0)
        self.device.commands.clear()
        self.device.drop = 'down'
        reply = self.invoke('--timeout', 1, 'down', 1, 20, 30)
        self.assertEqual((reply['error'], reply['cleanup']), ('timeout', 'released'))
        self.assertEqual(self.device.commands.count('aster app touch down 1 20 30'), 1)
        self.assertEqual(self.device.commands.count('aster app touch cancel'), 1)

    def test_never_cancel_foreign_contacts(self):
        self.device.active = 4
        self.assertEqual(self.replay([['tap', 1, 1]])['error'], 'injection_in_use')
        self.device.drop = 'move'
        self.assertFalse(self.invoke('move', 2, 22, 33)['ok'])
        self.device.active = 0
        self.device.wrong = 'down'
        self.assertFalse(self.invoke('down', 0, 1, 2)['ok'])
        self.device.active = 0
        self.device.wrong = None
        self.device.switch = 'down'
        self.assertEqual(self.invoke('down', 0, 1, 2)['error'], 'wrong_app')
        self.assertNotIn('aster app touch cancel', self.device.commands)
