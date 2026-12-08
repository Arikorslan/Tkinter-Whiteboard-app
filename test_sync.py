"""Basic collaboration smoke test; run with `python test_sync.py`."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

import websockets

from board_core import BoardlyApp


def test_rectangular_eraser_splits_stroke():
    engine = object.__new__(BoardlyApp)
    pieces = engine._stroke_after_erase(
        {"points": [[0, 10], [100, 10]]}, 45, 2, 55, 18
    )
    assert pieces is not None and len(pieces) == 2, pieces
    assert pieces[0][-1][0] < 45 and pieces[1][0][0] > 55, pieces
    print("ERASER TEST PASSED — brush cuts only the crossed stroke section")


def test_sender_emits_compatibility_preview():
    class Sink:
        def __init__(self): self.messages = []
        def send(self, message): self.messages.append(message)
    engine = object.__new__(BoardlyApp)
    engine.draft = {"id":"stroke-test", "type":"pen", "color":"#3478c5", "size":3, "points":[[2,2]]}
    engine._last_live_stroke_sent = 0
    engine._last_compat_preview_sent = 0
    engine.user_name = "Amina"
    engine.sync = Sink()
    engine._send_live_stroke("start", [2,2])
    engine.draft["points"].append([6,8])
    engine._send_live_stroke("point", [6,8])
    assert any(m.get("type") == "operation" and m.get("preview") for m in engine.sync.messages), engine.sync.messages
    assert any(m.get("type") == "live_stroke" for m in engine.sync.messages), engine.sync.messages
    print("PREVIEW TEST PASSED — live-stroke and older-client preview packets emitted")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def exercise(url):
    async with websockets.connect(url) as first:
        await first.send(json.dumps({"type": "join", "room": "smoke", "name": "Amina", "color": "#3478c5"}))
        initial = json.loads(await first.recv())
        assert initial["type"] == "snapshot" and initial["authoritative"] is False
        shape = {"id": "rect-1", "type": "rect", "x": 2, "y": 3, "x2": 90, "y2": 60, "color": "#d44b47", "size": 3}
        await first.send(json.dumps({"type": "snapshot", "name": "Test board", "template": "Dots", "shapes": [shape]}))

        async with websockets.connect(url) as second:
            await second.send(json.dumps({"type": "join", "room": "smoke", "name": "Joel", "color": "#218653"}))
            snapshot = json.loads(await second.recv())
            assert snapshot["authoritative"] is True
            assert snapshot["shapes"][0]["id"] == "rect-1"
            await first.send(json.dumps({"type": "live_stroke", "action": "start", "id": "stroke-9", "tool": "pen", "color": "#3478c5", "size": 3, "point": [10, 10], "name": "Amina"}))
            await first.send(json.dumps({"type": "live_stroke", "action": "point", "id": "stroke-9", "tool": "pen", "color": "#3478c5", "size": 3, "point": [14, 17], "name": "Amina"}))
            live_points = 0
            while live_points < 2:
                message = json.loads(await asyncio.wait_for(second.recv(), timeout=3))
                if message.get("type") == "live_stroke":
                    live_points += 1
            assert live_points == 2
            preview_shape = {"id": "stroke-compat", "type": "pen", "color": "#3478c5", "size": 3, "points": [[1, 1], [3, 4]]}
            await first.send(json.dumps({"type": "operation", "op": "upsert", "shape": preview_shape, "preview": True, "name": "Amina"}))
            preview = None
            while not preview:
                candidate = json.loads(await asyncio.wait_for(second.recv(), timeout=3))
                if candidate.get("type") == "operation" and candidate.get("preview"):
                    preview = candidate
            assert preview["shape"]["points"][-1] == [3, 4]
            await first.send(json.dumps({"type": "live_stroke", "action": "end", "id": "stroke-9", "name": "Amina"}))
            await first.send(json.dumps({"type": "operation", "op": "delete", "id": "rect-1"}))
            operations = 0
            while operations < 1:
                message = json.loads(await asyncio.wait_for(second.recv(), timeout=3))
                if message.get("type") == "operation" and message.get("op") == "delete":
                    operations += 1
            await first.send(json.dumps({"type": "chat", "text": "Ready for ideas?"}))
            chat = None
            while not chat:
                candidate = json.loads(await asyncio.wait_for(second.recv(), timeout=3))
                if candidate.get("type") == "chat":
                    chat = candidate
            assert chat["text"] == "Ready for ideas?" and chat["name"] == "Amina", chat
            print("SYNC TEST PASSED — live strokes, board edits, and team chat verified")


def main():
    test_rectangular_eraser_splits_stroke()
    test_sender_emits_compatibility_preview()
    with tempfile.TemporaryDirectory(prefix="boardly-sync-") as data_dir:
        port = free_port()
        env = dict(os.environ, BOARDLY_DATA_DIR=data_dir)
        server = subprocess.Popen([sys.executable, "sync_server.py", "--host", "127.0.0.1", "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                if server.poll() is not None:
                    raise RuntimeError("Sync server exited before test started")
                try:
                    asyncio.run(exercise(f"ws://127.0.0.1:{port}"))
                    return
                except OSError:
                    time.sleep(.1)
            raise RuntimeError("Sync server did not start")
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
