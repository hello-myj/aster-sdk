"""Download pinned firmware and desktop tools from their component Releases."""

import argparse, hashlib, json, os, subprocess, sys, tempfile, urllib.request, zipfile, stat
from pathlib import Path, PurePosixPath
from runtime_paths import sdk_root
from aster_board import hardware


def family():
    document = sdk_root() / 'contract/release-family.json'
    if not document.is_file():
        raise ValueError('This standalone SDK does not pin firmware or simulator releases.')
    info = json.loads(document.read_text(encoding='utf-8'))
    lock = json.loads((document.parent / 'lock.json').read_text(encoding='utf-8'))
    if (info.get('abi') != lock['abi'] or
            info.get('contract_api_sha256') != lock['sha256']['contract/api.json']):
        raise ValueError(f"No published firmware/simulator family matches SDK ABI {lock['abi']}. "
                         "Use a component built with this SDK contract.")
    return info


def component(name):
    record = family()['components'].get(name)
    if not record:
        raise ValueError(f'No {name} binary is pinned by this SDK. See docs/development-kit.md.')
    return record


def firmware_images(images):
    """Map SDK aliases and runtime board IDs to one board-specific artifact."""
    result = {}
    for alias, model in hardware().items():
        board = model['board_id']
        key = board if board in images else alias
        if key not in images:
            continue
        record = images[key]
        if record['chip'] != model['soc'] or (alias != board and alias in images and board in images):
            raise ValueError('Inconsistent firmware selection for ' + alias)
        result[board] = result[alias] = record
    if images.keys() - result.keys():
        raise ValueError('Unknown board in firmware release')
    return result


def cache():
    return Path(os.environ.get('LOCALAPPDATA', Path.home() / '.cache')) / 'Aster/components'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while data := f.read(1024 * 1024):
            h.update(data)
    return h.hexdigest()


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, url):
        if not url.startswith('https://'):
            raise ValueError('Component download cannot downgrade HTTPS')
        return super().redirect_request(request, fp, code, msg, headers, url)


def fetch(record, directory=None):
    directory = Path(directory) if directory else cache()
    directory.mkdir(parents=True, exist_ok=True)
    name = record['file']
    if Path(name).name != name or '\\' in name:
        raise ValueError('Invalid component filename')
    target = directory / name
    if target.is_file() and target.stat().st_size == record['bytes'] and digest(target) == record['sha256']:
        return target
    error = None
    opener = urllib.request.build_opener(SecureRedirect())
    for url in [record['url']] + record.get('mirrors', []):
        if not url.startswith('https://'):
            raise ValueError('Component URL must use HTTPS')
        temporary = None
        try:
            h = hashlib.sha256()
            count = 0
            with opener.open(url, timeout=90) as response, tempfile.NamedTemporaryFile(
                    dir=directory, suffix='.partial', delete=False) as output:
                temporary = Path(output.name)
                while data := response.read(1024 * 1024):
                    count += len(data)
                    if count > record['bytes']:
                        raise ValueError('Component exceeds published size')
                    h.update(data)
                    output.write(data)
            if count != record['bytes'] or h.hexdigest() != record['sha256']:
                raise ValueError('Component SHA256 mismatch')
            temporary.replace(target)
            return target
        except Exception as e:
            error = e
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    raise RuntimeError('Component download failed: ' + str(error))


def firmware(argv):
    parser = argparse.ArgumentParser(prog='aster firmware')
    parser.add_argument('action', choices=['list', 'download', 'flash'])
    parser.add_argument('--board')
    parser.add_argument('--port')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--baud', type=int, default=460800)
    args = parser.parse_args(argv)
    firmware = component('firmware')
    images = firmware_images(firmware['images'])
    if args.action == 'list':
        for board, record in firmware['images'].items():
            print(board, firmware['tag'], record['chip'])
        return 0
    if args.board not in images:
        parser.error('Choose --board from: ' + ', '.join(images))
    if args.action == 'flash' and not args.port:
        parser.error('flash requires --port')
    record = images[args.board]
    path = fetch(record, args.output)
    print('Verified firmware:', path, flush=True)
    if args.action == 'flash':
        command = [
            sys.executable,
            '-m',
            'esptool',
            '--chip',
            record['chip'],
            '--port',
            args.port,
            '--baud',
            str(args.baud),
        ]
        if record.get('no_stub'):
            command += ['--no-stub']
        return subprocess.call(
            command
            + [
                'write-flash',
                '--flash-mode',
                'dio',
                '--flash-freq',
                '80m',
                '--flash-size',
                '16MB',
                record['flash_address'],
                str(path),
            ]
        )
    return 0


def simulator(argv):
    source = os.environ.get('ASTER_SIM_ROOT')
    if source:
        root = Path(source).expanduser().resolve()
        entry = root / 'src/desktop-cli.js'
        compat = root / 'src/sdk-compat.json'
        if not entry.is_file() or not compat.is_file():
            raise ValueError('ASTER_SIM_ROOT must point to the aster-sim source directory')
        abi = json.loads((sdk_root() / 'contract/lock.json').read_bytes())['abi']
        if json.loads(compat.read_bytes()).get('abi') != abi:
            raise ValueError('ASTER_SIM_ROOT simulator must support ABI ' + abi)
        return subprocess.call(['node', str(entry), *argv])
    host = ('windows' if os.name == 'nt' else 'linux') + '-x64'
    hosts = component('simulator')['hosts']
    if host not in hosts:
        raise RuntimeError('No desktop binary for ' + host + '; see the simulator source Release')
    record = hosts[host]
    archive = fetch(record)
    directory = cache() / ('simulator-' + record['sha256'][:16])
    entry = directory / record['entry']
    marker = directory / 'verified.json'
    if not entry.is_file() or not marker.is_file():
        directory.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as z:
            seen = set()
            for item in z.infolist():
                name = PurePosixPath(item.filename)
                if (
                    name.is_absolute()
                    or '..' in name.parts
                    or '\\' in item.filename
                    or ':' in item.filename
                    or item.filename.casefold() in seen
                    or stat.S_ISLNK(item.external_attr >> 16)
                ):
                    raise ValueError('Unsafe simulator archive member')
                seen.add(item.filename.casefold())
            z.extractall(directory)
        marker.write_text(json.dumps({'sha256': record['sha256']}))
    return subprocess.call([str(entry), *argv])
