"""Catalog distribution allowlist regression, without private runtime data."""
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CATALOGS = {'clipworkbench/data/gemini-voices.json', 'clipworkbench/data/google-cloud-voices.json'}


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tools' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


class PackagingTests(unittest.TestCase):
    def fixture(self, module, root):
        for name in getattr(module, 'DOCS', {}).values(): (root / name).write_text('fixture guide')
        for name in module.TOP:
            path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('fixture')
        for tree in module.TREES: (root / tree).mkdir(exist_ok=True)
        for name in CATALOGS:
            path = root / name; path.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(ROOT / name, path)
        for name in ['clipworkbench/data/google-cloud-tts.json', 'clipworkbench/data/private.json', 'frontend/data/secret.json', 'data/secret.json', 'clipworkbench/data/nested/secret.json']:
            path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('PRIVATE-SENTINEL')

    def test_only_exact_public_catalogs_ship_on_both_platforms(self):
        for name in ['build_linux', 'build_preview']:
            module = load(name)
            with self.subTest(builder=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); self.fixture(module, root)
                with patch.object(module, 'ROOT', root):
                    entries = dict(module.selected(root) if name == 'build_linux' else module.selected())
                self.assertEqual({p for p in entries if 'data' in Path(p).parts}, CATALOGS)
                for catalog in CATALOGS: self.assertEqual(entries[catalog].read_bytes(), (ROOT / catalog).read_bytes())

    def test_missing_or_symlink_catalog_fails_packaging(self):
        for name in ['build_linux', 'build_preview']:
            module = load(name)
            with self.subTest(builder=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); self.fixture(module, root)
                path = root / sorted(CATALOGS)[0]; path.unlink()
                with patch.object(module, 'ROOT', root), self.assertRaises(RuntimeError):
                    module.selected(root) if name == 'build_linux' else module.selected()
                path.symlink_to(root / sorted(CATALOGS)[1])
                with patch.object(module, 'ROOT', root), self.assertRaises(RuntimeError):
                    module.selected(root) if name == 'build_linux' else module.selected()

    def test_symlink_catalog_directory_never_ships(self):
        for name in ['build_linux', 'build_preview']:
            module = load(name)
            with self.subTest(builder=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); self.fixture(module, root)
                directory = root / 'clipworkbench/data'; other = root / 'external'; directory.rename(other); directory.symlink_to(other)
                with patch.object(module, 'ROOT', root), self.assertRaises(RuntimeError):
                    module.selected(root) if name == 'build_linux' else module.selected()
