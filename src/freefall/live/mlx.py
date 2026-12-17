"""Local microphone and vision run concurrently. Only final speech can start a task."""

from __future__ import annotations

import asyncio

from ..audio.local_speech import LocalTranscription, problem
from ..audio.utterance import clean_transcript
from ..audio.vad import EnergyVAD
from ..providers.mlx import MODEL, SPEC
from .base import LiveEvent, resample_pcm16


class LocalLive:
    name = SPEC
    model = MODEL
    audio_rate = 16000
    prefers_crops = False
    max_fps = 5.0
    full_duplex = True
    local_input = True

    def __init__(self, planner, recognizer, silence_ms):
        self.planner = planner
        self.recognizer = recognizer
        self.vad = EnergyVAD(hangover_ms=max(350, silence_ms))
        self.queue = asyncio.Queue()
        self.epoch = 0
        self.speaking = False
        self.latest = None
        self.prefetch = None
        self.recognition = None
        self.partial_at = 0
        self.samples = 0
        self.closed = False

    async def connect(self, system, tools):
        await self.planner.warm()

    async def send_frame(self, frame, note=""):
        # Conflate updates. Never accumulate a queue of screenshots on a busy GPU.
        self.latest = frame
        self._observe()
        return True

    def _observe(self):
        if self.speaking and self.latest and (self.prefetch is None or self.prefetch.done()):
            self.prefetch = asyncio.create_task(self._encode())

    async def _encode(self):
        while self.speaking and self.latest and not self.closed:
            frame, self.latest = self.latest, None
            try:
                await self.planner.observe(frame)
            except Exception:
                # A missed prefetch is harmless. The planner always gets a fresh frame.
                return

    def invalidate(self):
        self.epoch += 1
        if self.recognition:
            self.recognition.cancel()

    async def send_audio(self, pcm, rate):
        pcm = resample_pcm16(pcm, rate, self.audio_rate)
        self.samples += len(pcm) // 2
        for event in self.vad.feed(pcm, emit_speech=False):
            if event.kind == "start":
                self.invalidate()
                self.partial_at = event.t + 0.65
                self.speaking = True
                self.queue.put_nowait(LiveEvent("activity", active=True))
                self._observe()
            elif event.kind == "end":
                self.speaking = False
                self.queue.put_nowait(LiveEvent("activity", active=False))
                self.invalidate()
                self.recognition = asyncio.create_task(self._decode(event.pcm, self.epoch, True))
        if (
            self.speaking
            and self.samples / self.audio_rate >= self.partial_at
            and (not self.recognition or self.recognition.done())
        ):
            self.partial_at = self.samples / self.audio_rate + 0.65
            self.recognition = asyncio.create_task(self._decode(self.vad.utterance(), self.epoch, False))

    async def _decode(self, pcm, epoch, final):
        try:
            text = clean_transcript(await self.recognizer.transcribe(pcm, self.audio_rate))
        except Exception:
            if epoch == self.epoch:
                self.queue.put_nowait(LiveEvent("error", text="Local speech recognition failed"))
                self.queue.put_nowait(LiveEvent("closed"))
            return
        if text and epoch == self.epoch and not self.closed:
            self.queue.put_nowait(LiveEvent("transcript_in", text=text, final=final, args={"epoch": epoch}))

    async def events(self):
        while not self.closed:
            ev = await self.queue.get()
            if ev.kind == "transcript_in" and ev.args["epoch"] != self.epoch:
                continue
            yield ev

    async def close(self):
        self.closed = True
        self.latest = None
        self.invalidate()
        tasks = [t for t in (self.prefetch, self.recognition) if t]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.queue.put_nowait(LiveEvent("closed"))


def create(model, config, *, planner=None, silence_ms=400):
    if model != MODEL or config.provider != SPEC or planner is None or config.stt != "parakeet:v3":
        raise ValueError("Select Qwen MLX for local Live mode.")
    if issue := problem(config.stt):
        raise ValueError(issue)
    return LocalLive(planner, LocalTranscription(config.stt), silence_ms)
