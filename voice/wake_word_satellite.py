#!/usr/bin/env python3
"""Wyoming wake-word detection satellite backed by openWakeWord.

Serves the Wyoming protocol over TCP so Home Assistant's built-in
wake_word integration can stream 16 kHz PCM and receive detection events.
Each .onnx file in --models-dir is one wake word model (name = file stem).
"""

import argparse
import asyncio
import difflib
import logging
import re
import time
from collections import deque
from pathlib import Path
from typing import Callable, Dict, Optional, Set

import numpy as np

from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import Event
from wyoming.info import Attribution, Describe, Info, WakeModel, WakeProgram
from wyoming.server import AsyncEventHandler, AsyncTcpServer
from wyoming.wake import Detect, Detection, NotDetected

_LOGGER = logging.getLogger(__name__)

ATTRIBUTION = Attribution(
    name="openWakeWord",
    url="https://github.com/dscripka/openWakeWord",
)

SAMPLE_RATE = 16000
# The custom "glados" model fires on lots of non-wake-word audio (eval FPR ~7%
# at threshold 0.5; negatives score up to 0.999). Verify candidates with a
# speech recognizer: only accept the detection if "GLaDOS" is actually heard.
VERIFY_WINDOW_S = 3.0    # seconds of recent audio kept for verification
VERIFY_WINDOW_SAMPLES = int(SAMPLE_RATE * VERIFY_WINDOW_S)
VERIFY_COOLDOWN_S = 2.0  # min gap between verifications (same-burst guard)
# Stage-1 must ALREADY be a near-miss of the wake word for the prompted
# re-transcription to run. Ambient speech (TV, conversations) never
# reaches the prompt; without this gate, whisper with
# initial_prompt="GLaDOS" hallucinates the wake word on any multi-word
# sentence. Measured: false PASSes have max ratio <= 0.50, real
# misheard attempts score >= ~0.75.
NEAR_MISS_RATIO = 0.65
WHISPER_MODEL_DIR = "/Users/codeneko/homeassistant/voice/models/whisper"
GLADOS_RE = re.compile(r"g[\s-]?lad[\s-]?os", re.IGNORECASE)


def _max_window_ratio(text: str) -> float:
    """Best difflib ratio of any 6-char letters-only window vs 'glados'."""
    t = re.sub(r"[^a-z]", "", text.lower())
    if len(t) < 4:
        return 0.0
    target = "glados"
    n = len(target)
    return max(
        difflib.SequenceMatcher(None, t[i : i + n], target).ratio()
        for i in range(len(t) - n + 1)
    )


def _transcript_matches(text: str) -> bool:
    """True if the transcript plausibly contains 'GLaDOS' (fuzzy for ASR variants).

    Handles split spellings like "Gila dos" by sliding a 6-char window over the
    letter-only text and comparing against "glados". A 0.8 ratio floor keeps
    common words like "glass" (0.73) out while catching "gilado"/"glasdo" (~0.83).
    """
    if not text:
        return False
    if GLADOS_RE.search(text):
        return True
    return _max_window_ratio(text) >= 0.8


class WakeWordHandler(AsyncEventHandler):
    """Handles one HA connection: describe + detect/audio stream."""

    def __init__(
        self,
        reader,
        writer,
        model,
        phrases: Dict[str, str],
        threshold: float,
        verifier: Optional[Callable[..., str]] = None,
    ) -> None:
        super().__init__(reader, writer)
        self.model = model
        self.phrases = phrases
        self.threshold = threshold
        self.verifier = verifier
        self.requested: Optional[Set[str]] = None
        self.detected = False
        # Recent audio (int16 samples) for STT verification of candidates.
        self._audio_buf: deque[np.ndarray] = deque()
        self._buf_len = 0
        self._last_verify = float("-inf")
        self._last_score_log = 0.0
        # In-flight verification task (per handler); new candidates are skipped
        # while one is running instead of queuing behind it.
        self._verify_task: Optional[asyncio.Task] = None

    def _push_audio(self, audio: np.ndarray) -> None:
        self._audio_buf.append(audio)
        self._buf_len += len(audio)
        while self._buf_len > VERIFY_WINDOW_SAMPLES and len(self._audio_buf) > 1:
            self._buf_len -= len(self._audio_buf.popleft())

    def _verify_sync(self, window: np.ndarray) -> bool:
        rms = float(np.sqrt((window.astype(np.float64) ** 2).mean())) if len(window) else 0.0
        audio_f32 = window.astype(np.float32) / 32768.0
        text = self.verifier(audio_f32)
        ok = _transcript_matches(text)
        if not ok and len(text.split()) >= 3 and _max_window_ratio(text) >= NEAR_MISS_RATIO:
            # Quiet wake-word attempts get misheard by whisper ("G laddles",
            # "Alexa..."). A prompted re-transcription recovers them, but the
            # prompt makes whisper hallucinate "GLaDOS" on pure noise and on
            # ANY multi-word sentence — so only run it when stage 1 heard
            # actual speech (>=3 words) AND that speech is itself a near-miss
            # of the wake word. Random ambient speech (measured max ratio
            # <= 0.50) never qualifies; genuine mishearings score >= ~0.75.
            text2 = self.verifier(audio_f32, prompt="GLaDOS")
            if _transcript_matches(text2):
                ok = True
                text = f"{text} -> {text2}"
        _LOGGER.info(
            "wake-word verification %s (handler=%d window=%d rms=%.1f transcript: %r)",
            "PASS" if ok else "REJECT", id(self), len(window), rms, text,
        )
        return ok

    async def _verify(self, window: np.ndarray) -> bool:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._verify_sync, window)

    def _info(self) -> Info:
        models = [
            WakeModel(
                name=name,
                languages=["en"],
                phrase=self.phrases.get(name),
                attribution=ATTRIBUTION,
                installed=True,
                description=None,
                version=None,
            )
            for name in self.phrases
        ]
        program = WakeProgram(
            name="openwakeword",
            models=models,
            attribution=ATTRIBUTION,
            installed=True,
            description="openWakeWord wake word detection",
            version=None,
        )
        return Info(wake=[program])

    def _reset_model(self) -> None:
        # openWakeWord's reset() seeds the 16-frame context window with random
        # data, which makes scores for early audio non-deterministic. Prime the
        # model with ~1s of real silence so the context is always genuine audio.
        self.model.reset()
        for _ in range(12):
            self.model.predict(np.zeros(1280, dtype=np.int16))
        self._audio_buf.clear()
        self._buf_len = 0

    async def handle_event(self, event: Event) -> bool:
        if Describe.is_type(event.type):
            await self.write_event(self._info().event())
            _LOGGER.debug("Sent info")
            return True

        if Detect.is_type(event.type):
            detect = Detect.from_event(event)
            self.requested = set(detect.names) if detect.names else None
            self.detected = False
            self._last_verify = float("-inf")
            self._reset_model()
            _LOGGER.debug("Detect requested: %s", self.requested)
            return True

        if AudioStart.is_type(event.type):
            self._reset_model()
            self.detected = False
            self._last_verify = float("-inf")
            return True

        if AudioChunk.is_type(event.type):
            chunk = AudioChunk.from_event(event)
            audio = np.frombuffer(chunk.audio, dtype=np.int16)
            self._push_audio(audio)
            scores = self.model.predict(audio)
            best = max(scores.items(), key=lambda kv: kv[1]) if scores else (None, 0.0)
            _LOGGER.debug("scores=%s best=%s detected=%s", {k: round(v, 3) for k, v in scores.items()}, best, self.detected)
            # Throttled INFO log so live testing shows whether the model is
            # responding to real audio at all.
            now = time.monotonic()
            if not self.detected and now - self._last_score_log >= 2.0:
                self._last_score_log = now
                _LOGGER.info(
                    "oww handler=%d best=%s score=%.3f (threshold %.2f, models=%d)",
                    id(self), best[0], best[1], self.threshold, len(self.model.models),
                )
            if not self.detected:
                candidate = next(
                    (
                        (n, s)
                        for n, s in scores.items()
                        if (self.requested is None or n in self.requested) and s >= self.threshold
                    ),
                    None,
                )
                if candidate is not None:
                    name, score = candidate
                    now = time.monotonic()
                    verify_busy = (
                        self._verify_task is not None and not self._verify_task.done()
                    )
                    if verify_busy or now - self._last_verify < VERIFY_COOLDOWN_S:
                        # A verification is already running (or we just ran one):
                        # skip this candidate instead of queuing behind it. The
                        # next burst re-checks with fresh audio.
                        return True
                    self._last_verify = now
                    window = np.concatenate(list(self._audio_buf))[-VERIFY_WINDOW_SAMPLES:]

                    async def _verify_candidate() -> None:
                        try:
                            ok = await self._verify(window) if self.verifier else True
                        except Exception:  # noqa: BLE001 - verifier crash must not kill the stream
                            _LOGGER.exception("wake-word verification crashed")
                            return
                        if ok and not self.detected:
                            _LOGGER.info(
                                "Wake word '%s' detected (score %.3f%s)",
                                name, score, ", verified" if self.verifier else "",
                            )
                            self.detected = True
                            try:
                                await self.write_event(Detection(name=name).event())
                            except Exception:  # noqa: BLE001 - client went away mid-verify
                                pass

                    # Run in the background. Awaiting here would stall this
                    # connection's event processing for the whole verification
                    # (2-8s), queueing up audio and chaining verifications back
                    # to back whenever noise keeps producing candidates.
                    self._verify_task = asyncio.create_task(_verify_candidate())
            return True

        if AudioStop.is_type(event.type):
            _LOGGER.debug("audio-stop: detected=%s", self.detected)
            if not self.detected:
                await self.write_event(NotDetected().event())
            return False

        _LOGGER.debug("Unhandled event type: %s", event.type)
        return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=10203)
    parser.add_argument(
        "--models-dir",
        required=True,
        help="Directory containing wake word .onnx models",
    )
    parser.add_argument("--threshold", type=float, default=0.5)
    args = parser.parse_args()

    import os

    level = os.environ.get("WAKE_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO), format="%(asctime)s %(name)s %(levelname)s %(message)s")

    models_dir = Path(args.models_dir)
    model_paths = sorted(models_dir.glob("*.onnx"))
    if not model_paths:
        raise SystemExit(f"No .onnx wake word models found in {models_dir}")

    from openwakeword.model import Model

    phrases = {p.stem: p.stem for p in model_paths}
    _LOGGER.info(
        "Loading %d wake word model(s): %s", len(model_paths), list(phrases)
    )
    model = Model(
        wakeword_models=[str(p) for p in model_paths],
        inference_framework="onnx",
    )

    verifier = None
    try:
        from faster_whisper import WhisperModel

        _LOGGER.info("Loading verification model (faster-whisper small.en)…")
        wm = WhisperModel(
            "small.en",
            device="cpu",
            compute_type="int8",
            download_root=WHISPER_MODEL_DIR,
        )

        def verify(audio_f32: np.ndarray, prompt: Optional[str] = None) -> str:
            kwargs = dict(
                language="en", beam_size=1, condition_on_previous_text=False
            )
            if prompt is not None:
                # initial_prompt biases whisper toward the wake word. It also
                # makes whisper hallucinate "GLaDOS" on pure noise and on
                # ordinary speech, so callers must only use it for near-miss
                # wake-word transcripts (see _verify_sync).
                kwargs["initial_prompt"] = prompt
            segments, _info = wm.transcribe(audio_f32, **kwargs)
            return " ".join(seg.text for seg in segments).strip()

        verifier = verify
    except Exception:
        _LOGGER.exception(
            "verification model failed to load; falling back to score-only detection"
        )

    def handler_factory(reader, writer) -> WakeWordHandler:
        # openwakeword keeps a per-instance context window (last ~16 frames).
        # Sharing one Model across concurrent handlers cross-contaminates the
        # predictions: real wake words get suppressed to ~0 while noise scores
        # ~1.0. Each connection gets its own instance (~45 ms to load).
        handler_model = Model(
            wakeword_models=[str(p) for p in model_paths],
            inference_framework="onnx",
        )
        return WakeWordHandler(reader, writer, handler_model, phrases, args.threshold, verifier)

    server = AsyncTcpServer(args.host, args.port)
    _LOGGER.info("Wake word satellite listening on tcp://%s:%d", args.host, args.port)
    import asyncio

    asyncio.run(server.run(handler_factory))


if __name__ == "__main__":
    main()
