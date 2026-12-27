"""Jarvis's ears: record from the microphone until you pause, then turn the speech into text with
faster-whisper (a free, local copy of OpenAI's Whisper). Audio stays in memory and is never saved or sent anywhere."""
import threading

import numpy as np

from core.config import load_yaml
from voice import devices, models

SAMPLE_RATE = 16000
BLOCK_SECONDS = 0.1
PRE_ROLL_SECONDS = 0.3
# Whisper sometimes "hears" these in near-silence. If that is ALL it heard, in a very short clip, ignore it.
PHANTOM_PHRASES = {"you", "thank you", "thanks", "thanks for watching", "bye", "okay", "so", "the end"}


class SpeechEndpointer:
    """Decides when you started and stopped talking, from the loudness of each 0.1 second block.
    Pure logic (no microphone), so it can be tested."""

    def __init__(self, silence_seconds=1.2, wait_for_speech_seconds=8.0, max_seconds=30.0, calibrate_seconds=0.4):
        self.silence_seconds = silence_seconds
        self.wait_for_speech_seconds = wait_for_speech_seconds
        self.max_seconds = max_seconds
        self.calibrate_blocks = max(1, int(calibrate_seconds / BLOCK_SECONDS))
        self.levels = []
        self.threshold = None
        self.elapsed = 0.0
        self.speech_seconds = 0.0
        self.quiet_run = 0.0
        self.started_at = None  # elapsed time when speech began
        self.state = "listening"  # listening | speaking | done | no_speech | too_long

    def feed(self, level):
        """Give one block's loudness (RMS). Returns the state."""
        if self.state in ("done", "no_speech", "too_long"):
            return self.state
        self.elapsed += BLOCK_SECONDS
        if self.threshold is None:
            self.levels.append(level)
            if len(self.levels) >= self.calibrate_blocks:
                floor = float(np.median(self.levels))
                self.threshold = max(floor * 3.0, 0.012)  # clearly louder than the room, and never tiny
            return self.state
        loud = level >= self.threshold
        if self.state == "listening":
            if loud:
                self.state, self.started_at = "speaking", self.elapsed
                self.speech_seconds += BLOCK_SECONDS
            elif self.elapsed >= self.wait_for_speech_seconds:
                self.state = "no_speech"
        else:
            if loud:
                self.quiet_run = 0.0
                self.speech_seconds += BLOCK_SECONDS
            else:
                self.quiet_run += BLOCK_SECONDS
                if self.quiet_run >= self.silence_seconds:
                    self.state = "done"
            if self.state == "speaking" and self.elapsed >= self.max_seconds:
                self.state = "too_long"
        return self.state


class Listener:
    def __init__(self):
        self._model = None
        self._cancel = threading.Event()  # set by cancel() (the web page's stop button)

    def cancel(self):
        """Stop a recording that is in progress (safe to call from another thread)."""
        self._cancel.set()

    def settings(self):
        return load_yaml("voice.yaml").get("input") or {}

    def load(self, console=None):
        """Load Whisper (the first time it downloads the model, roughly 0.5 GB for small.en)."""
        if self._model is not None:
            return
        cfg = self.settings()
        try:
            from faster_whisper import WhisperModel

            models.WHISPER_DIR.mkdir(parents=True, exist_ok=True)
            self._model = WhisperModel(
                cfg.get("whisper_model", "small.en"), device=cfg.get("device", "cpu"),
                compute_type=cfg.get("compute_type", "int8"), download_root=str(models.WHISPER_DIR),
            )
        except ImportError as e:
            raise RuntimeError("the listening package is not installed (run: pip install -r requirements.txt)") from e
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"the listening model could not start ({type(e).__name__}: {e}). Check the internet connection for the first download") from e

    def record(self, on_status=None, on_level=None):
        """Record one phrase. Returns (audio as float32 array or None, info dict).
        on_level(x) is called about ten times a second with the loudness (used to animate the web orb)."""
        self._cancel.clear()
        cfg = self.settings()
        lib = devices.sd()
        device = devices.resolve(cfg.get("microphone"), "input")
        end = SpeechEndpointer(
            silence_seconds=float(cfg.get("silence_seconds", 1.2)),
            wait_for_speech_seconds=float(cfg.get("wait_for_speech_seconds", 8)),
            max_seconds=float(cfg.get("max_record_seconds", 30)),
        )
        frames = int(SAMPLE_RATE * BLOCK_SECONDS)
        pre_roll_blocks = int(PRE_ROLL_SECONDS / BLOCK_SECONDS)
        blocks, peak = [], 0.0
        cancelled = False
        try:
            with lib.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=frames, device=device) as stream:
                while True:
                    if self._cancel.is_set():
                        cancelled = True
                        break
                    data, _overflow = stream.read(frames)
                    block = np.asarray(data, dtype=np.float32).reshape(-1)
                    level = float(np.sqrt(np.mean(block ** 2))) if block.size else 0.0
                    peak = max(peak, level)
                    if on_level:
                        on_level(level)
                    before = end.state
                    state = end.feed(level)
                    if state == "speaking" and before == "listening" and on_status:
                        on_status("hearing you")
                    if state == "listening":
                        blocks = (blocks + [block])[-pre_roll_blocks:]  # keep a little lead-in only
                    elif state in ("speaking", "done"):
                        blocks.append(block)
                    if state in ("done", "no_speech", "too_long"):
                        break
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"the microphone could not be used ({type(e).__name__}: {e}). See /devices") from e
        if cancelled:
            return None, {"state": "cancelled", "threshold": end.threshold or 0.0, "peak": peak, "speech_seconds": 0.0}
        info = {"state": end.state, "threshold": end.threshold or 0.0, "peak": peak, "speech_seconds": end.speech_seconds}
        if end.state == "no_speech":
            return None, info
        return np.concatenate(blocks) if blocks else None, info

    def transcribe(self, audio, speech_seconds=None):
        """Text from a recording ('' if nothing intelligible)."""
        self.load()
        cfg = self.settings()
        segments, _info = self._model.transcribe(
            audio, language=cfg.get("language", "en"), beam_size=3, vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500}, condition_on_previous_text=False, no_speech_threshold=0.6,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        short = (speech_seconds if speech_seconds is not None else len(audio) / SAMPLE_RATE) < 1.5
        if short and text.lower().strip(" .!?,") in PHANTOM_PHRASES:
            return ""
        return text

    def listen(self, console=None, on_status=None, on_level=None):
        """Record and transcribe. Returns (text, problem, info). Either text or problem is empty."""
        self.load(console)
        audio, info = self.record(on_status, on_level)
        if info.get("state") == "cancelled":
            return "", "Cancelled.", info
        if audio is None:
            return "", "I didn't hear anything. Check your microphone with /mictest, or start speaking sooner after pressing Enter.", info
        text = self.transcribe(audio, info["speech_seconds"])
        if not text:
            return "", "I couldn't make out any words. Try again a bit closer to the microphone.", info
        return text, "", info
