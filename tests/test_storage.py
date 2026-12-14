import tempfile
import unittest
from pathlib import Path

from clipworkbench.storage import Store


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_persistence_and_library_deduplication(self):
        record = {"id": "2q3VqV3fINM", "title": "참고 영상", "view_count": 42, "collected_at": "2026-11-07T00:00:00Z"}
        self.store.save_video(record)
        self.store.save_video(record)
        other = Store(Path(self.tmp.name))
        self.assertEqual(other.library(), [record])
        self.assertEqual(len(other.history(record["id"])), 1)
        self.store.save_video({**record, "view_count": 49, "collected_at": "2026-11-07T01:00:00Z"})
        self.assertEqual(len(self.store.history(record["id"])), 2)
        self.assertEqual(self.store.library()[0]["view_count"], 49)

    def test_unknown_not_zero_and_delete_history(self):
        r = {"id": "2q3VqV3fINM", "title": "참고", "view_count": None, "collected_at": "2026-11-07T00:00:00Z"}
        self.store.save_video(r)
        self.assertIsNone(self.store.history(r["id"])[0]["view_count"])
        self.store.remove_video(r["id"])
        self.assertEqual(self.store.library(), [])
        self.assertEqual(self.store.history(r["id"]), [])

    def test_asset_metadata_and_settings(self):
        asset = {"id": "a" * 32, "name": "내 영상.mp4", "path": "assets/abc.mp4"}
        self.store.save_asset(asset)
        self.assertEqual(self.store.asset(asset["id"]), asset)
        self.assertIsNone(self.store.asset("missing"))
        self.store.setting("capcut_dir", "C:/CapCut Drafts")
        self.assertEqual(self.store.setting("capcut_dir"), "C:/CapCut Drafts")

    def test_presets_survive_and_jobs_interrupted_only_on_request(self):
        presets = self.store.presets()
        self.assertGreaterEqual(len(presets), 2)
        self.store.save_job({"id": "b" * 32, "status": "running", "created_at": "2026-11-07T00:00:00Z"})
        self.assertEqual(Store(Path(self.tmp.name)).job("b" * 32)["status"], "running")
        self.store.interrupt_jobs()
        self.assertEqual(self.store.job("b" * 32)["status"], "failed")
        self.assertEqual(Store(Path(self.tmp.name)).presets(), presets)


if __name__ == "__main__":
    unittest.main()
