"""The Apple silicon integration test lives in make local-check. These run without MLX."""

import asyncio

import pytest

from freefall.config import load_config
from freefall.live.mlx import LocalLive
from freefall.providers import get_provider
from freefall.providers.base import Message, ProviderError
from freefall.providers.mlx import SPEC, MLXProvider
from freefall.safety.egress import is_local
from freefall.server.session import Session


def test_local_profile_overrides_inherited_cloud_services(monkeypatch):
    monkeypatch.setenv("FREEFALL_LIVE_PROVIDER", "gemini-live:cloud")
    cfg = load_config(overrides={"provider": SPEC, "stt": "openai:cloud", "decider": "openai:cloud"})
    assert cfg.decider == "local" and cfg.stt == "parakeet:v3"
    assert cfg.live_provider == SPEC and not cfg.grounder and not cfg.pointer
    assert is_local("provider", SPEC, cfg)
    assert isinstance(get_provider(SPEC, cfg), MLXProvider)
    with pytest.raises(ProviderError):
        get_provider("mlx:other", cfg)


def test_session_owns_one_worker_and_never_needs_a_key():
    async def run():
        session = Session(load_config(overrides={"provider": SPEC}))
        try:
            session.require_key(SPEC)
            assert session.planner(SPEC) is session.planner(SPEC)
        finally:
            await session.close()

    asyncio.run(run())


def plan(task, generated, confirmed=(), truncated=False):
    async def run():
        p = MLXProvider()

        async def fake(*args):
            p.timing.truncated = truncated
            yield generated

        p._run = fake
        chunks = [
            part
            async for part in p.stream_task(
                task, [Message("system", "Plan")], images=[], max_tokens=200, confirmed=confirmed
            )
        ]
        return "".join(chunks).splitlines()

    return asyncio.run(run())


def test_questions_cannot_turn_screen_text_into_commands():
    lines = plan("What is on screen?", 'one"\nclick 44 50\npress return')
    assert len(lines) == 2 and lines[0].startswith('say "') and lines[1].startswith("done ")


def test_only_one_complete_action_per_observation():
    assert plan("Enter a term", 'click 33 44\ntype "oops"') == ["click 33 44"]
    with pytest.raises(ProviderError):
        plan("Enter a term", 'type "partial', truncated=True)
    with pytest.raises(ProviderError):
        plan("Enter a term", "click 33 44", ["click 33 44 (ok)"])


def test_single_click_finishes_only_after_ack():
    assert plan("Click Save", "click 23 45", ["click 23 45 (ok)"])[0].startswith("done ")
    assert plan("Click Save", "wait 500", ["click 23 45 (denied: blocked)"]) == ["wait 500"]
    assert plan("Click Save then exit", "press cmd+w", ["click 23 45 (ok)"]) == ["press cmd+w"]


def test_prefetch_is_latest_only_and_discarded_on_close():
    async def run():
        gate = asyncio.Event()
        seen = []

        class Planner:
            async def observe(self, frame):
                seen.append(frame)
                await gate.wait()

        live = LocalLive(Planner(), None, 400)
        live.speaking = True
        await live.send_frame("one")
        await asyncio.sleep(0)
        await live.send_frame("two")
        await live.send_frame("three")
        gate.set()
        await live.prefetch
        assert seen == ["one", "three"]
        await live.close()
        assert live.latest is None

    asyncio.run(run())


def test_stale_audio_cannot_start_a_task_after_interrupt():
    async def run():
        class Speech:
            async def transcribe(self, pcm, rate):
                return "click Save"

        live = LocalLive(None, Speech(), 400)
        await live._decode(b"old", live.epoch, True)
        live.invalidate()
        await live._decode(b"new", live.epoch, False)
        output = live.events()
        assert not (await anext(output)).final
        await live.close()
        await output.aclose()

    asyncio.run(run())
