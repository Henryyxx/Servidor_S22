import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools.backup_control_center_data import create_snapshot, prune_snapshots
from tools.restore_control_center_data import restore_to, verify_snapshot


class DataBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.data_dir = self.root / "private-data"
        self.data_dir.mkdir()
        self.backup_root = self.root / "backups"
        database = sqlite3.connect(self.data_dir / "control-center.sqlite3")
        database.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        database.execute("INSERT INTO sample VALUES ('snapshot-value')")
        database.commit()
        database.close()
        (self.data_dir / "secret_key").write_text("t" * 64 + "\n", encoding="ascii")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_snapshot_contains_consistent_database_and_session_key(self):
        snapshot = create_snapshot(self.data_dir, self.backup_root)

        database = sqlite3.connect(snapshot / "control-center.sqlite3")
        row = database.execute("SELECT value FROM sample").fetchone()
        database.close()
        self.assertEqual(row[0], "snapshot-value")
        self.assertEqual((snapshot / "secret_key").read_text(encoding="ascii"), "t" * 64 + "\n")

    def test_snapshot_permissions_are_private_on_posix(self):
        snapshot = create_snapshot(self.data_dir, self.backup_root)

        if os.name == "posix":
            self.assertEqual(snapshot.stat().st_mode & 0o777, 0o700)
            self.assertEqual((snapshot / "control-center.sqlite3").stat().st_mode & 0o777, 0o600)
            self.assertEqual((snapshot / "secret_key").stat().st_mode & 0o777, 0o600)

    def test_prune_keeps_last_seven_snapshots(self):
        for i in range(9):
            snap = self.backup_root / f"control-center-2026010{i}T000000000000"
            snap.mkdir(parents=True)
        pruned = prune_snapshots(self.backup_root, keep=7)
        self.assertEqual(len(pruned), 2)
        remaining = sorted(p.name for p in self.backup_root.glob("control-center-*"))
        self.assertEqual(len(remaining), 7)
        self.assertNotIn("control-center-20260100T000000000000", remaining)

    def test_restore_to_temp_verifies_snapshot(self):
        snapshot = create_snapshot(self.data_dir, self.backup_root)
        dest = self.root / "restored"
        restored = restore_to(snapshot, dest)
        self.assertTrue((restored / "control-center.sqlite3").is_file())
        info = verify_snapshot(restored)
        self.assertIn("sample", info["tables"])
        # Los datos vivos no se tocaron: el archivo original sigue intacto.
        self.assertEqual((self.data_dir / "secret_key").read_text(encoding="ascii"), "t" * 64 + "\n")

    def test_missing_session_key_does_not_leave_partial_snapshot(self):
        (self.data_dir / "secret_key").unlink()

        with self.assertRaises(FileNotFoundError):
            create_snapshot(self.data_dir, self.backup_root)

        self.assertEqual(list(self.backup_root.glob("control-center-*")), [])


if __name__ == "__main__":
    unittest.main()
