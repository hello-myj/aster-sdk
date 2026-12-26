"""Synthetic fixtures only. No device, network, or local acceptance data."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import aster
import diagnose


class Diagnose(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def invoke(self, *args, status=0):
        with (contextlib.redirect_stdout(io.StringIO()) as stream,
              patch('socket.socket', side_effect=AssertionError('offline only')),
              patch.object(aster, 'tool_command', side_effect=AssertionError('no device tools'))):
            actual = aster.main(['diagnose', *map(str, args)])
        self.assertEqual(actual, status)
        text = stream.getvalue()
        for secret in ('PRIVATE', '0x4ffa', '10.22.33.44', '01:23:45:67:89:ab', 'token=', 'password='):
            self.assertNotIn(secret, text)
        return json.loads(text)

    def test_precise_application_markers_and_lf_lines(self):
        log = self.root / 'PRIVATE.log'
        log.write_bytes(b'PONG product=aster board=osptek-p4-st7102 abi=5.0 password=PRIVATE\r\r\n'
                        b'\x1b[31master_app_event: callback timed out\x1b[0m\r\r\n'
                        b'I (100) aster_apps: APP PRIVATE finished, result=-8\r\n'
                        b'aster_app_init: Exception: unreachable\r\n'
                        b'aster:~$ I (111) aster_apps: APP PRIVATE finished, result=1\r\n'
                        b'aster app stop\r\r\nAPP command result=0\r\r\n'
                        b'aster:~$ I (122) aster_apps: APP PRIVATE finished, result=0\r\n'
                        b'aster_app_event: Exception: PRIVATE password=PRIVATE\r\n')
        out = self.invoke(log)['reports'][0]
        self.assertEqual(out['lines'], 9)
        self.assertEqual(out['pong']['first'], {'board': 'osptek-p4-st7102', 'abi': '5.0', 'line': 1})
        events = out['app']
        self.assertEqual(events['callback_timeout']['first'],
                         dict(callback='aster_app_event', line=2, finish_line=3, result=-8))
        self.assertEqual(events['wasm_trap']['first'],
                         dict(callback='aster_app_init', line=4, finish_line=5, result=1, trap='unreachable'))
        self.assertEqual(events['stop_accepted']['first'],
                         dict(command_line=6, line=7, finish_line=8, result=0))
        self.assertEqual(events['guest_exception']['first']['line'], 9)

    def test_no_inference_from_exit_code_name_or_unrelated_ack(self):
        serial = ('aster app stop\naster ui screenshot\nAPP command result=0\n'
                  'aster app stop\nAPP command result=-1\n'
                  'I (1) aster_apps: APP a.trap finished, result=1\n'
                  'I (2) aster_apps: APP a.spin finished, result=-8\n'
                  'I (3) aster_apps: APP a.normal finished, result=0\n'
                  'application says aster_app_event: callback timed out\n')
        app = diagnose.serial(serial)['app']
        self.assertEqual(set(app), {'finish_nonzero', 'finish_zero'})
        self.assertEqual(app['finish_nonzero']['count'], 2)
        separated = diagnose.serial('aster_app_event: callback timed out\nESP-ROM:esp32p4\n'
                                    'I (3) aster_apps: APP next finished, result=0\n')
        self.assertNotIn('finish_line', separated['app']['callback_timeout']['first'])

    def test_cpu_resets_are_ordered_and_separate_from_guest_faults(self):
        log = self.root / 'boot.log'
        log.write_text('ESP-ROM:esp32p4-PRIVATE\nrst:0x1 (POWERON),boot:0x310\n'
                       "Guru Meditation Error: Core 0 panic'ed (Load access fault)\n"
                       'Saved PC:0x4ffa1234 token=PRIVATE\n'
                       'ESP-ROM:esp32p4\nrst:0x7 (HP_SYS_HP_WDT_RESET),boot:0x30f\n'
                       'W (47) boot.esp32p4: CPU has been reset by WDT.\n'
                       'I (123) app_init: Project name:   aster_osptek_p4_bringup\n'
                       'I (124) app_init: App version: abi5-PRIVATE\n'
                       'W (222) H_SDIO_DRV: Reset slave using GPIO[54]\n'
                       'aster:~$  I (4220) main_task: Returned from app_main()\n'
                       'aster power restart\nrst:0xc (SW_CPU_RESET),boot:0x30f\n'
                       'rst:0x1 (PRIVATE)\n', encoding='utf-8')
        result = self.invoke(log)['reports'][0]
        self.assertNotIn('app', result)
        self.assertNotIn('abi', json.dumps(result))
        boot = result['boot']
        self.assertEqual([x['line'] for x in boot], [1, 2, 3, 5, 6, 7, 8, 11, 12, 13, 14])
        self.assertEqual(boot[2], dict(event='cpu_panic', core=0, fault='Load access fault', line=3))
        self.assertEqual(boot[7]['uptime_ms'], 4220)
        self.assertEqual([x['reason'] for x in boot if x['event'] == 'reset'],
                         ['POWERON', 'HP_SYS_HP_WDT_RESET', 'SW_CPU_RESET', 'other'])

    def test_memory_and_bounded_repetition(self):
        result = diagnose.serial('Current Free Memory\t300 900\nLargest Free Block 100 500\n'
                                 'Min. Ever Free Size 200 700\nCurrent Free Memory 220 820\n'
                                 'APP PSRAM instantiate: free_before=900 free_after=710\n'
                                 'Current Free Memory 325 940\n' + 'aster_app_event: callback timed out\n' * 999)
        memory = result['memory_bytes']
        self.assertEqual(memory['free']['count'], 3)
        self.assertEqual(memory['free']['lowest_internal']['line'], 4)
        self.assertEqual(memory['free']['last']['spiram'], 940)
        self.assertEqual(memory['psram_instantiate']['first'], dict(line=5, before=900, after=710))
        self.assertEqual(result['app']['callback_timeout']['last']['line'], 1005)
        self.assertLess(len(json.dumps(result)), 1500)

    def test_touch_json_is_rebuilt_from_whitelisted_fields(self):
        touch = self.root / 'PRIVATE.json'
        touch.write_text('\n' + json.dumps(dict(
            ok=False, sdk_abi='5.0.0', abi='5.0', app='PRIVATE', board='osptek-p4-st7102',
            stage='check', step=2, steps=[{'secret': 'PRIVATE'}], error='checkpoint_mismatch',
            elapsed_ms=333, state={'active': 3, 'delivered': 2, 'slot': 1, 'x': 45, 'y': 55},
            cleanup='released', cleanup_state={'active': 0, 'extra': 'PRIVATE'},
        )), encoding='utf-8-sig')
        bad = self.root / 'other.json'
        bad.write_text(json.dumps(dict(
            ok=True, sdk_abi='PRIVATE', abi='10.22.33.44', board='PRIVATE',
            stage='PRIVATE', error='token=PRIVATE', cleanup='password=PRIVATE',
            steps=[], state={'active': 999, 'ready': True, 'pending': 'PRIVATE'},
            elapsed_ms=-1, other='01:23:45:67:89:ab',
        )), encoding='utf-8')
        output = self.root / 'report.json'
        result = self.invoke(touch, bad, '-o', output)
        self.assertEqual(result, json.loads(output.read_text(encoding='utf-8')))
        a, b = result['reports']
        self.assertEqual(a['state'], dict(active=3, slot=1, delivered=2))
        self.assertEqual(a['line'], 2)
        self.assertEqual(a['completed_steps'], 1)
        self.assertFalse(a['ok'])
        self.assertEqual(b['stage'], 'other')
        self.assertEqual(b['state'], {})
        self.assertEqual(self.invoke(bad, '-o', output, status=1)['error'], 'output_unavailable')
        self.assertEqual(result, json.loads(output.read_text(encoding='utf-8')))

    def test_invalid_input_and_partial_success(self):
        bad = self.root / 'PRIVATE.json'
        bad.write_bytes(b'{"token":"PRIVATE"')
        unknown = self.root / 'unknown.log'
        unknown.write_bytes(b'SSID=PRIVATE\nip=10.22.33.44\npassword=PRIVATE\n')
        valid = self.root / 'valid.log'
        valid.write_bytes(b'{"token":"PRIVATE"}\nPONG product=aster abi=5.0 board=PRIVATE\n')
        a, b, c, d = self.invoke(bad, unknown, self.root / 'PRIVATE', valid, status=1)['reports']
        self.assertEqual([x['error'] for x in (a, b, c)],
                         ['invalid_json', 'unrecognized_input', 'input_unavailable'])
        self.assertEqual(d['pong']['first'], dict(abi='5.0', line=2))
