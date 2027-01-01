#!/usr/bin/env python3
"""
这个文件实现什么功能：验证 SQLite 在线备份、完整性/核心表校验、保留轮转、停服恢复隔离、失败回滚与命令行入口。
它负责什么：在临时目录中创建 Dear 核心表形状的 SQLite 样本，模拟 WAL 在线写入、旧库覆盖和原子替换失败；不读取真实用户数据库。
它不负责什么：不启动服务器、不执行 systemd timer、不验证真实挂载点/断电/异地容灾；这些属于部署验收。
对外暴露什么：unittest 测试用例 DatabaseBackupTests。
依赖哪些关键模块：contextlib、datetime、io、os、pathlib、shutil、sqlite3、tempfile、unittest、unittest.mock、deploy.database_backup。
"""

from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from deploy import database_backup as db_backup
from deploy.database_backup import BackupError, backup_database, restore_database, verify_database


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dear-backup-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.make_db(self.root / "dear.db", ["initial"])
        self.backups = self.root / "backups"
        self.base_time = datetime(2026, 12, 30, 8, 0, tzinfo=timezone.utc)

    def when(self, seconds):
        return self.base_time + timedelta(seconds=seconds)

    def make_db(self, path, rows=(), missing=()):
        path = Path(path)
        with closing(sqlite3.connect(str(path))) as connection:
            for table in sorted(db_backup.CORE_TABLES - set(missing)):
                connection.execute(f'CREATE TABLE "{table}" (id INTEGER PRIMARY KEY, payload TEXT)')
                if table == "messages":
                    connection.executemany("INSERT INTO messages(payload) VALUES (?)", [(row,) for row in rows])
            connection.commit()
        return path

    def values(self, path):
        with closing(sqlite3.connect(str(path))) as connection:
            return [row[0] for row in connection.execute("SELECT payload FROM messages ORDER BY id")]

    def test_backup_is_consistent_self_contained_and_private(self):
        result = backup_database(self.source, self.backups, timestamp=self.when(0))
        path = Path(result["path"])
        self.assertTrue(path.is_file())
        self.assertRegex(path.name, r"^dear-20261230T080000000000Z-[0-9a-f]{8}\.db$")
        self.assertEqual((result["bytes"], result["integrity"], result["removed"]), (path.stat().st_size, "ok", []))
        self.assertEqual(verify_database(path)["integrity"], "ok")
        self.assertEqual(self.values(path), ["initial"])
        with closing(sqlite3.connect(str(path))) as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        self.assertEqual(list(self.backups.glob("*.tmp")), [])
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.backups.stat().st_mode & 0o777, 0o700)

    def test_online_backup_with_committed_wal_rows_is_a_snapshot(self):
        writer = sqlite3.connect(str(self.source))
        try:
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            writer.execute("INSERT INTO messages(payload) VALUES (?)", ("wal-committed",))
            writer.commit()
            result = backup_database(self.source, self.backups, timestamp=self.when(0))
            backup = result["path"]
            self.assertEqual(self.values(backup), ["initial", "wal-committed"])
            self.assertEqual(self.values(self.source), ["initial", "wal-committed"])
            writer.execute("INSERT INTO messages(payload) VALUES (?)", ("after-backup",))
            writer.commit()
            self.assertEqual(self.values(backup), ["initial", "wal-committed"])
            self.assertEqual(self.values(self.source), ["initial", "wal-committed", "after-backup"])
        finally:
            writer.close()
        self.assertEqual(verify_database(backup)["integrity"], "ok")

    def test_retention_keeps_newest_generated_files_and_ignores_other_files(self):
        self.backups.mkdir()
        sentinel = self.backups / "README-keep.txt"
        sentinel.write_text("not a backup", encoding="utf-8")
        results = [backup_database(self.source, self.backups, keep=2, timestamp=self.when(index)) for index in range(4)]
        self.assertEqual([len(item["removed"]) for item in results], [0, 0, 1, 1])
        self.assertEqual(Path(results[2]["removed"][0]).name, Path(results[0]["path"]).name)
        self.assertEqual(Path(results[3]["removed"][0]).name, Path(results[1]["path"]).name)
        remaining = sorted(item.name for item in self.backups.iterdir() if re.fullmatch(r"dear-.*\.db", item.name))
        self.assertEqual(remaining, sorted([Path(results[2]["path"]).name, Path(results[3]["path"]).name]))
        self.assertTrue(sentinel.is_file())
        self.assertEqual(verify_database(results[-1]["path"])["integrity"], "ok")

    def test_invalid_keep_and_missing_source_are_rejected(self):
        for keep in (0, 10001, True, "2", 1.5):
            with self.subTest(keep=keep), self.assertRaises(BackupError):
                backup_database(self.source, self.backups, keep=keep)
        with self.assertRaises(BackupError):
            backup_database(self.root / "missing.db", self.backups)
        self.assertFalse(self.backups.exists())

    def test_corrupt_or_incomplete_source_fails_without_publishing_a_backup(self):
        not_database = self.root / "not-a-database.db"
        not_database.write_bytes(b"this is not sqlite")
        with self.assertRaises(BackupError):
            verify_database(not_database)
        incomplete = self.make_db(self.root / "incomplete.db", missing=("messages", "risk_events"))
        with self.assertRaises(BackupError) as caught:
            verify_database(incomplete)
        self.assertIn("messages", str(caught.exception))
        self.assertEqual(verify_database(incomplete, require_tables=False)["integrity"], "ok")
        with self.assertRaises(BackupError) as caught:
            backup_database(incomplete, self.backups)
        self.assertIn("缺少表", str(caught.exception))
        self.assertTrue(self.backups.is_dir())
        self.assertEqual(list(self.backups.iterdir()), [])
        with self.assertRaises(BackupError):
            backup_database(not_database, self.backups)
        self.assertEqual(list(self.backups.iterdir()), [])

    def test_restore_requires_explicit_replace_and_isolates_old_database_and_sidecars(self):
        backup = backup_database(self.source, self.backups, timestamp=self.when(0))["path"]
        with closing(sqlite3.connect(str(self.source))) as connection:
            connection.execute("INSERT INTO messages(payload) VALUES (?)", ("after-backup",))
            connection.commit()
        target = self.root / "restore.db"
        shutil.copy2(self.source, target)
        old_bytes = target.read_bytes()
        for suffix in ("-wal", "-shm", "-journal"):
            Path(str(target) + suffix).write_bytes(("fake" + suffix).encode("ascii"))
        with self.assertRaises(BackupError):
            restore_database(backup, target)
        self.assertEqual(target.read_bytes(), old_bytes)
        self.assertEqual(Path(str(target) + "-wal").read_bytes(), b"fake-wal")
        result = restore_database(backup, target, replace=True, timestamp=self.when(5))
        self.assertEqual(Path(result["target"]), target)
        self.assertEqual(self.values(target), ["initial"])
        previous = Path(result["previous"])
        self.assertTrue(previous.is_file())
        self.assertIn(".before-restore-20261230T080005000000Z-", previous.name)
        for suffix in ("-wal", "-shm", "-journal"):
            self.assertEqual(Path(str(previous) + suffix).read_bytes(), ("fake" + suffix).encode("ascii"))
            self.assertFalse(Path(str(target) + suffix).exists())
        # 先检查隔离旁文件再打开旧库：SQLite 打开 WAL 库时可能正常清理/重写旁文件。
        self.assertEqual(self.values(previous), ["initial", "after-backup"])
        self.assertEqual(self.values(backup), ["initial"])
        self.assertEqual(verify_database(target)["integrity"], "ok")
        if os.name != "nt":
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        fresh = self.root / "fresh.db"
        fresh_result = restore_database(backup, fresh)
        self.assertIsNone(fresh_result["previous"])
        self.assertEqual(self.values(fresh), ["initial"])
        with self.assertRaises(BackupError):
            restore_database(backup, backup, replace=True)

    def test_failed_atomic_publish_rolls_back_original_database_and_sidecars(self):
        backup = backup_database(self.source, self.backups, timestamp=self.when(0))["path"]
        target = self.make_db(self.root / "rollback.db", ["original"])
        for suffix in ("-wal", "-shm", "-journal"):
            Path(str(target) + suffix).write_bytes(("original" + suffix).encode("ascii"))
        real_replace = db_backup.os.replace
        def flaky_replace(source, destination):
            source_path, destination_path = Path(source), Path(destination)
            if destination_path == target and source_path.name.startswith("." + target.name + ".restore-") and source_path.name.endswith(".tmp"):
                raise OSError("simulated publish failure")
            return real_replace(source, destination)
        with mock.patch.object(db_backup.os, "replace", side_effect=flaky_replace):
            with self.assertRaises(BackupError):
                restore_database(backup, target, replace=True)
        for suffix in ("-wal", "-shm", "-journal"):
            self.assertEqual(Path(str(target) + suffix).read_bytes(), ("original" + suffix).encode("ascii"))
        self.assertEqual(self.values(target), ["original"])
        leftovers = [item.name for item in self.root.iterdir() if ".restore-" in item.name or ".before-restore-" in item.name]
        self.assertEqual(leftovers, [])

    def test_cli_round_trip_reports_machine_readable_results_and_errors(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(db_backup.main(["backup", "--db", str(self.source), "--out", str(self.backups), "--keep", "2"]), 0)
        self.assertTrue(output.getvalue().startswith("BACKUP_OK path="))
        backups = list(self.backups.glob("dear-*.db"))
        self.assertEqual(len(backups), 1)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(db_backup.main(["verify", str(backups[0])]), 0)
        self.assertTrue(output.getvalue().startswith("VERIFY_OK "))
        fresh = self.root / "cli-restored.db"
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(db_backup.main(["restore", "--backup", str(backups[0]), "--target", str(fresh)]), 0)
        self.assertTrue(output.getvalue().startswith("RESTORE_OK target="))
        self.assertEqual(self.values(fresh), ["initial"])
        error = io.StringIO()
        with redirect_stderr(error):
            self.assertEqual(db_backup.main(["verify", str(self.root / "absent.db")]), 1)
        self.assertTrue(error.getvalue().startswith("ERROR: "))


if __name__ == "__main__":
    unittest.main()
