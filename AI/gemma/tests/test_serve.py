import io
import json
import os
import socket
import tempfile
import threading
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from gemma.inference import serve, server


@contextmanager
def fake_llama(routes, status=200):
    """Loopback HTTP server that answers GET paths from routes."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(routes.get(self.path, {})).encode()
            self.send_response(status if self.path == "/health" else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Vision(unittest.TestCase):
    """사진 인코더는 GPU 메모리가 넉넉할 때만 GPU에 올린다."""

    def place(self, free, choice="auto"):
        with tempfile.TemporaryDirectory() as tmp:
            for name in (server.MODEL, server.MMPROJ, "Q.gguf"):
                with open(Path(tmp) / name, "wb") as f:
                    f.truncate(1024 * 2**20)   # 1GB씩 (실제로 자리를 차지하지 않는 빈 파일)
            smi = {"side_effect": OSError} if free is None else {"return_value": SimpleNamespace(stdout=f"{free}\n")}
            with patch.dict(os.environ, MOBI_VISION=choice), patch.object(server.subprocess, "run", **smi):
                return server.vision_on_gpu(Path(tmp))

    def test_needs_weights_and_spare(self):
        self.assertTrue(self.place(3 * 1024 + server.VISION_SPARE_MB))
        self.assertFalse(self.place(3 * 1024 + server.VISION_SPARE_MB - 1))

    def test_no_nvidia_smi_stays_on_cpu(self):
        self.assertFalse(self.place(None))

    def test_user_choice_wins(self):
        self.assertTrue(self.place(0, "gpu"))
        self.assertFalse(self.place(99999, "cpu"))
        with self.assertRaises(ValueError):
            self.place(0, "fast")


class Probe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, MOBI_WEIGHTS=str(self.base))
        env.start()
        self.addCleanup(env.stop)

    def gemma_routes(self, **change):
        routes = {
            "/health": {"status": "ok"},
            "/props": {"model_path": str(self.base / server.MODEL)},
            "/v1/models": {"data": [{"id": str(self.base / server.MODEL)}]},
            "/lora-adapters": [{"id": 0, "path": str(self.base / "Q.gguf"), "scale": 1}],
        }
        routes.update(change)
        return routes

    def test_states(self):
        cases = {
            "gemma": (self.gemma_routes(), 200),
            "loading": ({"/health": {"error": "Loading model"}}, 503),
            "other model": (
                self.gemma_routes(
                    **{"/props": {"model_path": "qwen.gguf"}, "/v1/models": {"data": [{"id": "qwen.gguf"}]}}
                ),
                200,
            ),
            "no adapter": (self.gemma_routes(**{"/lora-adapters": []}), 200),
            "adapter scale": (
                self.gemma_routes(
                    **{"/lora-adapters": [{"path": str(self.base / "Q.gguf"), "scale": 0.5}]}
                ),
                200,
            ),
            "not llama": ({"/health": {"hello": 1}}, 200),
        }
        expected = {"gemma": "gemma", "loading": "loading"}
        for name, (routes, status) in cases.items():
            with self.subTest(name), fake_llama(routes, status) as port:
                self.assertEqual(server.probe(port), expected.get(name, "other"))

    def test_not_http(self):
        """Port held by a program that does not speak HTTP → other, not a crash (exit 1)."""
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            port = sock.getsockname()[1]

            def answer():
                conn, _ = sock.accept()
                with conn:
                    conn.recv(1024)
                    conn.sendall(b"hello\r\n")

            threading.Thread(target=answer, daemon=True).start()
            self.assertEqual(server.probe(port), "other")

    def test_health_not_object(self):
        with fake_llama({"/health": ["ok"]}) as port:
            self.assertEqual(server.probe(port), "other")

    def test_free(self):
        self.assertEqual(server.probe(free_port()), "free")

    def test_probe_exit_codes(self):
        with fake_llama(self.gemma_routes()) as port, redirect_stdout(io.StringIO()):
            self.assertEqual(serve.main(["--probe", "--port", str(port)]), 0)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(serve.main(["--probe", "--port", str(free_port())]), 10)
        # Exit codes must not collide with an unexpected Python error (1).
        self.assertNotIn(1, serve.PROBE_EXIT.values())

    @patch.object(server, "session")
    def test_other_server_is_not_replaced(self, session):
        with fake_llama({"/health": {"status": "ok"}}) as port, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(serve.main(["--port", str(port)]), 2)
        session.assert_not_called()
        self.assertIn("not this Gemma", err.getvalue())

    @patch.object(server, "session")
    def test_running_gemma_is_reused(self, session):
        with fake_llama(self.gemma_routes()) as port, redirect_stdout(io.StringIO()):
            self.assertEqual(serve.main(["--port", str(port)]), 0)
        session.assert_not_called()


if __name__ == "__main__":
    unittest.main()
