import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PlanetPOI import poi_manager as storage


def pois(number):
    return [{"type": "poi", "system": "Sol", "body": "Moon", "description": str(number)}]


class PoiStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.legacy = root / "plugins" / "PlanetPOI" / "poi.json"
        self.legacy.parent.mkdir(parents=True)
        self.active = root / "data" / "PlanetPOI" / "poi.json"
        self.configure()

    def configure(self):
        storage.set_poi_file(self.active, self.legacy)

    def test_new_install_and_copy_legacy_only_when_needed(self):
        self.assertEqual(storage.load_pois(), [])
        self.assertFalse(self.active.exists())
        self.legacy.write_bytes(b'[{"type":"folder","name":"Old","children":[{"body":"HIP 36601 C 3 b"}]}]')
        original = self.legacy.read_bytes()
        loaded = storage.load_pois()
        self.assertEqual(loaded[0]["children"][0]["system"], "HIP 36601")
        self.assertEqual(self.active.read_bytes(), original)
        storage.save_pois(pois(1))
        self.assertEqual(self.legacy.read_bytes(), original)
        self.configure()
        self.assertEqual(storage.load_pois(), pois(1))

    def test_rotates_five_distinct_previous_versions_and_skips_unchanged_saves(self):
        storage.load_pois()
        for version in range(9):
            storage.save_pois(pois(version))
        snapshots = lambda: sorted(storage.backup_directory().glob("*.json"), reverse=True)
        initial = snapshots()
        storage.save_pois([dict(reversed(list(pois(8)[0].items())))])
        self.assertEqual(snapshots(), initial)
        self.assertEqual([storage.read_poi_file(p) for p in initial], [pois(i) for i in (7, 6, 5, 4, 3)])
        storage.save_pois(pois(6))
        storage.save_pois(pois(9))
        self.assertEqual([storage.read_poi_file(p) for p in snapshots()], [pois(i) for i in (6, 8, 7, 5, 4)])

    def test_corrupt_current_is_not_overwritten_until_explicit_restore(self):
        storage.load_pois()
        storage.save_pois(pois(1))
        storage.save_pois(pois(2))
        backup, = storage.backup_directory().glob("*.json")
        damaged = b"[truncated"
        self.active.write_bytes(damaged)
        self.configure()
        with self.assertRaises(storage.PoiStorageError):
            storage.load_pois()
        with self.assertRaises(storage.PoiStorageError):
            storage.save_pois([])
        with self.assertRaises(storage.PoiStorageError):
            storage.export_pois(self.active, [])
        self.assertEqual(self.active.read_bytes(), damaged)
        self.assertEqual(storage.restore_pois(backup), pois(1))
        self.assertEqual(storage.load_pois(), pois(1))
        preserved, = self.active.parent.glob("poi-damaged-*.json")
        self.assertEqual(preserved.read_bytes(), damaged)

    def test_missing_primary_with_backups_does_not_reimport_legacy(self):
        self.legacy.write_text("[]", encoding="utf-8")
        storage.load_pois()
        storage.save_pois(pois(1))
        self.active.unlink()
        self.configure()
        with self.assertRaises(storage.PoiStorageError):
            storage.load_pois()
        with self.assertRaises(storage.PoiStorageError):
            storage.save_pois(pois(2))
        self.assertFalse(self.active.exists())

    def test_invalid_restore_and_external_change_preserve_data(self):
        storage.load_pois()
        storage.save_pois(pois(1))
        self.legacy.write_text('{"not": "a list"}', encoding="utf-8")
        with self.assertRaises(storage.PoiStorageError):
            storage.restore_pois(self.legacy)
        self.assertEqual(storage.read_poi_file(self.active), pois(1))
        self.active.write_text(json.dumps(pois(2)), encoding="utf-8")
        with self.assertRaises(storage.PoiStorageError):
            storage.save_pois(pois(3))
        self.assertEqual(storage.read_poi_file(self.active), pois(2))

    def test_failed_replace_keeps_original_and_removes_temp_file(self):
        storage.load_pois()
        storage.save_pois(pois(1))
        real_replace = storage.os.replace

        def fail_primary(source, destination):
            if destination == self.active:
                raise PermissionError("simulated write failure")
            return real_replace(source, destination)

        with patch.object(storage.os, "replace", side_effect=fail_primary):
            with self.assertRaises(storage.PoiStorageError):
                storage.save_pois(pois(2))
        self.assertEqual(storage.read_poi_file(self.active), pois(1))
        self.assertFalse(list(self.active.parent.glob(".poi-*")))
        storage.save_pois(pois(2))
        self.assertEqual(storage.read_poi_file(self.active), pois(2))
