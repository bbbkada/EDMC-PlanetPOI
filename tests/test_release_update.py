import importlib
from io import BytesIO
from pathlib import Path
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile


def import_updater():
    modules = {name: ModuleType(name) for name in (
        "myNotebook", "plug", "requests", "config", "ttkHyperlinkLabel",
    )}
    modules["config"].config = SimpleNamespace(get_str=lambda key: "1")
    modules["ttkHyperlinkLabel"].HyperlinkLabel = object
    modules["requests"].codes = SimpleNamespace(ok=200)
    modules["requests"].get = Mock()
    with patch.dict("sys.modules", modules):
        return importlib.import_module("PlanetPOI.release")


release = import_updater()


class ReleaseUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.plugins = Path(temp.name) / "plugins"
        self.active = self.plugins / "EDMC-PlanetPOI-main"
        package = self.active / "PlanetPOI"
        package.mkdir(parents=True)
        (package / "release.py").write_text("original = True", encoding="utf-8")
        self.old_entry = b"def plugin_start3(path): return 'old'"
        (self.active / "load.py").write_bytes(self.old_entry)
        (self.active / "poi.json").write_bytes(b"legacy data")
        release.Release.plugin_start(str(self.active))
        release.Release.installed = False
        self.widget = object.__new__(release.Release)
        self.widget.latest = {"tag_name": "v2.0.0"}
        self.new_entry = b"def plugin_start3(path): return 'new'"
        self.set_archive(self.new_entry)

    def set_archive(self, entry):
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("EDMC-PlanetPOI-2/load.py", entry)
            archive.writestr("EDMC-PlanetPOI-2/PlanetPOI/release.py", "new = True")
            archive.writestr("EDMC-PlanetPOI-2/poi.json", "must not replace legacy data")
        release.requests.get.reset_mock()
        release.requests.get.return_value = SimpleNamespace(status_code=200, content=data.getvalue())

    def assert_original_active(self):
        self.assertEqual((self.active / "load.py").read_bytes(), self.old_entry)
        self.assertEqual((self.active / "poi.json").read_bytes(), b"legacy data")

    def test_duplicate_aborts_before_download(self):
        duplicate = self.plugins / "another-folder-name"
        (duplicate / "PlanetPOI").mkdir(parents=True)
        (duplicate / "PlanetPOI" / "release.py").touch()
        (duplicate / "load.py").touch()
        self.assertFalse(self.widget.installer())
        release.requests.get.assert_not_called()
        self.assertIn(duplicate.name, self.widget.install_error)
        self.assert_original_active()

    def test_invalid_release_leaves_original(self):
        self.set_archive(b"def plugin_start3(")
        self.assertFalse(self.widget.installer())
        self.assert_original_active()
        self.assertEqual(list(self.plugins.iterdir()), [self.active])

    def test_partial_staging_copy_leaves_original(self):
        def fail_during_merge(source, destination, **kwargs):
            (Path(destination) / "load.py").write_bytes(self.new_entry)
            raise OSError("simulated copy failure")

        with patch.object(release, "_copy_merge_tree", side_effect=fail_during_merge):
            self.assertFalse(self.widget.installer())
        self.assert_original_active()
        self.assertEqual(list(self.plugins.iterdir()), [self.active])

    def test_failed_publish_rolls_back_original(self):
        rename = release.os.rename

        def fail_during_publish(source, destination):
            if Path(destination) == self.active and not str(source).endswith(".disabled"):
                raise PermissionError("simulated locked directory")
            return rename(source, destination)

        with patch.object(release.os, "rename", side_effect=fail_during_publish):
            self.assertFalse(self.widget.installer())
        self.assert_original_active()
        self.assertEqual(list(self.plugins.iterdir()), [self.active])

    def test_rollback_failure_keeps_disabled_original_and_reports_its_path(self):
        rename = release.os.rename

        def fail_to_access_active(source, destination):
            if Path(destination) == self.active:
                raise PermissionError("simulated locked directory")
            return rename(source, destination)

        with patch.object(release.os, "rename", side_effect=fail_to_access_active):
            self.assertFalse(self.widget.installer())
        backup, = self.plugins.iterdir()
        self.assertTrue(backup.name.endswith(".disabled"))
        self.assertEqual((backup / "load.py").read_bytes(), self.old_entry)
        self.assertEqual((backup / "poi.json").read_bytes(), b"legacy data")
        self.assertIn(str(backup), self.widget.install_error)

    def test_success_preserves_active_folder_legacy_data_and_rollback(self):
        older = self.plugins / "EDMC-PlanetPOI.1.0.disabled"
        (older / "PlanetPOI").mkdir(parents=True)
        (older / "PlanetPOI" / "release.py").touch()
        (older / "load.py").touch()
        (older / "poi.json").write_bytes(b"legacy data")
        distinct = self.plugins / "EDMC-PlanetPOI.0.9.disabled"
        distinct.mkdir()
        (distinct / "poi.json").write_bytes(b"distinct old POIs")
        self.assertTrue(self.widget.installer())
        self.assertEqual((self.active / "load.py").read_bytes(), self.new_entry)
        self.assertEqual((self.active / "poi.json").read_bytes(), b"legacy data")
        self.assertFalse(older.exists())
        self.assertEqual((distinct / "poi.json").read_bytes(), b"distinct old POIs")
        backup, = [entry for entry in self.plugins.iterdir() if entry not in (self.active, distinct)]
        self.assertTrue(backup.name.endswith(".disabled"))
        self.assertEqual((backup / "load.py").read_bytes(), self.old_entry)
