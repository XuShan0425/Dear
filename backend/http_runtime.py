"""
这个文件实现什么功能：提供可上服务器的 Dear HTTP 运行时，包括有界工作线程池、过载快速 503、等待在途请求的关闭流程，以及 SIGTERM/SIGINT/SIGBREAK 优雅停机桥接。
它负责什么：限制同时处理的 HTTP 请求数量，避免突发连接无限开线程；停机时先停止接收新连接，再等待已接收请求写完响应；把终止信号转换为 BaseServer.shutdown 调用。
它不负责什么：不修改任何 API 路由、不读取模型或微信业务数据；不提供 TLS，公网 HTTPS 由 Caddy 等反向代理终止；信号处理器不等同于微信任务租约或模型请求取消。
对外暴露什么：DearHTTPServer、install_shutdown_handlers、restore_shutdown_handlers。
依赖哪些关键模块：backend.server_config、concurrent.futures、http.server、signal、threading。
"""

from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
import signal
import threading

from backend.server_config import DEFAULT_HTTP_MAX_WORKERS, MAX_HTTP_MAX_WORKERS

_OVERLOAD_BODY = "{\"error\":\"服务繁忙，请稍后再试\",\"code\":\"server_busy\"}".encode("utf-8")
_OVERLOAD_RESPONSE = (
    b"HTTP/1.1 503 Service Unavailable\r\n"
    b"Connection: close\r\n"
    b"Content-Type: application/json; charset=utf-8\r\n"
    + f"Content-Length: {len(_OVERLOAD_BODY)}\r\n".encode("ascii")
    + b"Cache-Control: no-store\r\n"
    b"Retry-After: 2\r\n"
    b"X-Content-Type-Options: nosniff\r\n"
    b"\r\n"
    + _OVERLOAD_BODY
)


class DearHTTPServer(ThreadingHTTPServer):
    """有界工作线程的 HTTP 服务；server_close 会等待已接收请求完成。"""

    daemon_threads = False
    block_on_close = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, server_address, RequestHandlerClass, bind_and_activate=True, *, max_workers=DEFAULT_HTTP_MAX_WORKERS):
        if not (1 <= int(max_workers) <= MAX_HTTP_MAX_WORKERS):
            raise ValueError("max_workers 超出允许范围")
        self.max_workers = int(max_workers)
        # 为什么用独立线程池而不是每连接一线程：公网端口上的慢请求会让无限线程耗尽栈与调度资源。
        # 准入信号量让排队量也有界；拿不到名额的连接立即收到 503，而不是继续占用内存。
        self._admission = threading.BoundedSemaphore(self.max_workers)
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="dear-http")
        try:
            super().__init__(server_address, RequestHandlerClass, bind_and_activate=bind_and_activate)
        except BaseException:
            self._executor.shutdown(wait=False)
            raise

    def process_request(self, request, client_address):
        if not self._admission.acquire(blocking=False):
            self._reject_overloaded(request)
            self.shutdown_request(request)
            return
        try:
            self._executor.submit(self._finish_request_and_release, request, client_address)
        except RuntimeError:
            # 为什么提交失败也要释放：服务正在关闭时不能遗留名额或未关闭 socket。
            self._admission.release()
            self.shutdown_request(request)

    def _finish_request_and_release(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            try:
                self.shutdown_request(request)
            finally:
                self._admission.release()

    @staticmethod
    def _reject_overloaded(request):
        try:
            request.sendall(_OVERLOAD_RESPONSE)
        except OSError:
            pass

    def server_close(self):
        try:
            super().server_close()
        finally:
            # 为什么等待而不是丢下 daemon 线程：正在写回复的 HTTP 请求应先完成，避免停机截断用户消息或后台响应。
            self._executor.shutdown(wait=True)


def install_shutdown_handlers(server, *, signal_module=None):
    """在主线程安装终止信号处理器，返回旧处理器映射供恢复；非主线程不安装并返回空映射。"""
    module = signal if signal_module is None else signal_module
    if threading.current_thread() is not threading.main_thread():
        return {}
    requested = threading.Event()
    handled = []
    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        sig = getattr(module, name, None)
        if sig is not None and sig not in handled:
            handled.append(sig)

    def request_shutdown(signum, frame):
        # 为什么不在处理器里直接调用 server.shutdown：它必须在 serve_forever 的另一线程调用，否则会等待自身退出而卡住。
        if requested.is_set():
            return
        requested.set()
        threading.Thread(target=server.shutdown, name="dear-graceful-shutdown", daemon=False).start()

    previous = {}
    for sig in handled:
        try:
            old_handler = module.getsignal(sig)
            module.signal(sig, request_shutdown)
        except (AttributeError, OSError, RuntimeError, ValueError):
            continue
        previous[sig] = old_handler
    return previous


def restore_shutdown_handlers(previous, *, signal_module=None):
    """在服务关闭后恢复调用前处理器，便于嵌入其他入口时不污染进程信号设置。"""
    module = signal if signal_module is None else signal_module
    if threading.current_thread() is not threading.main_thread():
        return
    for sig, old_handler in dict(previous or {}).items():
        try:
            module.signal(sig, old_handler)
        except (AttributeError, OSError, RuntimeError, ValueError):
            continue
