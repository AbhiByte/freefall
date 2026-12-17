"""Exercise the local stack on a synthetic report and synthetic speech, through the app's actual wire."""

import asyncio
import io
import json
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from PIL import Image
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from freefall.config import load_config
from freefall.providers.mlx import SPEC
from freefall.server import Hub
from freefall.server.session import HEADER


def fixture():
    buf = io.BytesIO()
    image = Image.open(Path(__file__).resolve().parents[2] / "assets/focus.png").convert("RGB")
    image.thumbnail((1024, 1024))
    image.save(buf, "JPEG", quality=95)
    with tempfile.TemporaryDirectory() as folder:
        audio = Path(folder) / "question.wav"
        subprocess.run(
            [
                "say",
                "-v",
                "Samantha",
                "-o",
                str(audio),
                "--data-format=LEI16@24000",
                "What is the third quarter revenue?",
            ],
            check=True,
        )
        with wave.open(str(audio)) as wav:
            assert wav.getnchannels() == 1 and wav.getframerate() == 24000
            pcm = wav.readframes(wav.getnframes())
    return buf.getvalue(), pcm


async def exercise(ws, image, pcm):
    start = time.monotonic()

    async def send(kind, **data):
        await ws.send(json.dumps(dict(type=kind, data=data)))

    async def frames():
        seq = 0
        while True:
            seq += 1
            await ws.send(HEADER.pack(1, time.monotonic() - start, seq) + image)
            await asyncio.sleep(0.15)

    async def play():
        for i in range(0, len(pcm), 1920):
            await ws.send(HEADER.pack(2, time.monotonic() - start, i // 1920 + 1) + pcm[i : i + 1920])
            await asyncio.sleep(0.04)
        for i in range(25):
            await ws.send(HEADER.pack(2, time.monotonic() - start, 1000 + i) + bytes(1920))
            await asyncio.sleep(0.04)

    await send("session.create", mode="dry-run", modes=["dry-run"], capture="screen", platform="macos")
    tasks = [asyncio.create_task(frames())]
    stage = 0
    lines = []
    final_text = ""
    question_end = None
    requested = None
    click_ms = None
    answer_ms = None
    try:
        async with asyncio.timeout(75):
            async for raw in ws:
                if not isinstance(raw, str):
                    continue
                e = json.loads(raw)
                kind, data = e["type"], e["data"]
                now = time.monotonic()
                if kind == "error":
                    raise RuntimeError(data)
                if kind == "live.activity" and data["who"] == "user" and not data["active"]:
                    question_end = now
                if kind == "live.transcript" and data["final"]:
                    final_text = data["text"]
                    print(f"Local transcript: {final_text}", flush=True)
                if kind == "session.created":
                    assert data["provider"] == SPEC and data["stt"] == "parakeet:v3" and data["decider"] == "local"
                    await send("live.start", provider=SPEC)
                elif kind == "live.state":
                    assert data["on"], data
                    tasks.append(asyncio.create_task(play()))
                elif kind == "computer.commands":
                    for c in data["cmds"]:
                        assert c["mode"] == "dry-run"
                        line = c["line"]
                        lines.append(line)
                        print(f"Simulated: {line}", flush=True)
                        if line.startswith("say "):
                            assert stage == 0 and question_end is not None and "15.8" in line
                            answer_ms = round(1000 * (now - question_end))
                        elif line.startswith("click "):
                            assert stage == 1 and requested is not None
                            # Bounds of Clear in the 1024 px wide report fixture.
                            target = c["target"]
                            assert 640 <= target["x"] <= 691 and 137 <= target["y"] <= 161, target
                            click_ms = round(1000 * (now - requested))
                        else:
                            assert line.startswith("done "), line
                    await send(
                        "computer.command.results",
                        results=[dict(cmd_id=c["cmd_id"], at=1, ok=True, error="", dry_run=True) for c in data["cmds"]],
                    )
                elif kind == "task.updated" and data["state"] in ("done", "stopped"):
                    assert data["state"] == "done", data
                    if stage == 0:
                        assert "revenue" in final_text.lower() and answer_ms is not None
                        stage += 1
                        await asyncio.sleep(0.2)
                        requested = time.monotonic()
                        await send("input.text.append", text="Click the Clear button once.")
                    else:
                        assert click_ms is not None and sum(line.startswith("click ") for line in lines) == 1
                        print(
                            json.dumps({"ok": True, "speech_end_to_answer_ms": answer_ms, "text_to_click_ms": click_ms})
                        )
                        return
        raise RuntimeError("Local check disconnected before completion")
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def main():
    image, pcm = fixture()
    cfg = load_config(overrides={"provider": SPEC, "max_turns": 3})
    cfg.log_sessions = False
    async with serve(Hub(cfg).websocket, "127.0.0.1", 0, origins=[None], max_size=8 << 20) as server:
        port = server.sockets[0].getsockname()[1]
        async with connect(f"ws://127.0.0.1:{port}/v1/session", proxy=None) as ws:
            await exercise(ws, image, pcm)


if __name__ == "__main__":
    asyncio.run(main())
