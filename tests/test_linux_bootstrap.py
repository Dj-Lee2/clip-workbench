"""Bootstrap boundary tests; real extracted installation is a separate gate."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import bootstrap_linux as bootstrap


class LinuxBootstrapTests(unittest.TestCase):
    def test_installer_clears_unrelated_python_and_pip_config(self):
        with patch.dict(os.environ, {'PIP_TARGET': 'unrelated', 'PIP_EXTRA_INDEX_URL': 'https://invalid.example', 'PYTHONPATH': '/unrelated', 'PYTHONHOME': '/unrelated', 'VIRTUAL_ENV': '/other', 'DISPLAY': ':0', 'HTTPS_PROXY': 'http://localhost:9'}):
            env = bootstrap.installer_env()
        self.assertEqual(env['PIP_CONFIG_FILE'], os.devnull)
        self.assertEqual(env['DISPLAY'], ':0')
        self.assertEqual(env['HTTPS_PROXY'], 'http://localhost:9')
        for key in ('PIP_TARGET', 'PIP_EXTRA_INDEX_URL', 'PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV'):
            self.assertNotIn(key, env)

    def test_lock_contains_fixed_versions_and_not_windows_dependencies(self):
        root = Path(__file__).resolve().parents[1]
        packages = bootstrap.locked_versions(root / 'requirements-linux.lock')
        self.assertEqual(packages['pycapcut'], '0.0.4')
        self.assertEqual(packages['fastapi'], '0.162.1')
        self.assertNotIn('comtypes', packages)
        self.assertNotIn('uiautomation', packages)
        self.assertGreater(len(packages), 10)

    def test_check_mode_cannot_install_or_request_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'requirements-linux.lock').write_text('example==1.0\n')
            with patch.object(bootstrap.subprocess, 'run') as run, patch('builtins.input') as ask:
                with self.assertRaisesRegex(RuntimeError, '준비되지'):
                    bootstrap.prepare(root, consent=True, check_only=True)
                run.assert_not_called()
                ask.assert_not_called()
            self.assertFalse((root / '.venv').exists())

    def test_noninteractive_requires_explicit_install_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'requirements-linux.lock').write_text('example==1.0\n')
            with patch.object(bootstrap.sys.stdin, 'isatty', return_value=False), patch.object(bootstrap.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, '동의'):
                    bootstrap.prepare(root, consent=False, check_only=False)
                run.assert_not_called()
            self.assertFalse((root / '.venv').exists())

    def test_environment_symlink_is_rejected_without_target_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'app'; root.mkdir()
            target = Path(tmp) / 'other'; target.mkdir()
            (root / 'requirements-linux.lock').write_text('example==1.0\n')
            (root / '.venv').symlink_to(target, target_is_directory=True)
            with patch.object(bootstrap.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, '바로가기'):
                    bootstrap.prepare(root, consent=True, check_only=False)
                run.assert_not_called()
            self.assertEqual(list(target.iterdir()), [])

    def test_incomplete_environment_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'requirements-linux.lock').write_text('example==1.0\n')
            environment = root / '.venv'; environment.mkdir()
            sentinel = environment / 'keep'; sentinel.write_text('untouched')
            with patch.object(bootstrap.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, '정상 가상환경'):
                    bootstrap.prepare(root, consent=True, check_only=False)
                run.assert_not_called()
            self.assertEqual(sentinel.read_text(), 'untouched')

    def test_existing_environment_cannot_redirect_install_into_system_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'requirements-linux.lock').write_text('example==1.0\n')
            environment = root / '.venv'; (environment / 'bin').mkdir(parents=True)
            (environment / 'pyvenv.cfg').write_text('synthetic broken environment')
            (environment / 'bin/python').touch()
            fake = subprocess.CompletedProcess([], 0, json.dumps({'prefix': '/usr', 'base_prefix': '/usr', 'version': [3, 13]}), '')
            with patch.object(bootstrap, 'ready', return_value=False), patch.object(bootstrap.subprocess, 'run', return_value=fake) as run:
                with self.assertRaisesRegex(RuntimeError, '전용'):
                    bootstrap.prepare(root, consent=True, check_only=False)
                self.assertEqual(run.call_count, 1)
                self.assertNotIn('pip', run.call_args.args[0])

    def test_ready_requires_real_imports_versions_and_expected_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            python = root / 'bin/python'; python.parent.mkdir(); python.touch()
            lock = root / 'test.lock'; lock.write_text('example==1.0\n')
            def result(prefix, packages, version=(3, 13)):
                return subprocess.CompletedProcess([], 0, json.dumps({'prefix': prefix, 'packages': packages, 'version': version}), '')
            for prefix, packages, version, expected in [(str(root), {'example': '1.0'}, (3, 13), True), ('/usr', {'example': '1.0'}, (3, 13), False), (str(root), {'example': '2.0'}, (3, 13), False), (str(root), {'example': '1.0'}, (3, 10), False)]:
                with self.subTest(prefix=prefix, packages=packages, version=version), patch.object(bootstrap.subprocess, 'run', return_value=result(prefix, packages, version)) as run:
                    self.assertEqual(bootstrap.ready(python, lock), expected)
                    self.assertIn('-I', run.call_args.args[0])

    def test_argument_validation_and_headless_settings(self):
        args = bootstrap.parse_args(['--yes', '--no-browser', '--port', '9876', '--data-dir', 'custom'])
        self.assertTrue(args.yes)
        self.assertTrue(args.no_browser)
        self.assertEqual(args.port, 9876)
        self.assertEqual(args.data_dir, Path('custom'))
        for argv in (['--port', '-1'], ['--port', '65536'], ['--check', '--install-only'], ['--host', '0.0.0.0']):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                bootstrap.parse_args(argv)


if __name__ == '__main__':
    unittest.main()
