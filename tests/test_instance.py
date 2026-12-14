import tempfile
import unittest
from pathlib import Path
from clipworkbench.instance import WorkspaceLock, WorkspaceBusy


class InstanceTests(unittest.TestCase):
    def test_duplicate_workspace_rejected_and_released(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with WorkspaceLock(root):
                with self.assertRaises(WorkspaceBusy):
                    WorkspaceLock(root)
            with WorkspaceLock(root):
                pass

    def test_independent_workspaces_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            with WorkspaceLock(Path(tmp) / 'one'), WorkspaceLock(Path(tmp) / 'two'):
                pass


if __name__ == '__main__':
    unittest.main()
