"""OpenClaw 只读状态测试：命令可见不等于微信在线，普通门户投影不暴露主机细节，不读取状态目录内容。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.openclaw_status import OPENCLAW_CHANNEL_ID, OPENCLAW_PLUGIN, build_portal_channel_status, inspect_openclaw_runtime


class OpenClawStatusTests(unittest.TestCase):
    def test_missing_cli_is_never_reported_as_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"OPENCLAW_STATE_DIR": str(Path(tmp) / "missing")}
            with patch("backend.openclaw_status.shutil.which", return_value=None):
                value = inspect_openclaw_runtime(env)
        self.assertEqual(value["provider"], "openclaw")
        self.assertEqual(value["channel_id"], OPENCLAW_CHANNEL_ID)
        self.assertEqual(value["plugin"], OPENCLAW_PLUGIN)
        self.assertEqual(value["state"], "cli_missing")
        self.assertFalse(value["cli_detected"])
        self.assertFalse(value["state_directory_detected"])
        self.assertFalse(value["available"])
        self.assertFalse(value["connected"])
        self.assertFalse(value["qr_supported_on_site"])
        self.assertEqual(len(value["official_steps"]), 3)
        self.assertIn("未检测到 openclaw 命令", value["summary"])
        self.assertIn("不是关注公众号", value["boundary"])
        self.assertTrue(value["checked_at"].endswith("Z"))

    def test_cli_or_state_directory_alone_is_unverified_not_connected(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            state_dir.mkdir()
            (state_dir / "secret-account.json").write_text("SENTINEL_SECRET_CONTENT", encoding="utf-8")
            with patch("backend.openclaw_status.shutil.which", return_value="/usr/local/bin/openclaw"):
                value = inspect_openclaw_runtime({"OPENCLAW_STATE_DIR": str(state_dir)})
            portal = build_portal_channel_status()
        self.assertEqual(value["state"], "unverified")
        self.assertTrue(value["cli_detected"])
        self.assertTrue(value["state_directory_detected"])
        self.assertFalse(value["available"]); self.assertFalse(value["connected"]); self.assertFalse(value["qr_supported_on_site"])
        self.assertIn("不等于 Gateway 在线", value["summary"])
        self.assertNotIn("SENTINEL_SECRET_CONTENT", repr(value))
        for hidden in ("cli_detected", "state_directory_detected", "official_steps", "docs_url", "boundary"):
            self.assertNotIn(hidden, portal)
        self.assertEqual(portal["provider"], "openclaw")
        self.assertEqual(portal["state"], "cli_missing")  # 当前进程未 mock，不能把测试桩当真实探测。
        self.assertFalse(portal["available"]); self.assertFalse(portal["connected"]); self.assertFalse(portal["qr_supported_on_site"])
        self.assertEqual(set(portal), {"provider", "channel_id", "plugin", "state", "state_label", "title", "summary", "detail", "available", "connected", "qr_supported_on_site", "checked_at"})

    def test_portal_projection_matches_runtime_selected_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("backend.openclaw_status.shutil.which", return_value="/fake/openclaw"):
                with patch.dict("os.environ", {"OPENCLAW_STATE_DIR": tmp}):
                    portal = build_portal_channel_status()
        self.assertEqual(portal["state"], "unverified")
        self.assertEqual(portal["channel_id"], OPENCLAW_CHANNEL_ID)
        self.assertEqual(portal["plugin"], OPENCLAW_PLUGIN)
        self.assertNotIn(tmp, repr(portal))
        self.assertNotIn("official_steps", portal)


if __name__ == "__main__":
    unittest.main()
