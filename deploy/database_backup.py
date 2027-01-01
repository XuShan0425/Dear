#!/usr/bin/env python3
"""
这个文件实现什么功能：为 Dear 的 SQLite 数据库提供在线一致性备份、完整性校验、保留轮转与停服恢复。
它负责什么：用 SQLite 在线备份 API 把运行中的数据库复制到同目录临时文件，校验完整性及 Dear 核心表后再原子发布；恢复前先校验备份，覆盖已有目标时隔离旧库及 WAL/SHM/journal 旁文件。
它不负责什么：不启动或停止 Dear 服务、不备份外部模型/腾讯/GitHub 数据、不做异地复制或加密备份介质、不清理保留期外的隔离旧库；恢复只允许在服务停止后由运维执行。
对外暴露什么：backup_database、verify_database、restore_database、BackupError，以及命令行入口 main()。
依赖哪些关键模块：标准库 argparse、datetime、os、pathlib、re、secrets、sqlite3、sys、uuid。
"""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import uuid

CORE_TABLES = frozenset({
    "users", "sessions", "admin_users", "admin_sessions",
    "conversations", "messages", "risk_events",
    "wechat_links", "wechat_qr_challenges", "wechat_inbound", "wechat_outbox",
    "schema_migrations",
})
_BACKUP_NAME_RE = re.compile(r"^dear-[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}\.db$")


class BackupError(RuntimeError):
    """备份或恢复无法安全完成；消息不包含聊天内容或数据库业务行。"""


def _utc_stamp(timestamp=None) -> str:
    value = datetime.now(timezone.utc) if timestamp is None else timestamp
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _readonly_connect(path: Path):
    # 为什么用 mode=ro：备份/校验绝不能顺带创建或修改源库；在线备份依靠 SQLite 的一致读快照。
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30.0)


def _fsync_file(path: Path) -> None:
    # 目标始终是本工具刚写出的临时/暂存文件。Windows 的 os.fsync 对只读句柄会报 EBADF，因此以可写方式打开但不写入。
    with path.open("rb+") as handle:
        os.fsync(handle.fileno())


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    # 目录 fsync 让 rename 在掉电后更可能持久；个别文件系统不支持时不能把已完成备份误报为失败。
    try:
        handle = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def _private_chmod(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        # Windows 或非典型挂载点可能不支持完整 POSIX 位；目录权限/umask 仍提供保护，不因此丢弃已校验备份。
        if os.name != "nt":
            raise


def verify_database(path, *, require_tables=True):
    """只读执行 integrity_check，并确认当前 Dear 版本的核心表存在。"""
    source = Path(path)
    if not source.is_file():
        raise BackupError(f"数据库文件不存在: {source}")
    connection = None
    try:
        connection = _readonly_connect(source)
        rows = connection.execute("PRAGMA integrity_check").fetchall()
        messages = [str(row[0]) for row in rows]
        if messages != ["ok"]:
            raise BackupError("SQLite integrity_check 未通过: " + "; ".join(messages[:5]))
        if require_tables:
            tables = {
                str(row[0]) for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            missing = sorted(CORE_TABLES - tables)
            if missing:
                raise BackupError("不是完整的 Dear 数据库，缺少表: " + ", ".join(missing))
        return {"path": str(source), "integrity": "ok", "bytes": source.stat().st_size}
    except sqlite3.Error as exc:
        raise BackupError(f"无法读取或校验 SQLite 数据库: {exc}") from exc
    finally:
        if connection is not None:
            connection.close()


def _copy_sqlite(source: Path, destination: Path) -> None:
    """从只读源一致地复制到不存在的新文件；调用方负责临时文件清理和最终校验。"""
    source_connection = None
    destination_connection = None
    try:
        source_connection = _readonly_connect(source)
        destination_connection = sqlite3.connect(str(destination), timeout=30.0)
        source_connection.backup(destination_connection, pages=0, sleep=0.05)
        # 为什么把目标设为 DELETE 日志：备份发布后应是单个自包含文件，不能把源库可能存在的 WAL 旁文件一并依赖。
        destination_connection.execute("PRAGMA journal_mode=DELETE").fetchone()
        destination_connection.commit()
    except sqlite3.Error as exc:
        raise BackupError(f"SQLite 复制失败: {exc}") from exc
    finally:
        if destination_connection is not None:
            destination_connection.close()
        if source_connection is not None:
            source_connection.close()


def _prune_backups(directory: Path, keep: int):
    candidates = [
        item for item in directory.iterdir()
        if _BACKUP_NAME_RE.fullmatch(item.name) and item.is_file() and not item.is_symlink()
    ]
    candidates.sort(key=lambda item: item.name, reverse=True)
    removed = []
    for old in candidates[keep:]:
        try:
            old.unlink()
        except OSError as exc:
            raise BackupError(f"新备份已生成，但清理旧备份失败: {exc}") from exc
        removed.append(str(old))
    return removed


def backup_database(source, backup_dir, *, keep=14, timestamp=None):
    """对一个正在使用的 Dear SQLite 做在线备份；保留最近 keep 份本工具生成的备份。"""
    if not isinstance(keep, int) or isinstance(keep, bool) or not (1 <= keep <= 10000):
        raise BackupError("keep 必须是 1..10000 的整数")
    source_path = Path(source)
    if not source_path.is_file():
        raise BackupError(f"源数据库不存在或不是普通文件: {source_path}")
    directory = Path(backup_dir)
    existed = directory.exists()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not existed:
            os.chmod(directory, 0o700)
    except OSError as exc:
        raise BackupError(f"无法准备备份目录: {exc}") from exc
    if not directory.is_dir():
        raise BackupError(f"备份输出路径不是目录: {directory}")

    stamp = _utc_stamp(timestamp)
    for _ in range(5):
        final = directory / f"dear-{stamp}-{secrets.token_hex(4)}.db"
        if not final.exists():
            break
    else:
        raise BackupError("无法生成不冲突的备份文件名")
    temporary = directory / f".{final.name}.{uuid.uuid4().hex}.tmp"
    try:
        _copy_sqlite(source_path, temporary)
        verify_database(temporary)
        _private_chmod(temporary)
        _fsync_file(temporary)
        os.replace(temporary, final)
        _fsync_directory(directory)
    except BackupError:
        raise
    except OSError as exc:
        raise BackupError(f"发布备份文件失败: {exc}") from exc
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    removed = _prune_backups(directory, keep)
    return {"path": str(final), "bytes": final.stat().st_size, "integrity": "ok", "removed": removed}


def restore_database(backup_path, target_path, *, replace=False, timestamp=None):
    """恢复已校验的备份到目标路径；replace=True 时把旧库与旁文件移动到同目录隔离名，绝不直接删除旧库。"""
    backup = Path(backup_path)
    target = Path(target_path)
    verify_database(backup)
    if target.is_symlink():
        raise BackupError("恢复目标不能是符号链接")
    if target.exists() and not target.is_file():
        raise BackupError("恢复目标已存在且不是普通文件")
    parent = target.parent
    if not parent.is_dir():
        raise BackupError(f"恢复目标目录不存在: {parent}")
    if backup.resolve() == target.resolve(strict=False):
        raise BackupError("备份文件与恢复目标不能是同一个路径")
    sidecars = [Path(str(target) + suffix) for suffix in ("-wal", "-shm", "-journal")]
    target_present = target.exists()
    sidecars_present = any(item.exists() for item in sidecars)
    if (target_present or sidecars_present) and not replace:
        raise BackupError("恢复目标或旁文件已存在；确认服务已停止并显式传入 replace=True/--replace")

    stage = parent / f".{target.name}.restore-{uuid.uuid4().hex}.tmp"
    old_isolation = None
    try:
        _copy_sqlite(backup, stage)
        verify_database(stage)
        _private_chmod(stage)
        _fsync_file(stage)
        if target_present or sidecars_present:
            stamp = _utc_stamp(timestamp)
            old_isolation = target.with_name(target.name + ".before-restore-" + stamp + "-" + uuid.uuid4().hex[:6])
            moved = []
            try:
                if target_present:
                    os.replace(target, old_isolation)
                    moved.append((target, old_isolation))
                for sidecar in sidecars:
                    if sidecar.exists():
                        isolated_sidecar = Path(str(old_isolation) + sidecar.name[len(target.name):])
                        os.replace(sidecar, isolated_sidecar)
                        moved.append((sidecar, isolated_sidecar))
                os.replace(stage, target)
                _fsync_directory(parent)
            except Exception:
                # 为什么回滚：恢复失败时保留原服务可用状态；仅当新文件尚未原子替换到目标时把旧库及旁文件移回。
                if not target.exists() and moved:
                    for original, isolated in reversed(moved):
                        try:
                            os.replace(isolated, original)
                        except OSError:
                            pass
                raise
        else:
            os.replace(stage, target)
            _fsync_directory(parent)
    except BackupError:
        raise
    except OSError as exc:
        raise BackupError(f"恢复数据库失败，原库未被删除: {exc}") from exc
    finally:
        try:
            stage.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return {
        "target": str(target), "bytes": target.stat().st_size, "integrity": "ok",
        "previous": str(old_isolation) if old_isolation is not None else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Dear SQLite 在线备份/校验/停服恢复工具")
    commands = parser.add_subparsers(dest="command", required=True)
    backup_parser = commands.add_parser("backup", help="在线备份并轮转")
    backup_parser.add_argument("--db", required=True, help="源数据库绝对路径")
    backup_parser.add_argument("--out", required=True, help="备份目录")
    backup_parser.add_argument("--keep", type=int, default=14, help="保留最近多少份（默认 14）")
    verify_parser = commands.add_parser("verify", help="只读校验完整性及 Dear 核心表")
    verify_parser.add_argument("path", help="待校验的数据库文件")
    restore_parser = commands.add_parser("restore", help="恢复备份；执行前必须停止 Dear 服务")
    restore_parser.add_argument("--backup", required=True, help="已校验的备份文件")
    restore_parser.add_argument("--target", required=True, help="要恢复到的数据库路径")
    restore_parser.add_argument("--replace", action="store_true", help="覆盖已有目标，并把旧库移到隔离文件")
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            result = backup_database(args.db, args.out, keep=args.keep)
            print(f"BACKUP_OK path={result['path']} bytes={result['bytes']} removed={len(result['removed'])}")
        elif args.command == "verify":
            result = verify_database(args.path)
            print(f"VERIFY_OK path={result['path']} bytes={result['bytes']} integrity=ok")
        else:
            result = restore_database(args.backup, args.target, replace=args.replace)
            print(f"RESTORE_OK target={result['target']} bytes={result['bytes']} previous={result['previous']}")
    except BackupError as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
