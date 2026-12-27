import hashlib, io, json, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from development_kit import stage
import components


class DevelopmentKit(unittest.TestCase):
    def test_component_references_do_not_download_legacy_payloads(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out, _, _ = self.fixture(root)
            path = root / 'contract/release-family.json'
            family = json.loads(path.read_text())
            family['schema'] = 2
            family.pop('payloads')
            family['sdk_tag'] = 'sdk-v5.0.1'
            family['contract_api_sha256'] = hashlib.sha256(b'{}').hexdigest()
            (out / 'release.json').write_text('{"sdk_version":"5.0.1","abi":"3.7.0"}')
            (root / 'contract/api.json').write_text('{}')
            (root / 'contract/lock.json').write_text(json.dumps({
                'abi': family['abi'], 'sha256': {'contract/api.json': family['contract_api_sha256']}
            }))
            path.write_text(json.dumps(family))
            stage(root, out, 'windows-x64', root / 'cache')
            self.assertFalse((root / 'cache').exists())
            self.assertFalse((out / 'firmware').exists())
            self.assertEqual(json.loads((out / 'development-kit.json').read_text())['schema'], 2)
            (out / 'release.json').write_text('{"sdk_version":"5.0.2"}')
            with self.assertRaisesRegex(ValueError, 'version differs'):
                stage(root, out, 'windows-x64', root / 'cache')
            (root / 'contract/api.json').write_text('{"changed":true}')
            with self.assertRaisesRegex(ValueError, 'public API'):
                stage(root, out, 'windows-x64', root / 'cache')

    def test_board_aliases_do_not_select_by_chip_alone(self):
        images = {'lckfb-s3': {'chip': 'esp32s3'}, 'osptek-p4-st7102': {'chip': 'esp32p4'},
                  'fakepod-s31': {'chip': 'esp32s31'}}
        selected = components.firmware_images(images)
        self.assertIs(selected['osptek-p4'], images['osptek-p4-st7102'])
        self.assertIs(selected['aster.esp32s3.lckfb'], images['lckfb-s3'])
        self.assertNotIn('waveshare-35b', selected)
        for extra in ({'osptek-p4': images['osptek-p4-st7102']},
                      {'fakepod-s31': images['lckfb-s3']}, {'unknown': images['lckfb-s3']}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                components.firmware_images({**images, **extra})

    def test_firmware_only_sdk_explains_missing_simulator(self):
        with patch.dict(components.os.environ, {'ASTER_SIM_ROOT': ''}), \
                patch.object(components, 'family', return_value={'components': {'firmware': {}}}):
            with self.assertRaisesRegex(ValueError, 'No simulator binary'):
                components.simulator([])

    def test_explicit_local_simulator_requires_current_contract(self):
        with tempfile.TemporaryDirectory() as d, patch('subprocess.call', return_value=0) as run, \
                patch.dict(components.os.environ, {'ASTER_SIM_ROOT': d}):
            src = Path(d).resolve() / 'src'
            src.mkdir()
            cli = src / 'desktop-cli.js'
            cli.touch()
            with self.assertRaisesRegex(ValueError, 'source directory'):
                components.simulator([])
            compat = src / 'sdk-compat.json'
            compat.write_text('{"abi":"4.7.0"}')
            with self.assertRaisesRegex(ValueError, 'ABI'):
                components.simulator([])
            run.assert_not_called()
            lock = json.loads((components.sdk_root() / 'contract/lock.json').read_bytes())
            compat.write_text(json.dumps({'abi': lock['abi']}))
            args = ['--profile', 'lckfb-s3', '--app', 'two words.ast']
            self.assertEqual(components.simulator(args), 0)
            run.assert_called_once_with(['node', str(cli), *args])

    def test_streamed_firmware_mirror_and_cache(self):
        image = b'valid-image'
        record = dict(file='example.bin', bytes=len(image), sha256=hashlib.sha256(image).hexdigest(),
                      url='https://fixture.invalid/1', mirrors=['https://fixture.invalid/2'])
        with tempfile.TemporaryDirectory() as d, patch('urllib.request.build_opener') as opener:
            root = Path(d)
            get = opener.return_value.open
            get.side_effect = [io.BytesIO(image + b'excess'), io.BytesIO(image)]
            target = components.fetch(record, root)
            self.assertEqual(target.read_bytes(), image)
            self.assertEqual(components.fetch(record, root), target)
            self.assertEqual(get.call_count, 2)
            target.write_bytes(b'old')
            get.side_effect = [io.BytesIO(b'x' * len(image)), io.BytesIO(image[:-1])]
            with self.assertRaisesRegex(RuntimeError, 'mismatch'):
                components.fetch(record, root)
            self.assertEqual(target.read_bytes(), b'old')
            self.assertEqual(list(root.iterdir()), [target])

    def fixture(self, root, members=None):
        (root / 'contract').mkdir()
        (root / 'contract/lock.json').write_text('{"abi":"3.7.0"}')
        out = root / 'out'
        out.mkdir()
        (out / 'release.json').write_text('{"abi":"3.7.0"}')
        bundles = root / 'bundles'
        bundles.mkdir()
        archive = bundles / 'kit.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            for name, data in (
                members
                or {'firmware/board.bin': b'firmware', 'simulator/aster-sim.exe': b'simulator'}
            ).items():
                z.writestr(name, data)
        family = {
            'schema': 1,
            'family': 'test',
            'sdk_tag': 'sdk-test',
            'abi': '3.7.0',
            'components': {
                'firmware': {
                    'abi': '3.7.0',
                    'revision': 'a' * 40,
                    'images': {
                        'board': {
                            'path': 'firmware/board.bin',
                            'sha256': hashlib.sha256(b'firmware').hexdigest(),
                        }
                    },
                },
                'simulator': {'abi': '3.7.0', 'revision': 'b' * 40},
            },
            'payloads': {
                'windows-x64': {
                    'file': 'kit.zip',
                    'format': 'zip',
                    'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                }
            },
        }
        (root / 'contract/release-family.json').write_text(json.dumps(family))
        return out, bundles, archive

    def test_pinned_payload_and_component_versions_are_carried(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out, bundles, _ = self.fixture(root)
            stage(root, out, 'windows-x64', root / 'cache', bundles)
            self.assertEqual((out / 'firmware/board.bin').read_bytes(), b'firmware')
            info = json.loads((out / 'release.json').read_text())
            self.assertEqual(
                info['development_kit']['components']['firmware']['revision'], 'a' * 40
            )

    def test_stale_payload_is_rejected_before_extracting(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out, bundles, archive = self.fixture(root)
            archive.write_bytes(archive.read_bytes() + b'changed')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                stage(root, out, 'windows-x64', root / 'cache', bundles)
            self.assertFalse((out / 'firmware').exists())

    def test_archive_cannot_overwrite_sdk_tools_or_escape_root(self):
        for name in ['tools/aster.py', 'firmware/../../escape', 'simulator/..\\escape']:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                out, bundles, _ = self.fixture(root, {name: b'bad'})
                with self.assertRaisesRegex(ValueError, 'Unsafe development kit member'):
                    stage(root, out, 'windows-x64', root / 'cache', bundles)

    def test_wrong_board_image_is_rejected_even_in_valid_outer_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out, bundles, _ = self.fixture(
                root,
                {'firmware/board.bin': b'wrong board', 'simulator/aster-sim.exe': b'simulator'},
            )
            with self.assertRaisesRegex(ValueError, 'firmware image checksum mismatch'):
                stage(root, out, 'windows-x64', root / 'cache', bundles)
