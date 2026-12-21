import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from gemma.integration.world_input import Bridge, serve
from gemma.integration.world_link import load_scene, route


def replay(*lines):
    output = io.StringIO()
    with patch("sys.stdin", io.StringIO("\n".join(lines))), redirect_stdout(output):
        serve()
    return [json.loads(line) for line in output.getvalue().splitlines()]


class BridgeErrors(unittest.TestCase):
    def test_bad_requests_preserve_scene(self):
        bridge = Bridge(lambda: 100.0)
        target = "오른쪽 사람"
        meta = bridge.start("sample", [target])[target]
        bridge.accept(meta, dict(person="YES", relation="책상 옆"))
        with patch("gemma.integration.world_input.Bridge", return_value=bridge):
            ready, malformed, unknown, missing, query = replay(
                "{",
                '{"op":"bad"}',
                '{"op":"snapshot","target":"missing"}',
                '{"op":"query","text":"그 사람 어디 있어?"}',
            )
        self.assertTrue(ready["ready"])
        self.assertEqual(malformed["error"], "JSONDecodeError")
        self.assertEqual(unknown["error"], "ValueError")
        self.assertEqual(missing["error"], "KeyError")
        self.assertEqual(query["result"]["observation_id"], meta["observation_id"])
        self.assertIn("책상 옆", query["result"]["answer"])

    def test_snapshot_and_serialization_errors(self):
        outcomes = [ValueError("private"), (float("nan"), None), (42, None)]
        with patch.object(Bridge, "snapshot", side_effect=outcomes):
            _, first, second, last = replay(*['{"op":"snapshot","target":"A"}'] * 3)
        self.assertEqual(first["error"], "ValueError")
        self.assertEqual(second["error"], "ValueError")
        self.assertEqual(last["result"], 42)

    def test_route_speaks_once_then_continues(self):
        rpc = Mock(
            side_effect=[{"error": "KeyError"}, {"result": {"status": "dialogue"}}]
        )
        exchange = Mock(return_value={"exit": 0})
        self.assertEqual(
            route(rpc, "어디 있어?", exchange)["result"]["status"], "scene_error"
        )
        self.assertEqual(route(rpc, "안녕", exchange)["result"]["status"], "dialogue")
        exchange.assert_called_once_with(op="say", text="장면을 확인하지 못했어요.")

    @patch("gemma.integration.world_link.observe", return_value=([], {}))
    def test_scene_errors(self, observe):
        rpc = Mock(
            side_effect=[
                {"error": "ValueError"},
                {"result": {"A": {}}},
                {"error": "KeyError"},
            ]
        )
        with patch("gemma.integration.world_link.Path") as path:
            path.return_value.suffix = ".png"
            path.return_value.read_bytes.return_value = b"sample"
            for reason in ("start_failed", "accept_failed"):
                scene = load_scene(rpc, None, "sample.png", "A")
                self.assertEqual(scene["accepted"]["result"]["reason"], reason)
        observe.assert_called_once()
