"""Bounded, app-only serial touch replay for Aster development firmware."""
import json
import re
import time
from pathlib import Path

from serial.tools import list_ports

import aster_board
import aster_send
from target_checks import validate_device


def add_parser(sub):
    parser = sub.add_parser('touch', help='send an app touch or replay a JSON plan',
                            description=__doc__, allow_abbrev=False)
    parser.add_argument('--hardware', required=True, help='SDK hardware alias, e.g. osptek-p4')
    parser.add_argument('--usb-serial', required=True, help='exact USB bridge serial number')
    parser.add_argument('--app', required=True, help='expected running app ID')
    parser.add_argument('--timeout', type=float, default=10, help='seconds per step (1..60)')
    parser.add_argument('--log', type=Path, help='write a new local JSON report')
    parser.add_argument('words', nargs='+', metavar='ACTION',
                        help='state | down/move SLOT X Y | up SLOT | tap X Y [MS] | '
                             'swipe X0 Y0 X1 Y1 MS | replay FILE.json')


class Failure(Exception):
    """Only fixed diagnostics are safe to include in reports."""


def require(ok, reason):
    if not ok:
        raise Failure(reason)


STATE = re.compile(r'^TOUCH ready=([01]) width=(\d+) height=(\d+) slots=(\d+) '
                   r'active=(0x[0-9a-fA-F]+) pending=(\d+) delivered=(\d+) '
                   r'slot=(\d+) action=([0-3]) x=(\d+) y=(\d+)\s*$', re.M)
FIELDS = 'ready width height slots active pending delivered slot action x y'.split()


def transition(step, mask):
    op, *v = step
    if op in ('tap', 'swipe'):
        require(not mask, 'gesture_conflict')
        return 0, 2 + (min(30, (v[4] + 15) // 16) if op == 'swipe' else 0)
    bit = 1 << v[0]
    require(bool(mask & bit) == (op != 'down'), 'invalid_slot_transition')
    return (mask if op == 'move' else mask ^ bit), 1


def plan(words, display):
    replay = words[0] == 'replay'
    if replay:
        require(len(words) == 2, 'expected_replay_file')
        with Path(words[1]).open('rb') as stream:
            raw = stream.read(65537)
        require(len(raw) <= 65536, 'plan_too_large')
        data = json.loads(raw.decode('utf-8-sig'))
        require(type(data) is dict and set(data) == {'steps'}, 'invalid_plan')
        steps = data['steps']
    else:
        require(all(re.fullmatch(r'[0-9]{1,4}', x) for x in words[1:]), 'invalid_number')
        steps = [[words[0], *map(int, words[1:])]]
    require(type(steps) is list and 1 <= len(steps) <= 128, 'invalid_step_count')
    x, y = display['width'] - 1, display['height'] - 1
    limits = {'state': [], 'down': [4, x, y], 'move': [4, x, y], 'up': [4],
              'tap': [x, y, 5000], 'swipe': [x, y, x, y, 5000], 'wait': [10000]}
    mask = 0
    for step in steps:
        require(type(step) is list and step and type(step[0]) is str, 'invalid_step')
        op, *v = step
        if op == 'check':
            require(len(v) == 1 and type(v[0]) is dict and v[0] and
                    all(k in FIELDS and type(n) is int and 0 <= n <= 0xffffffff
                        for k, n in v[0].items()), 'invalid_checkpoint')
            continue
        require(op in limits and (len(v) == len(limits[op]) or op == 'tap' and len(v) == 2)
                and all(type(n) is int and 0 <= n <= hi for n, hi in zip(v, limits[op])),
                'invalid_step')
        if op in ('wait', 'swipe') or op == 'tap' and len(v) == 3:
            require(v[-1] > 0, 'invalid_duration')
        if replay and op not in ('wait', 'state'):
            mask, _ = transition(step, mask)
    require(not mask, 'unreleased_slot')
    return steps


class Session:
    def __init__(self, link, args, report):
        self.link, self.args, self.report = link, args, report
        self.deadline = time.monotonic() + args.timeout
        self.owned = 0
        self.low = self.high = 0

    def command(self, text):
        # deploy.shell_command retries after a lost response. A touch may
        # already have reached the guest, so never repeat the write.
        deadline = min(self.deadline, time.monotonic() + 4)
        require(time.monotonic() < deadline, 'timeout')
        self.link.reset_input_buffer()
        packet = (text + '\n').encode('ascii')
        require(self.link.write(packet) == len(packet), 'short_write')
        buf = bytearray()
        while time.monotonic() < deadline:
            buf.extend(self.link.read(4096))
            require(len(buf) <= 65536, 'reply_too_large')
            raw = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', buf.decode(errors='replace'))
            _, echo, tail = raw.rpartition(text)
            body, prompt, _ = tail.partition('aster:~$')
            if echo and prompt:
                results = re.findall(r'^APP command result=(-?[0-9]{1,5})\s*$', body, re.M)
                require(len(results) == 1, 'invalid_reply')
                require(results[0] == '0', 'firmware_result_' + results[0])
                return body
        raise Failure('timeout')

    def check_app(self):
        body = self.command('aster app list')
        running = re.findall(r'^([\w.-]+) \| .* \| state=([12]) \| ', body, re.M)
        require(running == [(self.args.app, '1')], 'wrong_app')

    def state(self):
        rows = STATE.findall(self.command('aster app touch state'))
        require(len(rows) == 1, 'invalid_touch_state')
        result = dict(zip(FIELDS, (int(x, 0) for x in rows[0])))
        require(1 <= result['slots'] <= 5 and result['active'] < 1 << result['slots']
                and result['slot'] < result['slots'] and result['pending'] <= 32,
                'invalid_touch_state')
        return result

    def cleanup(self):
        # Never release a contact inherited from a previous invocation.
        if not self.owned:
            return
        self.report['cleanup'] = 'unconfirmed'
        self.deadline = time.monotonic() + 3
        try:
            self.check_app()
            current = self.state()
            self.report['cleanup_state'] = current
            if not (current['active'] or current['pending']):
                self.report['cleanup'] = 'idle'
            elif (current['ready'] and not current['active'] & ~self.owned
                  and self.low <= current['delivered'] <= self.high
                  and current['delivered'] + current['pending'] <= self.high):
                self.command('aster app touch cancel')
                while True:
                    current = self.report['cleanup_state'] = self.state()
                    if not (current['active'] or current['pending']):
                        self.report['cleanup'] = 'released'
                        break
                    time.sleep(0.02)
        except (Failure, OSError, ValueError):
            pass

    def execute(self, target, steps):
        report = self.report
        report['stage'] = 'probe'
        pong = aster_send._probe(self.link) or ''
        fields = dict(t.split('=', 1) for t in pong.split() if '=' in t)
        if re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}', fields.get('abi', '')):
            report['abi'] = fields['abi']
        require(fields.get('board') == target['board_id'] and fields.get('serial') == 'shared',
                'wrong_board_or_transport')
        try:
            validate_device(pong, target, ['touch'])
        except ValueError:
            raise Failure('incompatible_device') from None
        report['stage'] = 'app'
        self.check_app()
        report['stage'] = 'initial_state'
        state = report['state'] = self.state()
        display = target['display']
        require((state['width'], state['height']) == (display['width'], display['height']),
                'wrong_geometry')
        if self.args.words == ['state']:
            return
        inherited = state['active']
        require(not state['pending'] and not (inherited and self.args.words[0] == 'replay'),
                'injection_in_use')
        require(all(s[0] not in ('down', 'move', 'up') or s[1] < state['slots'] for s in steps),
                'invalid_slot')
        for index, step in enumerate(steps, 1):
            start = time.monotonic()
            self.deadline = start + self.args.timeout
            op = step[0]
            report.update(step=index, stage=op, action=op)
            require(state['ready'], 'not_ready')
            active, count = state['active'], state['delivered']
            if op == 'wait':
                require(step[1] / 1000 < self.args.timeout, 'timeout')
                time.sleep(step[1] / 1000)
            elif op not in ('check', 'state'):
                active, increment = transition(step, active)
                count += increment
                if not inherited:
                    self.low, self.high = state['delivered'], count
                    self.owned = state['active'] | active | int(op in ('swipe', 'tap'))
                try:
                    self.command('aster app touch ' + ' '.join(map(str, step)))
                except Failure as error:
                    if str(error).startswith('firmware_result_') and not inherited:
                        # Rejected before admission. Only previous contacts are ours.
                        self.owned, self.high = state['active'], self.low
                    raise
            report['stage'] = 'delivery'
            while True:
                state = report['state'] = self.state()
                require(state['ready'], 'not_ready')
                if not state['pending']:
                    break
                time.sleep(0.02)
            require((state['active'], state['delivered']) == (active, count), 'unexpected_events')
            if not inherited:
                self.owned = active
                self.low = self.high = count
            report['stage'] = 'app'
            self.check_app()
            if op == 'check' and any(state[k] != n for k, n in step[1].items()):
                report.update(stage='check', expected=step[1])
                raise Failure('checkpoint_mismatch')
            observed = {k: state[k] for k in ('active', 'delivered', 'slot', 'action', 'x', 'y')}
            report['steps'].append(dict(op=op, ms=elapsed(start), **observed))


def elapsed(start):
    return round((time.monotonic() - start) * 1000)


def run(args):
    start = time.monotonic()
    report = dict(ok=False, sdk_abi=aster_board.API['abi'], stage='log', steps=[])
    log = None
    try:
        if args.log:
            log = args.log.open('x', encoding='utf-8')
        report['stage'] = 'plan'
        require(1 <= args.timeout <= 60 and args.usb_serial.strip(), 'invalid_options')
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}', args.app)
                and '..' not in args.app, 'invalid_app')
        try:
            target = aster_board.get_hardware(args.hardware)
        except SystemExit:
            raise Failure('unknown_hardware_or_target') from None
        report.update(app=args.app, board=target['board_id'])
        steps = plan(args.words, target['display'])
        report['stage'] = 'usb'
        ports = [p.device for p in list_ports.comports()
                 if p.vid is not None and p.serial_number == args.usb_serial]
        require(len(ports) == 1, 'expected_one_usb_device')
        with aster_send.open_serial(ports[0], timeout=0.04, write_timeout=1, exclusive=True) as link:
            session = Session(link, args, report)
            try:
                session.execute(target, steps)
            except (Failure, OSError, ValueError, KeyboardInterrupt):
                session.cleanup()
                raise
        report.update(ok=True, stage='done')
    except Failure as error:
        report['error'] = str(error)
    except KeyboardInterrupt:
        report['error'] = 'interrupted'
    except (OSError, ValueError, RecursionError):
        report['error'] = 'invalid_input' if report['stage'] == 'plan' else 'io_error'
    report['elapsed_ms'] = elapsed(start)
    if log:
        try:
            with log:
                print(json.dumps(report, separators=(',', ':')), file=log)
        except OSError:
            report.update(ok=False, stage='log', error='write_failed')
    print(json.dumps(report, separators=(',', ':')))
    return int(not report['ok'])
