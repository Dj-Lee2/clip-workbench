"""Cross-platform API orchestration tests, not native CapCut open tests."""
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from clipworkbench.server import create_app


class CapCutCopyOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.app=create_app(self.root/'workspace',allowed_hosts={'testserver'})
        self.client=TestClient(self.app)
        self.addCleanup(self.client.close)
        self.addCleanup(lambda:self.app.state.executor.shutdown(wait=True,cancel_futures=True))
        self.auth={'X-Clip-Token':self.client.get('/api/session').json()['token']}
        self.jobid='a'*32
        self.app.state.store.save_job({'id':self.jobid,'status':'completed','created_at':'2026-11-07T00:00:00Z','title':'synthetic ownership fixture'})
        self.destination=self.root/'drafts';self.destination.mkdir()
        self.app.state.store.setting('capcut_dir',str(self.destination))
        self.source=self.root/'workspace/jobs'/self.jobid/'capcut'
        self.source.mkdir(parents=True)
        (self.source/'draft_content.json').write_text('{}')

    def post(self):
        # Only server.os is replaced; the actual pathlib platform remains Linux.
        with patch('clipworkbench.server.os',SimpleNamespace(name='nt')):
            return self.client.post(f'/api/jobs/{self.jobid}/install-capcut',headers=self.auth,json={})

    def test_racing_destination_is_never_removed(self):
        mkdir=Path.mkdir
        def race(path,*args,**kwargs):
            if path.parent==self.destination:
                mkdir(path)
                (path/'existing-user-file.txt').write_text('preserve me')
                raise FileExistsError(str(path))
            return mkdir(path,*args,**kwargs)
        with patch.object(Path,'mkdir',race),patch('clipworkbench.server.shutil.rmtree') as remove:
            response=self.post()
        self.assertEqual(response.status_code,500)
        remove.assert_not_called()
        files=list(self.destination.glob('*/existing-user-file.txt'))
        self.assertEqual(len(files),1)
        self.assertEqual(files[0].read_text(),'preserve me')

    def test_relocation_failure_cleans_only_new_child(self):
        sentinel=self.destination/'existing-project';sentinel.mkdir()
        (sentinel/'keep.txt').write_text('do not touch')
        with patch('clipworkbench.capcut.relocate_project',side_effect=RuntimeError('synthetic failure')):
            response=self.post()
        self.assertEqual(response.status_code,500)
        self.assertEqual(list(self.destination.iterdir()),[sentinel])
        self.assertEqual((sentinel/'keep.txt').read_text(),'do not touch')

    def test_copy_does_not_touch_existing_project(self):
        sentinel=self.destination/'existing-project';sentinel.mkdir()
        (sentinel/'keep.txt').write_text('do not touch')
        with patch('clipworkbench.capcut.relocate_project') as relocate:
            response=self.post()
        self.assertEqual(response.status_code,200)
        target=Path(response.json()['path'])
        self.assertEqual((target/'draft_content.json').read_text(),'{}')
        self.assertEqual((sentinel/'keep.txt').read_text(),'do not touch')
        relocate.assert_called_once_with(target)


if __name__=='__main__':
    unittest.main()
