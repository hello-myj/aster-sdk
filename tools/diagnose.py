"""Extract a small evidence report from local Aster serial logs and touch JSON."""
import argparse
import io
import json
from pathlib import Path
import re


# Never serialize arbitrary lines, file names, exception messages or app IDs.
BOARDS = {'osptek-p4-st7102', 'fakepod-s31', 'aster.esp32s3.waveshare35b', 'aster.esp32s3.lckfb'}
RESETS = {'POWERON', 'SW_CPU_RESET', 'SW_SYS_RESET', 'HP_SYS_HP_WDT_RESET',
          'HP_CORE_HP_WDT_RESET', 'RTC_WDT_RESET', 'BROWNOUT_RESET', 'DEEPSLEEP_RESET'}
PANICS = {'Load access fault', 'Store access fault', 'Illegal instruction', 'Instruction access fault',
          'LoadProhibited', 'StoreProhibited', 'Interrupt wdt timeout on CPU0',
          'Interrupt wdt timeout on CPU1'}
TRAPS = {'unreachable', 'out of bounds memory access', 'integer divide by zero', 'integer overflow',
         'indirect call type mismatch', 'undefined element', 'uninitialized element'}
STAGES = {'log', 'plan', 'usb', 'probe', 'app', 'initial_state', 'delivery', 'check', 'done',
          'tap', 'swipe', 'down', 'move', 'up', 'wait', 'state'}
ERRORS = {
    'timeout', 'short_write', 'invalid_reply', 'wrong_app', 'invalid_touch_state',
    'wrong_board_or_transport', 'incompatible_device', 'wrong_geometry', 'injection_in_use',
    'invalid_slot', 'invalid_slot_transition', 'not_ready', 'unexpected_events', 'checkpoint_mismatch',
    'expected_one_usb_device', 'interrupted', 'io_error', 'write_failed', 'invalid_input',
    'invalid_step', 'invalid_step_count', 'invalid_plan', 'invalid_checkpoint', 'invalid_number',
    'invalid_duration', 'gesture_conflict', 'invalid_options', 'invalid_app', 'unreleased_slot',
    'unknown_hardware_or_target', 'expected_replay_file', 'plan_too_large',
} | {f'firmware_result_{n}' for n in range(-30, 0)}
MEMORY = {'Current Free Memory': 'free', 'Largest Free Block': 'largest_block',
          'Min. Ever Free Size': 'minimum_ever'}
BOOT_MARKERS = {
    'aster power restart': 'restart_command',
    'POWER storage=suspend result=0': 'storage_suspended',
    'boot.esp32p4: CPU has been reset by WDT.': 'cpu_wdt_reset_reported',
    'esp_psram: SPI SRAM memory test OK': 'psram_test_ok',
    'main_task: Calling app_main()': 'app_main_enter',
    'main_task: Returned from app_main()': 'app_main_return',
}


def allowed(value, choices):
    return value if type(value) is str and value in choices else 'other'


def identity(source):
    result = {}
    if allowed(source.get('board'), BOARDS) != 'other':
        result['board'] = source['board']
    for key in ('abi', 'sdk_abi'):
        value = source.get(key)
        if (type(value) is str and re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}', value)
                and max(map(int, value.split('.'))) <= 255):
            result[key] = value
    return result


def touch(doc, line):
    if (type(doc) is not dict or type(doc.get('ok')) is not bool or
            type(doc.get('steps')) is not list or len(doc['steps']) > 128 or 'sdk_abi' not in doc):
        return {'error': 'unrecognized_input'}
    result = dict(format='touch', line=line, ok=doc['ok'], completed_steps=len(doc['steps']),
                  stage=allowed(doc.get('stage'), STAGES), **identity(doc))
    for key, choices in [('error', ERRORS), ('cleanup', {'idle', 'released', 'unconfirmed'})]:
        if key in doc:
            result[key] = allowed(doc[key], choices)
    for key, limit in [('elapsed_ms', 86400000), ('step', 128)]:
        if type(doc.get(key)) is int and 0 <= doc[key] <= limit:
            result[key] = doc[key]
    for key in ('state', 'expected', 'cleanup_state'):
        data = doc.get(key)
        if type(data) is dict:
            result[key] = {k: data[k] for k, limit in [('ready', 1), ('active', 31), ('pending', 32),
                           ('delivered', 0xffffffff), ('slot', 4), ('action', 3)]
                           if type(data.get(k)) is int and 0 <= data[k] <= limit}
    return result


def record(groups, name, item):
    """Bound repetitive diagnostics without losing counts or endpoint evidence."""
    group = groups.setdefault(name, {'count': 0, 'first': item})
    group['count'] += 1
    if group['count'] > 1:
        group['last'] = item
    return group


def serial(data):
    # UART captures sometimes use CR CR LF. Match rg -n by counting only LF.
    report = {'format': 'serial', 'lines': 0}
    events, memory, boot = {}, {}, []
    command = pending = None
    for n, raw in enumerate(io.StringIO(data), 1):
        report['lines'] = n
        if len(raw) > 16384 or len(raw) < 5:
            continue
        text = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', raw).strip().removeprefix('aster:~$').strip()
        stamp = re.match(r'^[IWEVD] \(([0-9]{1,10})\) ', text)
        if stamp:
            text = text[stamp.end():]
        if text.startswith('PONG '):
            pending = command = None
            fields = dict(word.split('=', 1) for word in text.split() if '=' in word)
            if fields.get('product') == 'aster' and (info := identity(fields)):
                record(report, 'pong', dict(line=n, **info))
            continue
        marker = BOOT_MARKERS.get(text)
        item = {'line': n}
        if m := re.match(r'ESP-ROM:(esp32p4|esp32s3|esp32s31)(?:-|$)', text):
            marker, item['chip'] = 'rom', m[1]
        elif m := re.match(r'rst:0x[0-9a-fA-F]+ \(([A-Z0-9_]+)\)', text):
            marker, item['reason'] = 'reset', allowed(m[1], RESETS)
        elif m := re.match(r"Guru Meditation Error: Core ([01]) panic'ed \(([^)]+)\)", text):
            marker = 'cpu_panic'
            item.update(core=int(m[1]), fault=allowed(m[2], PANICS))
        elif text.startswith('boot: ESP-IDF ') and text.endswith(' 2nd stage bootloader'):
            marker = 'bootloader'
        elif re.fullmatch(r'app_init: Project name:\s+aster_osptek_p4_bringup', text):
            marker, item['hardware'] = 'firmware_project', 'osptek-p4'
        elif text.startswith('EXAMPLE: Aster RGB565 display ready;'):
            marker = 'display_ready'
        if marker:
            command = pending = None
            if stamp:
                item['uptime_ms'] = int(stamp[1])
            if len(boot) < 64:
                boot.append(dict(event=marker, **item))
            else:
                report['omitted_boot_markers'] = report.get('omitted_boot_markers', 0) + 1
            continue

        if text.startswith('aster '):
            command = pending = None
            if text in ('aster app stop', 'aster app pause', 'aster app resume'):
                command = (text.split()[-1], n)
        elif command and (m := re.fullmatch(r'APP command result=(-?\d{1,3})', text)):
            op, sent = command
            command = None
            if m[1] == '0' and n - sent <= 5:
                item['command_line'] = sent
                record(events, op + '_accepted', item)
                if op == 'stop':
                    pending = item
        elif text.startswith(('started ', 'runtime: AOT ready:', 'runtime: WASM ready:')):
            pending = command = None
        elif m := re.fullmatch(r'(aster_app_(?:init|start|event|pause|resume|stop|destroy)|event storage)'
                               r': (callback timed out|Exception: .+)', text):
            item['callback'] = m[1]
            if m[2] == 'callback timed out':
                name = 'callback_timeout'
            else:
                trap = m[2].removeprefix('Exception: ')
                name = 'wasm_trap' if trap in TRAPS else 'guest_exception'
                if trap in TRAPS:
                    item['trap'] = trap
            record(events, name, item)
            pending = item
        elif m := re.fullmatch(r'aster_apps: APP [A-Za-z0-9_.-]{1,63} finished, result=(-?\d{1,10})', text):
            code = int(m[1])
            result = code if -30 <= code <= 255 else 'other'
            record(events, 'finish_zero' if code == 0 else 'finish_nonzero', dict(line=n, result=result))
            if pending and n - pending['line'] <= 8:
                pending.update(finish_line=n, result=result)
            pending = command = None
        elif m := re.fullmatch(r'(Current Free Memory|Largest Free Block|Min\. Ever Free Size)'
                               r'\s+([0-9]{1,9})\s+([0-9]{1,9})', text):
            item.update(internal=int(m[2]), spiram=int(m[3]))
            group = record(memory, MEMORY[m[1]], item)
            for key in ('internal', 'spiram'):
                if item[key] < group.get('lowest_' + key, group['first'])[key]:
                    group['lowest_' + key] = item
        elif m := re.fullmatch(r'APP PSRAM instantiate: free_before=(\d{1,9}) free_after=(\d{1,9})', text):
            item.update(before=int(m[1]), after=int(m[2]))
            record(memory, 'psram_instantiate', item)
    if boot:
        report['boot'] = boot
    if events:
        report['app'] = events
    if memory:
        report['memory_bytes'] = memory
    if not (boot or events or memory or 'pong' in report):
        report['error'] = 'unrecognized_input'
    return report


def read_report(path):
    if not path.is_file():
        return {'error': 'input_unavailable'}
    with path.open('rb') as source:
        data = source.read(16 * 1024 * 1024 + 1)
    if len(data) > 16 * 1024 * 1024:
        return {'error': 'input_too_large'}
    text = data.decode('utf-8-sig', errors='replace')
    if path.suffix.lower() == '.json' or text.lstrip().startswith('{'):
        try:
            if len(data) <= 512 * 1024:
                return touch(json.loads(text), text.count('\n', 0, text.find('{')) + 1)
            if path.suffix.lower() == '.json':
                return {'error': 'input_too_large'}
        except (ValueError, RecursionError):
            if path.suffix.lower() == '.json':
                return {'error': 'invalid_json'}
    return serial(text)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='aster diagnose', description=__doc__)
    parser.add_argument('inputs', type=Path, nargs='+', metavar='LOG')
    parser.add_argument('-o', '--output', type=Path, help='also save a new JSON report')
    args = parser.parse_args(argv)
    if len(args.inputs) > 16:
        parser.error('choose at most 16 local files')
    reports = []
    for i, source in enumerate(args.inputs, 1):
        try:
            report = read_report(source)
        except OSError:
            report = {'error': 'input_unavailable'}
        reports.append(dict(input=i, **report))
    result = dict(schema=1, reports=reports)
    if args.output:
        try:
            with args.output.open('x', encoding='utf-8') as out:
                print(json.dumps(result, indent=2), file=out)
        except OSError:
            result['error'] = 'output_unavailable'
    print(json.dumps(result, separators=(',', ':')))
    return int('error' in result or any('error' in r and r.get('format') != 'touch' for r in reports))
