"""Boardly Tkinter edition collaboration relay.

Run: python sync_server.py --host 0.0.0.0 --port 8765
Rooms are stored as JSON in ./board-data and each board code is an invite secret.
Use TLS (wss://) at the deployment boundary before exposing this on the internet.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from pathlib import Path

import websockets

rooms: dict[str, dict] = {}
room_peers: dict[str, set] = {}
peer_names: dict[object, dict] = {}
save_handles: dict[str, asyncio.TimerHandle] = {}
DATA_DIR = Path(os.environ.get("BOARDLY_DATA_DIR", "board-data"))


def room_file(room: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", room)[:100] or "default"
    return DATA_DIR / f"{safe}.json"


def load_room(room: str) -> tuple[dict, bool]:
    if room in rooms:
        return rooms[room], True
    path = room_file(room)
    if path.exists():
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                rooms[room] = value
                return value, True
        except (OSError, json.JSONDecodeError):
            pass
    rooms[room] = {"name": "Untitled board", "template": "Dots", "shapes": []}
    return rooms[room], False


def persist(room: str):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    room_file(room).write_text(json.dumps(rooms[room], ensure_ascii=False), encoding="utf-8")


def schedule_persist(room: str):
    loop = asyncio.get_running_loop()
    previous = save_handles.pop(room, None)
    if previous:
        previous.cancel()
    def save_later():
        save_handles.pop(room, None)
        try:
            persist(room)
        except OSError as exc:
            print(f"Board save failed for {room}: {exc}")
    save_handles[room] = loop.call_later(.25, save_later)


async def send_json(ws, payload):
    try:
        await ws.send(json.dumps(payload, ensure_ascii=False))
    except Exception:
        pass


async def broadcast(room: str, payload: dict, exclude=None):
    peers = list(room_peers.get(room, set()))
    if peers:
        await asyncio.gather(*(send_json(peer, payload) for peer in peers if peer is not exclude), return_exceptions=True)


def apply_operation(room_state: dict, message: dict):
    op = message.get("op")
    shapes = room_state.setdefault("shapes", [])
    if op == "upsert" and isinstance(message.get("shape"), dict):
        shape = message["shape"]
        sid = shape.get("id")
        if not sid:
            return
        for index, old in enumerate(shapes):
            if old.get("id") == sid:
                shapes[index] = shape
                break
        else:
            shapes.append(shape)
    elif op == "delete":
        room_state["shapes"] = [s for s in shapes if s.get("id") != message.get("id")]
    elif op == "snapshot" and isinstance(message.get("shapes"), list):
        room_state["shapes"] = message["shapes"]


async def handler(ws):
    room = None
    try:
        first = await asyncio.wait_for(ws.recv(), timeout=15)
        join = json.loads(first)
        if join.get("type") != "join":
            await send_json(ws, {"type": "error", "message": "Send a join message first."})
            return
        room = str(join.get("room", "default")).strip()[:100] or "default"
        name = str(join.get("name", "Guest")).strip()[:50] or "Guest"
        color = str(join.get("color", "#3478c5"))[:20]
        state, existed = load_room(room)
        room_peers.setdefault(room, set()).add(ws)
        peer_names[ws] = {"room": room, "name": name, "color": color}
        await send_json(ws, {"type": "snapshot", **state, "authoritative": existed})
        for peer in list(room_peers[room]):
            if peer is not ws:
                info = peer_names.get(peer, {})
                await send_json(ws, {"type": "presence", "name": info.get("name", "Guest"), "color": info.get("color", "#3478c5"), "online": True})
        await broadcast(room, {"type": "presence", "name": name, "color": color, "online": True}, exclude=ws)

        async for raw in ws:
            if len(raw) > 4_000_000:
                continue
            try:
                message = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            typ = message.get("type")
            if typ == "cursor":
                message["type"] = "presence"
                message["online"] = True
                await broadcast(room, message, exclude=ws)
            elif typ == "chat":
                text = str(message.get("text", "")).strip()[:1000]
                if text:
                    identity = peer_names.get(ws, {})
                    await broadcast(room, {
                        "type": "chat", "text": text,
                        "name": identity.get("name", "Teammate"),
                        "color": identity.get("color", "#3478c5"),
                        "sent_at": time.time(),
                    }, exclude=ws)
            elif typ == "live_stroke":
                # Transient drawing updates are relayed immediately and never written to disk.
                await broadcast(room, message, exclude=ws)
            elif typ == "operation":
                if message.get("preview"):
                    # Compatibility stroke preview for clients that don't implement live_stroke.
                    await broadcast(room, message, exclude=ws)
                else:
                    apply_operation(state, message)
                    schedule_persist(room)
                    await broadcast(room, message, exclude=ws)
            elif typ == "snapshot":
                state["shapes"] = message.get("shapes", []) if isinstance(message.get("shapes"), list) else []
                state["name"] = str(message.get("name", state.get("name", "Untitled board")))[:120]
                state["template"] = str(message.get("template", state.get("template", "Dots")))
                schedule_persist(room)
                await broadcast(room, {"type": "snapshot", **state, "authoritative": True}, exclude=ws)
    except (asyncio.TimeoutError, websockets.ConnectionClosed, json.JSONDecodeError):
        pass
    finally:
        info = peer_names.pop(ws, None)
        if info:
            room = info["room"]
            room_peers.get(room, set()).discard(ws)
            await broadcast(room, {"type": "presence", "name": info["name"], "color": info["color"], "online": False})


async def main(host: str, port: int):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Boardly Tkinter sync server listening on ws://{host}:{port}")
    print(f"Persisting boards under {DATA_DIR.resolve()}")
    async with websockets.serve(handler, host, port, max_size=4_000_000, ping_interval=20):
        await asyncio.Future()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Boardly collaboration server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    args = parser.parse_args()
    try:
        asyncio.run(main(args.host, args.port))
    except KeyboardInterrupt:
        print("\nServer stopped.")
