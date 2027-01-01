"""
这个文件实现什么功能：验证用户注册时数据库异常的映射与事务回滚，防止把数据库故障误报成用户名冲突。
它负责什么：用隔离的假数据库连接分别注入唯一约束冲突、SQLite 运行故障与未知异常，检查普通用户名注册的返回值和 rollback 调用。
它不负责什么：不启动 HTTP 服务、不进行压力测试，也不验证真实磁盘满或网络文件系统故障。
对外暴露什么：RegistrationFailureSemanticsTests，可供 unittest discover 自动发现。
依赖哪些关键模块：unittest、unittest.mock、sqlite3、backend.auth。
"""
import sqlite3
import unittest
from unittest.mock import Mock, patch

from backend import auth


class RegistrationFailureSemanticsTests(unittest.TestCase):
    def register_with_error(self, error):
        fake_connection = Mock()
        fake_connection.execute.side_effect = error
        with patch.object(auth, "DB_CONN", fake_connection), patch.object(auth, "hash_password", return_value="test-only-hash"):
            try:
                result = auth.register_user("new_member", "TestOnly_12345!")
            finally:
                # 未知异常会继续向上抛出，因此先在 finally 中确认已经 rollback，避免连接遗留未结束事务。
                fake_connection.execute.assert_called_once()
                fake_connection.commit.assert_not_called()
                fake_connection.rollback.assert_called_once_with()
        return result

    def test_unique_username_conflict_returns_409(self):
        result = self.register_with_error(sqlite3.IntegrityError("UNIQUE constraint failed: users.username"))
        self.assertEqual(result, (None, "用户名已存在", 409))

    def test_sqlite_runtime_error_returns_503_without_claiming_duplicate(self):
        result = self.register_with_error(sqlite3.OperationalError("database is locked"))
        self.assertEqual(result, (None, "注册暂时不可用，请稍后再试", 503))

    def test_unexpected_failure_rolls_back_and_propagates(self):
        error = RuntimeError("intentional unexpected failure")
        with self.assertRaises(RuntimeError) as context:
            self.register_with_error(error)
        self.assertIs(context.exception, error)

    def test_invalid_input_never_touches_database(self):
        with patch.object(auth, "DB_CONN", Mock()) as fake_connection, patch.object(auth, "hash_password") as fake_hash:
            result = auth.register_user("x", "short")
        self.assertIsNone(result[0])
        self.assertEqual(result[2], 400)
        fake_connection.execute.assert_not_called()
        fake_hash.assert_not_called()


if __name__ == "__main__":
    unittest.main()
