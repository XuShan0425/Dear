#!/usr/bin/env python3
"""
这个文件实现什么功能：验证生产 HTTP 运行时的并发上限、过载快速拒绝、工作线程异常后的名额释放、等待在途请求的关闭和终止信号桥接。
它负责什么：在回环地址启动真实 DearHTTPServer，用本地探针处理请求；以假信号模块检查安装/恢复处理器。
它不负责什么：不启动完整业务服务、不修改真实进程信号、不测试 TLS 或上游模型；这些由独立冒烟/部署环境验证。
对外暴露什么：unittest 测试用例 HttpRuntimeTests。
依赖哪些关键模块：unittest、http.client、http.server、threading、time、backend.http_runtime。
"""

from http.server import BaseHTTPRequestHandler
import http.client
import json
import threading
import time
import unittest

from backend.http_runtime import DearHTTPServer, install_shutdown_handlers, restore_shutdown_handlers


class _ProbeState:
    def __init__(self):
        self.lock = threading.Lock()
        self.release = threading.Event()
        self.entered = threading.Event()
        self.active = 0
        self.peak = 0


class _ProbeHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _reply(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        state = self.server.probe_state
        if self.path == "/hold":
            with state.lock:
                state.active += 1
                state.peak = max(state.peak, state.active)
                state.entered.set()
            try:
                state.release.wait(timeout=5)
                self._reply(200, {"ok": True})
            finally:
                with state.lock:
                    state.active -= 1
        elif self.path == "/boom":
            raise RuntimeError("intentional probe failure")
        else:
            self._reply(200, {"ok": True})


class _QuietServer(DearHTTPServer):
    def __init__(self, *args, **kwargs):
        self.error_count = 0
        super().__init__(*args, **kwargs)

    def handle_error(self, request, client_address):
        self.error_count += 1


class HttpRuntimeTests(unittest.TestCase):
    def _cleanup_server(self):
        server = self.server
        if server is None:
            return
        self.state.release.set()
        if self.serve_thread is not None and self.serve_thread.is_alive():
            server.shutdown()
            self.serve_thread.join(timeout=3)
        server.server_close()
        self.server = None

    def start_server(self, max_workers):
        self.state = _ProbeState()
        self.server = _QuietServer(("127.0.0.1", 0), _ProbeHandler, max_workers=max_workers)
        self.server.probe_state = self.state
        self.port = self.server.server_address[1]
        self.addCleanup(self._cleanup_server)
        self.serve_thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.serve_thread.start()

    def get(self, path, timeout=3):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            connection.request("GET", path, headers={"Connection": "close"})
            response = connection.getresponse()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
        finally:
            connection.close()

    def wait_until(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return predicate()

    def test_rejects_out_of_range_workers_before_binding(self):
        for value in (0, 129, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                DearHTTPServer(("127.0.0.1", 0), _ProbeHandler, max_workers=value)

    def test_worker_limit_rejects_extra_load_without_queueing_and_recovers(self):
        self.start_server(2)
        responses = [None, None]
        def held(index):
            responses[index] = self.get("/hold")
        clients = [threading.Thread(target=held, args=(index,)) for index in range(2)]
        for client in clients:
            client.start()
        self.assertTrue(self.state.entered.wait(timeout=3))
        self.assertTrue(self.wait_until(lambda: self.state.active == 2))
        status, headers, body = self.get("/not-admitted")
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(body), {"error": "服务繁忙，请稍后再试", "code": "server_busy"})
        self.assertEqual(headers["retry-after"], "2")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["connection"], "close")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(self.state.peak, 2)
        self.state.release.set()
        for client in clients:
            client.join(timeout=3)
            self.assertFalse(client.is_alive())
        for response in responses:
            self.assertEqual(response[0], 200)
        self.assertTrue(self.wait_until(lambda: self.get("/ready-again")[0] == 200))
        self.assertEqual(self.state.peak, 2)

    def test_handler_exception_is_counted_and_does_not_consume_worker_forever(self):
        self.start_server(1)
        with self.assertRaises((http.client.RemoteDisconnected, http.client.BadStatusLine, ConnectionError)):
            self.get("/boom")
        self.assertTrue(self.wait_until(lambda: self.get("/after-boom")[0] == 200))
        self.assertEqual(self.server.error_count, 1)

    def test_server_close_waits_for_accepted_inflight_request(self):
        self.start_server(1)
        result = []
        reader = threading.Thread(target=lambda: result.append(self.get("/hold")))
        reader.start()
        self.assertTrue(self.state.entered.wait(timeout=3))
        server = self.server
        server.shutdown()
        self.serve_thread.join(timeout=3)
        self.assertFalse(self.serve_thread.is_alive())
        closed = threading.Event()
        def close():
            server.server_close()
            closed.set()
        closer = threading.Thread(target=close, daemon=True)
        closer.start()
        self.assertFalse(closed.wait(timeout=0.2))
        self.assertEqual(result, [])
        self.state.release.set()
        self.assertTrue(closed.wait(timeout=3))
        reader.join(timeout=3)
        self.assertEqual(result[0][0], 200)
        self.assertFalse(reader.is_alive())
        self.server = None

    def test_shutdown_handlers_serialize_signal_and_restore_previous(self):
        class DummyServer:
            def __init__(self):
                self.calls = 0
                self.done = threading.Event()
            def shutdown(self):
                self.calls += 1
                self.done.set()
        class FakeSignal:
            SIGTERM = 15
            SIGINT = 2
            SIGBREAK = 21
            def __init__(self):
                self.handlers = {15: "old-term", 2: "old-int", 21: "old-break"}
            def getsignal(self, sig):
                return self.handlers[sig]
            def signal(self, sig, handler):
                self.handlers[sig] = handler
        fake = FakeSignal()
        dummy = DummyServer()
        previous = install_shutdown_handlers(dummy, signal_module=fake)
        self.assertEqual(previous, {15: "old-term", 2: "old-int", 21: "old-break"})
        self.assertEqual(len(set(fake.handlers.values())), 1)
        handler = fake.handlers[15]
        handler(15, None)
        handler(2, None)
        self.assertTrue(dummy.done.wait(timeout=3))
        self.assertEqual(dummy.calls, 1)
        restore_shutdown_handlers(previous, signal_module=fake)
        self.assertEqual(fake.handlers, {15: "old-term", 2: "old-int", 21: "old-break"})
        changed = {}
        installed = []
        def worker():
            installed.append(install_shutdown_handlers(dummy, signal_module=fake))
        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=3)
        self.assertEqual(installed, [{}])
        self.assertEqual(fake.handlers, {15: "old-term", 2: "old-int", 21: "old-break"})


if __name__ == "__main__":
    unittest.main()
