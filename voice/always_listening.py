#!/usr/bin/env python3
"""Multi-source always-listening GLaDOS client for Home Assistant.

Runs one Assist pipeline session per paired audio source, in parallel.
Each source pairs an input device with the output device that belongs to
it (matched by device base name): the built-in mic answers on the built-in
speakers, a headset mic answers on the headset. Responses are never routed
to a device other than the one paired with the input that woke the session.

Device hot-plug is handled by a rescan loop: connecting a headset starts a
new session for it; disconnecting stops that session. A device that streams
all-zero frames (sleeping Bluetooth headset) is marked dead and retried
after DEAD_DEVICE_TTL_S.

Memory: after each exchange the transcript (user text from stt-end,
assistant text from tts-start) is sent to the local LLM, which extracts
durable facts/preferences into voice/memory.md. That file is exposed to
the conversation agent via the glados_memory sensor, so learned memory
reaches every future turn. Manage it by hand with voice/memory.py.

Audio sources:
  mic   - multi-source manager over all paired devices (default, real use)
  file  - a wav file looped as fake microphone audio (testing; single
          session, output on the system default device)
"""

import argparse
import asyncio
import io
import json
import logging
import re
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import miniaudio
import numpy as np
import requests
import sounddevice as sd
import websockets

import memorylib

SAMPLE_RATE = 16000
FRAME_BYTES = 320  # 10 ms of 16-bit mono PCM
VOICE_DIR = Path("/Users/codeneko/homeassistant/voice")
SOURCES_CONFIG = VOICE_DIR / "sources.json"
DEFAULT_HA_URL = "ws://localhost:8123/api/websocket"
DEFAULT_TOKEN_FILE = Path("/Users/codeneko/homeassistant/glados")

# Cap a single pipeline session; the run is cancelled on disconnect anyway.
SESSION_TIMEOUT_S = 86400
# Seconds of pre-wake-word audio buffered for STT context.
AUDIO_SECONDS_TO_BUFFER = 2
# Extra silence (s) to keep the mic muted after TTS playback ends, so the
# speaker output never feeds back into wake word / STT.
PLAYBACK_TAIL_S = 0.75
# Bounded waits: a half-started or unresponsive HA must not hang us forever;
# on timeout the session is aborted and retried. Idle listening (waiting for
# "GLaDOS") is intentionally UNBOUNDED — silence is normal there.
HANDSHAKE_TIMEOUT_S = 10
RUN_START_TIMEOUT_S = 30
RESPONSE_TIMEOUT_S = 120
CONVERSATION_WINDOW_S = 600  # reuse conversation for short-term memory

# A real microphone never produces pure digital zero; a dead/disconnected one
# (e.g. a Bluetooth headset that went to sleep) does. After this many all-zero
# 10 ms frames we declare the device dead.
MAX_SILENT_FRAMES = 500  # ~5 s of silence
# A disconnected BT headset stays "dead" for an hour before we try it again.
DEAD_DEVICE_TTL_S = 3600
# How often the manager re-scans audio devices for new/removed sources.
RESCAN_INTERVAL_S = 5
# Minimum seconds between memory-update LLM calls (global debounce).
MEMORY_MIN_INTERVAL_S = 20

LOG = logging.getLogger("glados")

# Serializes sd.play/sd.wait across sessions (sounddevice keeps global state
# for the simple play API). Concurrent responses then queue instead of
# racing; each still plays only on its own paired output device.
PLAYBACK_LOCK = threading.Lock()

# ---------------------------------------------------------------------------
# Device pairing
# ---------------------------------------------------------------------------

# Words that differ between a device's mic and speaker sides but carry no
# identity (e.g. "MacBook Pro Microphone" vs "MacBook Pro Speakers").
_NAME_NOISE = re.compile(
    r"\b(microphone|mic|speakers?|stereo|mono|headset|headphones?|"
    r"hands-?free|headset|aggregate|default|input|output|channel)\b",
    re.I,
)


def base_name(name: str) -> str:
    """Normalize a device name to its identity part."""
    n = _NAME_NOISE.sub(" ", name)
    n = re.sub(r"[^a-z0-9]+", " ", n.lower()).strip()
    return n


@dataclass(frozen=True)
class Pair:
    """An input device and the output device it must answer on."""

    name: str
    input_idx: int
    output_idx: int
    input_name: str
    output_name: str


def load_source_config() -> dict:
    try:
        return json.loads(SOURCES_CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def enumerate_pairs() -> dict[str, Pair]:
    """Find input/output device pairs by matching base names.

    Explicit ``extra_pairs`` in sources.json win; then automatic matching.
    Inputs in ``ignored_inputs`` (substring match) are skipped. An input
    with no matching output is skipped — output must align to input.
    """
    cfg = load_source_config()
    ignored = [s.lower() for s in cfg.get("ignored_inputs", [])]
    devices = sd.query_devices()
    inputs = [
        (i, d)
        for i, d in enumerate(devices)
        if d["max_input_channels"] > 0
        and not any(s in d["name"].lower() for s in ignored)
    ]
    outputs = [(i, d) for i, d in enumerate(devices) if d["max_output_channels"] > 0]

    pairs: dict[str, Pair] = {}

    def _match_output(in_name: str) -> tuple[int, str] | None:
        in_base = base_name(in_name)
        if not in_base:
            return None
        best = None
        for i, d in outputs:
            out_base = base_name(d["name"])
            if not out_base:
                continue
            if out_base == in_base or in_base.startswith(out_base) or out_base.startswith(in_base):
                # Prefer the longest common identity (most specific match).
                if best is None or len(out_base) > len(base_name(best[1])):
                    best = (i, d["name"])
        return best

    # Automatic pairing first.
    for i, d in inputs:
        m = _match_output(d["name"])
        if m:
            pairs[base_name(d["name"])] = Pair(
                name=base_name(d["name"]),
                input_idx=i,
                output_idx=m[0],
                input_name=d["name"],
                output_name=m[1],
            )

    # Explicit overrides/additions from config.
    for spec in cfg.get("extra_pairs", []):
        in_sub = str(spec.get("input_contains", "")).lower()
        out_sub = str(spec.get("output_contains", "")).lower()
        name = str(spec.get("name", f"{in_sub}->{out_sub}"))
        in_dev = next(
            ((i, d) for i, d in inputs if in_sub in d["name"].lower()), None
        )
        out_dev = next(
            ((i, d) for i, d in outputs if out_sub in d["name"].lower()), None
        )
        if in_dev and out_dev:
            pairs[name] = Pair(
                name=name,
                input_idx=in_dev[0],
                output_idx=out_dev[0],
                input_name=in_dev[1]["name"],
                output_name=out_dev[1]["name"],
            )
    return pairs


# ---------------------------------------------------------------------------
# Audio source (pinned input device)
# ---------------------------------------------------------------------------


class DeviceGoneError(RuntimeError):
    """The pinned input device died or disappeared."""


class PinnedMicSource:
    """16 kHz mono int16 frames from one specific input device."""

    def __init__(self, device_idx: int, device_name: str) -> None:
        self.device_idx = device_idx
        self.device_name = device_name
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=400)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stream: sd.InputStream | None = None

    def _callback(self, indata, frame_count, time_info, status) -> None:
        if status:
            LOG.warning("[%s] mic input status: %s", self.device_name, status)
        data = indata.tobytes()
        assert self._loop is not None
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, data)
        except asyncio.QueueFull:
            pass  # consumer is busy (e.g. TTS playing); drop the frame

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        try:
            stream = sd.InputStream(
                device=self.device_idx,
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="int16",
                callback=self._callback,
                blocksize=FRAME_BYTES // 2,
            )
            stream.start()
        except Exception as e:
            raise DeviceGoneError(
                f"input device {self.device_name!r} unusable: {e}"
            ) from e
        self._stream = stream

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None

    async def frames(self):
        while True:
            yield await self._queue.get()


class FileSource:
    """Loops a wav file as fake microphone audio (for testing)."""

    device_idx = None
    device_name = "file"

    def __init__(self, path: str) -> None:
        with wave.open(path) as w:
            if w.getframerate() != SAMPLE_RATE or w.getnchannels() != 1:
                raise SystemExit(f"test wav must be {SAMPLE_RATE} Hz mono: {path}")
            self._audio = w.readframes(w.getnframes())
        # Silence padding so the loop has gaps between repetitions.
        self._silence = b"\x00" * (SAMPLE_RATE * 2)

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    async def frames(self):
        while True:
            for i in range(0, len(self._audio), FRAME_BYTES):
                yield self._audio[i : i + FRAME_BYTES]
                await asyncio.sleep(FRAME_BYTES / 2 / SAMPLE_RATE)
            for i in range(0, len(self._silence), FRAME_BYTES):
                yield self._silence[i : i + FRAME_BYTES]


# ---------------------------------------------------------------------------
# Memory updates (background, debounced)
# ---------------------------------------------------------------------------


class MemoryUpdater:
    """Debounced, serialized memory extraction from exchange transcripts."""

    def __init__(self) -> None:
        self._last_run = 0.0
        self._lock = asyncio.Lock()
        self._pending: tuple[str, str] | None = None

    def submit(self, user_text: str, assistant_text: str) -> None:
        """Queue an exchange for memory extraction (fire and forget)."""
        user_text = (user_text or "").strip()
        assistant_text = (assistant_text or "").strip()
        if len(user_text) < 4 or not assistant_text:
            return
        if time.monotonic() - self._last_run < MEMORY_MIN_INTERVAL_S:
            LOG.debug("memory update debounced; keeping latest exchange only")
        self._pending = (user_text, assistant_text)
        asyncio.get_running_loop().create_task(self._maybe_run())

    async def _maybe_run(self) -> None:
        async with self._lock:
            if self._pending is None:
                return
            user_text, assistant_text = self._pending
            self._pending = None
            if time.monotonic() - self._last_run < MEMORY_MIN_INTERVAL_S:
                await asyncio.sleep(
                    MEMORY_MIN_INTERVAL_S - (time.monotonic() - self._last_run)
                )
            self._last_run = time.monotonic()
            try:
                log_lines = await asyncio.to_thread(
                    memorylib.learn_from_exchange, user_text, assistant_text
                )
                for line in log_lines:
                    LOG.info("memory: %s", line)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOG.warning("memory update failed", exc_info=True)


# ---------------------------------------------------------------------------
# One Assist pipeline session bound to a single source pair
# ---------------------------------------------------------------------------


class AssistClient:
    """Always-listening session pinned to one input/output device pair."""

    def __init__(
        self,
        source_name: str,
        source_factory,
        ha_url: str,
        token: str,
        output_device: int | None,
        memory_updater: MemoryUpdater | None = None,
    ) -> None:
        self.source_name = source_name
        self.source_factory = source_factory
        self.ha_url = ha_url
        self.token = token
        # None -> system default output (file/test mode).
        self.output_device = output_device
        self.memory_updater = memory_updater
        self._mute_until = 0.0
        self._conversation_id: str | None = None
        self._conversation_at = 0.0
        # Transcript of the current turn, for memory extraction.
        self._user_text = ""
        self._assistant_text = ""

    async def run_forever(self) -> None:
        backoff = 1.0
        while True:
            try:
                await self.session()
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except DeviceGoneError as e:
                # Let the manager decide (dead-device TTL / hot-plug).
                LOG.warning("[%s] device gone: %s", self.source_name, e)
                raise
            except Exception:
                LOG.exception("[%s] session failed; retrying in %.1fs", self.source_name, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)

    async def session(self) -> None:
        source = self.source_factory()
        async with websockets.connect(
            self.ha_url, max_size=None, ping_interval=20, ping_timeout=30
        ) as ws:
            # Authenticate (bounded so a half-started HA can't hang us)
            await asyncio.wait_for(ws.recv(), timeout=HANDSHAKE_TIMEOUT_S)  # hello
            await ws.send(json.dumps({"type": "auth", "access_token": self.token}))
            while True:
                msg = json.loads(
                    await asyncio.wait_for(ws.recv(), timeout=HANDSHAKE_TIMEOUT_S)
                )
                if msg.get("type") == "auth_ok":
                    break
                if msg.get("type") == "auth_invalid":
                    raise RuntimeError("HA rejected the access token")

            run_id = 1
            run_req = {
                "id": run_id,
                "type": "assist_pipeline/run",
                "start_stage": "wake_word",
                "end_stage": "tts",
                "timeout": SESSION_TIMEOUT_S,
                # timeout=0 -> no wake-word VAD timeout: listen until
                # "glados" is actually said.
                "input": {
                    "sample_rate": SAMPLE_RATE,
                    "timeout": 0,
                    "audio_seconds_to_buffer": AUDIO_SECONDS_TO_BUFFER,
                },
            }
            # Reuse the recent conversation so the agent has short-term
            # memory across wake-word turns (per source).
            if self._conversation_id and (
                time.monotonic() - self._conversation_at < CONVERSATION_WINDOW_S
            ):
                run_req["conversation_id"] = self._conversation_id
            await ws.send(json.dumps(run_req))

            handler_id: int | None = None
            streamer: asyncio.Task | None = None
            expecting_response = False  # True once a wake word was detected
            try:
                while True:
                    if handler_id is None:
                        timeout = RUN_START_TIMEOUT_S  # bound the wait for run-start
                    elif expecting_response:
                        timeout = RESPONSE_TIMEOUT_S   # pipeline should be producing events
                    else:
                        timeout = None                 # idle listening: silence is normal
                    raw = (
                        await asyncio.wait_for(ws.recv(), timeout=timeout)
                        if timeout
                        else await ws.recv()
                    )
                    if isinstance(raw, bytes):
                        continue  # we are the binary sender; ignore
                    msg = json.loads(raw)
                    if msg.get("id") != run_id:
                        continue
                    event = msg.get("event") or {}
                    etype = event.get("type")
                    data = event.get("data") or {}

                    if etype == "run-start":
                        handler_id = data["runner_data"]["stt_binary_handler_id"]
                        source.start()
                        streamer = asyncio.create_task(
                            self._stream_audio(ws, source, handler_id)
                        )
                        LOG.info(
                            "[%s] listening on %s… (say “GLaDOS”)",
                            self.source_name,
                            source.device_name,
                        )

                    elif etype == "wake_word-end" and data.get("wake_word_output"):
                        out = data["wake_word_output"]
                        expecting_response = True  # STT->LLM->TTS should now flow
                        self._user_text = ""
                        self._assistant_text = ""
                        LOG.info(
                            "[%s] wake word detected: %s",
                            self.source_name,
                            out.get("wake_word_phrase"),
                        )

                    elif etype == "stt-end":
                        self._user_text = (data.get("stt_output") or {}).get("text", "")

                    elif etype == "tts-start":
                        self._assistant_text = data.get("tts_input", "")

                    elif etype in ("stt-start", "intent-start", "llm-start", "wake_word-start"):
                        LOG.debug("[%s] pipeline stage: %s", self.source_name, etype)

                    elif etype == "tts-end":
                        tts = data.get("tts_output") or {}
                        if url := tts.get("url"):
                            await self._play_tts(url, tts.get("mime_type", "audio/mpeg"))

                    elif etype in ("run-end", "error"):
                        cid = data.get("conversation_id") or (
                            (data.get("result") or {}).get("conversation_id")
                        )
                        if cid:
                            self._conversation_id = cid
                            self._conversation_at = time.monotonic()
                        extra = f" {data}" if etype == "error" else ""
                        LOG.info(
                            "[%s] session ended (%s)%s — resuming",
                            self.source_name,
                            etype,
                            extra,
                        )
                        self._schedule_memory_update()
                        break
            finally:
                if streamer is not None:
                    streamer.cancel()
                    try:
                        await streamer
                    except (asyncio.CancelledError, Exception):
                        pass
                source.stop()

    def _schedule_memory_update(self) -> None:
        if self.memory_updater is None:
            return
        try:
            self.memory_updater.submit(self._user_text, self._assistant_text)
        except RuntimeError:
            pass  # no running loop (shutdown)

    async def _stream_audio(self, ws, source, handler_id: int) -> None:
        prefix = bytes([handler_id])
        loop = asyncio.get_running_loop()
        silent_run = 0
        try:
            async for frame in source.frames():
                if loop.time() < self._mute_until:
                    continue  # TTS is playing; drop mic audio (feedback guard)
                if not any(frame):
                    # all-zero frame: a live mic never does this. A dead input
                    # device (e.g. BT headset asleep) streams pure silence.
                    silent_run += 1
                    if silent_run >= MAX_SILENT_FRAMES:
                        raise DeviceGoneError(
                            f"input device {source.device_name!r} went silent"
                        )
                else:
                    silent_run = 0
                await ws.send(prefix + frame)
        except asyncio.CancelledError:
            pass
        except DeviceGoneError as e:
            LOG.error("[%s] %s", self.source_name, e)
            # Unblock the main loop (stuck in ws.recv) so the session exits.
            try:
                await ws.close()
            except Exception:
                pass
        except Exception as e:
            LOG.error("[%s] audio stream aborted: %s", self.source_name, e)
            try:
                await ws.close()
            except Exception:
                pass

    async def _play_tts(self, url: str, mime_type: str) -> None:
        LOG.info("[%s] playing response…", self.source_name)
        loop = asyncio.get_running_loop()
        t_fetch = time.monotonic()
        pcm, rate = await loop.run_in_executor(None, self._fetch_audio, url, mime_type)
        fetch_s = time.monotonic() - t_fetch
        duration = len(pcm) / 2 / rate if rate else 0.0
        # Mute the mic for the whole playback plus a tail so the speaker
        # output is never re-captured.
        self._mute_until = loop.time() + duration + PLAYBACK_TAIL_S
        t_play = time.monotonic()
        await loop.run_in_executor(None, self._play_pcm, pcm, rate)
        play_s = time.monotonic() - t_play
        LOG.info(
            "[%s] response done: fetch=%.1fs audio=%.1fs@%dHz playback=%.1fs",
            self.source_name,
            fetch_s,
            duration,
            rate or 0,
            play_s,
        )

    def _fetch_audio(self, url: str, mime_type: str) -> tuple[bytes, int]:
        resp = requests.get(
            f"http://localhost:8123{url}",
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=60,
        )
        resp.raise_for_status()
        content = resp.content

        # WAV: use the stdlib reader.
        if mime_type in ("audio/wav", "audio/x-wav") or content[:4] == b"RIFF":
            with wave.open(io.BytesIO(content)) as w:
                return w.readframes(w.getnframes()), w.getframerate()

        # MP3 (piper's default): decode to 16-bit PCM.
        decoded = miniaudio.mp3_read_s16(content)
        pcm = bytes(decoded.samples)
        if decoded.nchannels > 1:
            audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
            audio = audio.reshape(-1, decoded.nchannels).mean(axis=1)
            pcm = audio.astype(np.int16).tobytes()
        return pcm, int(decoded.sample_rate)

    def _play_pcm(self, pcm: bytes, rate: int) -> None:
        audio = np.frombuffer(pcm, dtype=np.int16)
        # Strict source alignment: play ONLY on the paired output device.
        # (self.output_device is None -> system default, test mode only.)
        with PLAYBACK_LOCK:
            sd.play(audio, samplerate=rate, device=self.output_device)
            sd.wait()
            name = (
                "default"
                if self.output_device is None
                else sd.query_devices(self.output_device)["name"]
            )
            LOG.info("[%s] played response on %r", self.source_name, name)


# ---------------------------------------------------------------------------
# Multi-source manager
# ---------------------------------------------------------------------------


@dataclass
class _SessionHandle:
    pair: Pair
    task: asyncio.Task
    started_at: float


class MultiSourceManager:
    """Keeps one AssistClient running per available device pair."""

    def __init__(self, ha_url: str, token: str) -> None:
        self.ha_url = ha_url
        self.token = token
        self.memory_updater = MemoryUpdater()
        self._sessions: dict[str, _SessionHandle] = {}
        # pair name -> monotonic time it was found dead
        self._dead: dict[str, float] = {}

    async def run(self) -> None:
        LOG.info("multi-source manager starting (rescan every %ds)", RESCAN_INTERVAL_S)
        while True:
            try:
                self._reconcile()
            except Exception:
                LOG.exception("reconcile failed")
            await asyncio.sleep(RESCAN_INTERVAL_S)

    def _reconcile(self) -> None:
        pairs = enumerate_pairs()
        now = time.monotonic()

        # Stop sessions whose devices are gone or whose indices shifted.
        for name, handle in list(self._sessions.items()):
            pair = pairs.get(name)
            if pair is None:
                LOG.info("[%s] device pair vanished; stopping session", name)
                handle.task.cancel()
                del self._sessions[name]
                continue
            if (pair.input_idx, pair.output_idx) != (handle.pair.input_idx, handle.pair.output_idx):
                LOG.info("[%s] device indices shifted; restarting session", name)
                handle.task.cancel()
                del self._sessions[name]

        # Start sessions for new pairs (unless recently dead).
        for name, pair in pairs.items():
            if name in self._sessions:
                continue
            dead_at = self._dead.get(name)
            if dead_at is not None and now - dead_at < DEAD_DEVICE_TTL_S:
                continue
            self._dead.pop(name, None)
            self._start(pair)

        # Reap finished sessions (device-gone or fatal errors).
        for name, handle in list(self._sessions.items()):
            if handle.task.done():
                exc = handle.task.exception() if not handle.task.cancelled() else None
                del self._sessions[name]
                if exc is not None and not isinstance(exc, DeviceGoneError):
                    LOG.warning("[%s] session ended: %r", name, exc)

    def _start(self, pair: Pair) -> None:
        LOG.info(
            "starting source %r: mic=%r -> speakers=%r",
            pair.name,
            pair.input_name,
            pair.output_name,
        )
        client = AssistClient(
            source_name=pair.name,
            source_factory=lambda p=pair: PinnedMicSource(p.input_idx, p.input_name),
            ha_url=self.ha_url,
            token=self.token,
            output_device=pair.output_idx,
            memory_updater=self.memory_updater,
        )
        task = asyncio.create_task(self._run_tracked(pair, client))
        self._sessions[pair.name] = _SessionHandle(
            pair=pair, task=task, started_at=time.monotonic()
        )

    async def _run_tracked(self, pair: Pair, client: AssistClient) -> None:
        try:
            await client.run_forever()
        except DeviceGoneError as e:
            self._dead[pair.name] = time.monotonic()
            LOG.warning(
                "[%s] marked dead for %ds: %s", pair.name, DEAD_DEVICE_TTL_S, e
            )
            raise


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        choices=["mic", "file"],
        default="mic",
        help="mic = multi-source manager (default); file = test wav loop",
    )
    parser.add_argument("--wav", help="wav file for --source file")
    parser.add_argument("--ha-url", default=DEFAULT_HA_URL)
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s"
    )

    token = args.token_file.read_text().strip()

    if args.source == "file":
        if not args.wav:
            raise SystemExit("--wav is required with --source file")

        async def _file_mode() -> None:
            updater = MemoryUpdater()
            client = AssistClient(
                source_name="file",
                source_factory=lambda: FileSource(args.wav),
                ha_url=args.ha_url,
                token=token,
                output_device=None,  # default output; test mode
                memory_updater=updater,
            )
            await client.run_forever()

        try:
            asyncio.run(_file_mode())
        except KeyboardInterrupt:
            pass
    else:
        manager = MultiSourceManager(args.ha_url, token)
        try:
            asyncio.run(manager.run())
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()