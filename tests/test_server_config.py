#!/usr/bin/env python3
"""
这个文件实现什么功能：验证服务器运行配置在开发/生产模式下的边界、拒绝原因和秘密不回显。
它负责什么：用纯内存环境映射测试 backend.server_config 的端口、并发、管理员、数据库路径、模型 URL、跨域与微信生产约束。
它不负责什么：不启动服务或连接外部平台；真实启动/信号/HTTP/备份行为由运行时、备份测试和独立冒烟覆盖。
对外暴露什么：unittest 测试用例 ServerConfigTests。
依赖哪些关键模块：unittest、pathlib、tempfile、backend.server_config。
"""

from pathlib import Path
import tempfile
import unittest

from backend.server_config import ServerConfigError, load_server_settings


class ServerConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dear-config-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = {
            "DEAR_ENV": "production",
            "ADMIN_USERNAME": "dear_admin",
            "ADMIN_PASSWORD": "S3cure-Admin-Pass-2026!",
            "COOKIE_SECURE": "true",
            "DEAR_DB_FILE": str(Path(self.temp.name) / "dear.db"),
            "API_URL": "https://api.openai.com/v1",
            "API_KEY": "test-not-a-real-key-9142",
            "MODEL_NAME": "test-model",
        }

    def env(self, **updates):
        values = dict(self.base)
        values.update(updates)
        return values

    def rejects(self, env, fragment):
        with self.assertRaises(ServerConfigError) as caught:
            load_server_settings(env)
        self.assertTrue(any(fragment in item for item in caught.exception.errors), caught.exception.errors)
        return caught.exception

    def test_development_defaults_are_backward_compatible_and_warn_without_model(self):
        settings = load_server_settings({})
        self.assertEqual((settings.mode, settings.host, settings.port), ("development", "0.0.0.0", 8080))
        self.assertEqual((settings.http_max_workers, settings.shutdown_grace_seconds), (32, 5.0))
        self.assertEqual(len(settings.warnings), 1)
        self.assertIn("模型", settings.warnings[0])
        self.assertEqual(load_server_settings({"API_URL": "custom", "API_KEY": "x", "MODEL_NAME": "m"}).warnings, ())
        self.assertEqual(load_server_settings({"CHAT_API_BASE_URL": "local-external"}).warnings, ())

    def test_valid_production_reports_no_warnings_or_secrets(self):
        settings = load_server_settings(self.env())
        self.assertEqual(settings.mode, "production")
        self.assertEqual(settings.warnings, ())
        self.assertNotIn("S3cure-Admin-Pass-2026!", repr(settings))
        self.assertNotIn("test-not-a-real-key-9142", repr(settings))

    def test_invalid_mode_host_port_workers_and_grace_are_named_errors(self):
        for key, value, fragment in (
            ("DEAR_ENV", "staging", "DEAR_ENV"),
            ("HOST", "bad host", "HOST"),
            ("HOST", " ", "HOST"),
            ("PORT", "0", "PORT"), ("PORT", "65536", "PORT"), ("PORT", "x", "PORT"),
            ("DEAR_HTTP_MAX_WORKERS", "0", "DEAR_HTTP_MAX_WORKERS"),
            ("DEAR_HTTP_MAX_WORKERS", "129", "DEAR_HTTP_MAX_WORKERS"),
            ("DEAR_HTTP_MAX_WORKERS", "2.5", "DEAR_HTTP_MAX_WORKERS"),
            ("DEAR_SHUTDOWN_GRACE_SECONDS", "nan", "DEAR_SHUTDOWN_GRACE_SECONDS"),
            ("DEAR_SHUTDOWN_GRACE_SECONDS", "inf", "DEAR_SHUTDOWN_GRACE_SECONDS"),
            ("DEAR_SHUTDOWN_GRACE_SECONDS", "0.05", "DEAR_SHUTDOWN_GRACE_SECONDS"),
            ("DEAR_SHUTDOWN_GRACE_SECONDS", "121", "DEAR_SHUTDOWN_GRACE_SECONDS"),
        ):
            with self.subTest(key=key, value=value):
                self.rejects(self.env(**{key: value}), fragment)
        settings = load_server_settings({"DEAR_HTTP_MAX_WORKERS": "128", "DEAR_SHUTDOWN_GRACE_SECONDS": "120", "PORT": "65535", "HOST": "127.0.0.1"})
        self.assertEqual((settings.http_max_workers, settings.shutdown_grace_seconds, settings.port), (128, 120.0, 65535))

    def test_production_rejects_weak_admin_and_insecure_cookie(self):
        for password in ("", "short", "a" * 129, "change_me_now", "password1234", "changeme"):
            with self.subTest(password_kind=len(password)):
                self.rejects(self.env(ADMIN_PASSWORD=password), "ADMIN_PASSWORD")
        self.rejects(self.env(ADMIN_USERNAME="Administrator1", ADMIN_PASSWORD="Administrator1"), "ADMIN_PASSWORD")
        self.rejects(self.env(ADMIN_USERNAME="bad name"), "ADMIN_USERNAME")
        self.rejects(self.env(COOKIE_SECURE="false"), "COOKIE_SECURE")
        self.assertEqual(load_server_settings(self.env(COOKIE_SECURE="TRUE")).mode, "production")

    def test_production_requires_existing_parent_and_regular_database_location(self):
        self.rejects(self.env(DEAR_DB_FILE=""), "DEAR_DB_FILE")
        self.rejects(self.env(DEAR_DB_FILE="relative/dear.db"), "绝对路径")
        self.rejects(self.env(DEAR_DB_FILE=str(Path(self.temp.name) / "missing" / "dear.db")), "上级目录不存在")
        directory = Path(self.temp.name) / "is-a-directory"
        directory.mkdir()
        self.rejects(self.env(DEAR_DB_FILE=str(directory)), "不是普通文件")
        existing = Path(self.temp.name) / "existing.db"
        existing.write_bytes(b"")
        self.assertEqual(load_server_settings(self.env(DEAR_DB_FILE=str(existing))).mode, "production")

    def test_origin_allowlist_is_exact_https_and_normalizes_trailing_slash(self):
        settings = load_server_settings(self.env(PORTAL_ALLOWED_ORIGINS="https://portal.example.test, https://other.example.test:8443/"))
        self.assertEqual(settings.mode, "production")
        for value in ("http://portal.example.test", "https://*.example.test", "https://portal.example.test/path",
                      "https://user@portal.example.test", "https://portal.example.test?x=1", "https://portal.example.test#x",
                      "https://[broken", "https://bad\\host.example.test"):
            with self.subTest(value=value):
                self.rejects(self.env(PORTAL_ALLOWED_ORIGINS=value), "PORTAL_ALLOWED_ORIGINS")

    def test_production_model_rules_allow_https_or_loopback_only(self):
        for url in ("http://api.example.test/v1", "ftp://api.example.test/v1", "https://", "https://api.example.test/v1?key=x",
                    "https://api.example.test/v1#x", "https://user:pass@api.example.test/v1", "http://[broken",
                    "https://*.example.test/v1", "https://bad\\host.example.test/v1"):
            with self.subTest(url=url):
                self.rejects(self.env(API_URL=url), "API_URL")
        for url in ("http://127.0.0.1:9000/v1", "http://localhost:9000/v1", "http://[::1]:9000/v1"):
            self.assertEqual(load_server_settings(self.env(API_URL=url)).mode, "production")
        self.rejects(self.env(API_KEY=""), "API_KEY")
        self.rejects(self.env(API_KEY="sk-xxxxxxxxxxxxx"), "API_KEY")
        self.rejects(self.env(API_KEY="password1234"), "API_KEY")
        self.rejects(self.env(MODEL_NAME=""), "MODEL_NAME")
        self.rejects(self.env(MODEL_NAME="REPLACE_WITH_YOUR_MODEL_NAME"), "MODEL_NAME")

    def test_external_reply_service_is_validated_instead_of_direct_model(self):
        env = self.env(CHAT_API_BASE_URL="https://reply.example.test/base", API_URL="", API_KEY="", MODEL_NAME="")
        self.assertEqual(load_server_settings(env).mode, "production")
        self.assertEqual(load_server_settings(self.env(CHAT_API_BASE_URL="http://127.0.0.1:8000")).mode, "production")
        self.rejects(self.env(CHAT_API_BASE_URL="http://reply.example.test"), "CHAT_API_BASE_URL")
        self.rejects(self.env(CHAT_API_BASE_URL="https://[bad"), "CHAT_API_BASE_URL")

    def test_errors_never_echo_secret_values(self):
        env = self.env(API_KEY="sk-xxxxTOP_SECRET_SENTINEL", ADMIN_PASSWORD="short")
        error = self.rejects(env, "ADMIN_PASSWORD")
        self.assertNotIn("TOP_SECRET_SENTINEL", str(error))
        self.assertNotIn("short_SECRET_SENTINEL", str(error))
        self.assertNotIn("S3cure-Admin-Pass-2026!", str(error))

    def test_retired_official_account_settings_are_rejected_in_production(self):
        # 微信已改为 OpenClaw Gateway 侧的独立技术通道；旧 WECHAT_* 哪怕配置“齐全”也不能悄悄恢复官网回调。
        self.assertEqual(load_server_settings(self.env()).mode, "production")
        retired = dict(WECHAT_APP_ID="wx1234567890", WECHAT_APP_SECRET="test-secret", WECHAT_TOKEN="testtoken",
                       WECHAT_ENCODING_AES_KEY="A" * 43, WECHAT_ENCRYPT_MODE="aes", WECHAT_ORIGINAL_ID="gh_test")
        for name in ("WECHAT_APP_ID", "WECHAT_TOKEN", "WECHAT_QR_IMAGE_BASE_URL"):
            with self.subTest(name=name):
                error = self.rejects(self.env(**{name: retired.get(name, "https://images.example.test")}), "已停用")
                self.assertIn("OpenClaw Gateway", str(error))
                self.assertNotIn("testtoken", str(error))
        self.rejects(self.env(**retired), "已停用")
        self.rejects(self.env(WECHAT_ENCRYPT_MODE="plain"), "已停用")


if __name__ == "__main__":
    unittest.main()
