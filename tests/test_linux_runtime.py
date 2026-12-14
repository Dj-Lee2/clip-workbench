"""Linux platform regressions; these exercise native host paths, not Windows."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from clipworkbench import server


@unittest.skipUnless(os.name == 'posix', 'Linux/POSIX platform gate')
class LinuxRuntimeTests(unittest.TestCase):
    def test_xdg_absolute_data_home(self):
        with patch.dict(os.environ, {'XDG_DATA_HOME': '/opt/clip-user-data'}, clear=True):
            self.assertEqual(server.default_home(), Path('/opt/clip-user-data/clip-workbench'))

    def test_relative_xdg_falls_back_to_user_home(self):
        with patch.dict(os.environ, {'XDG_DATA_HOME': 'relative/path'}, clear=True):
            self.assertEqual(server.default_home(), Path.home() / '.local/share/clip-workbench')

    def test_explicit_data_home_still_wins(self):
        with patch.dict(os.environ, {'XDG_DATA_HOME': '/opt/clip-user-data', 'CLIP_WORKBENCH_HOME': '~/my-clips'}, clear=True):
            self.assertEqual(server.default_home(), Path.home() / 'my-clips')

    def test_linux_rejects_capcut_setting_without_persisting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'editor-projects'
            target.mkdir()
            app = server.create_app(root / 'data', allowed_hosts={'testserver'})
            with TestClient(app) as client:
                headers = {'X-Clip-Token': client.get('/api/session').json()['token']}
                response = client.post('/api/settings/capcut', json={'directory': str(target)}, headers=headers)
                self.assertEqual(response.status_code, 400)
                self.assertIn('ZIP', response.json()['detail'])
                self.assertIsNone(app.state.store.setting('capcut_dir'))
                self.assertEqual(list(target.iterdir()), [])

    def test_stale_windows_directory_is_not_detected_on_linux(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = server.create_app(root / 'data', allowed_hosts={'testserver'})
            app.state.store.setting('capcut_dir', str(root))
            with TestClient(app) as client:
                client.get('/api/session')
                result = client.get('/api/bootstrap').json()
                self.assertEqual(result['platform'], 'Linux')
                self.assertFalse(result['capcut_detected'])
                self.assertIsNone(result['capcut_dir'])
                self.assertEqual(result['voices'], [])
                self.assertEqual(app.state.store.setting('capcut_dir'), str(root))


if __name__ == '__main__':
    unittest.main()
