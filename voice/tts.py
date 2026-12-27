"""Jarvis's voice: Kokoro (a small, free, local speech model).

Long replies are spoken sentence by sentence: while one sentence plays, the next is being made, so speech
starts quickly. Press Ctrl+C to stop talking.
"""
import queue
import threading

import numpy as np

from core.config import load_yaml
from voice import devices, models
from voice.speech_text import clean_for_speech, limit_spoken, split_sentences


def loudness_envelope(audio, rate, step_seconds=0.04):
    """How loud the audio is every 40 ms, scaled 0..1. The web orb pulses to this while Jarvis talks."""
    step = max(1, int(rate * step_seconds))
    count = len(audio) // step
    if count == 0:
        return [], step_seconds
    frames = np.asarray(audio[: count * step], dtype=np.float32).reshape(count, step)
    levels = np.sqrt(np.mean(frames ** 2, axis=1))
    peak = float(levels.max()) or 1.0
    return [round(float(v) / peak, 3) for v in levels], step_seconds


class Speaker:
    def __init__(self):
        self._kokoro = None
        self._interrupt = threading.Event()  # set by stop() (the web page's stop button)

    def stop(self):
        """Stop talking (safe to call from another thread)."""
        self._interrupt.set()
        try:
            devices.sd().stop()
        except Exception:  # noqa: BLE001 - nothing playing, or no audio device
            pass

    # ---------- setup ----------

    def settings(self):
        return (load_yaml("voice.yaml").get("output") or {})

    def load(self, console=None):
        """Load the model (downloading it the first time). Raises RuntimeError with a plain message."""
        if self._kokoro is not None:
            return
        try:
            onnx, voices = models.ensure_kokoro(console)
            from kokoro_onnx import Kokoro

            self._kokoro = Kokoro(str(onnx), str(voices))
        except models.ModelDownloadError as e:
            raise RuntimeError(str(e)) from e
        except ImportError as e:
            raise RuntimeError("the speech package is not installed (run: pip install -r requirements.txt)") from e
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"the speech model could not start ({type(e).__name__}: {e})") from e

    def voices(self):
        self.load()
        return sorted(self._kokoro.get_voices())

    def current_voice(self):
        cfg = self.settings()
        voice = getattr(self, "voice_override", None) or cfg.get("voice", "bm_george")
        if self._kokoro is not None and voice not in self._kokoro.get_voices():
            voice = "bm_george"
        return voice

    def language_for(self, voice):
        """British voices (bm_/bf_) use en-gb, American ones en-us, whatever the config says."""
        if voice[:2] in ("bm", "bf"):
            return "en-gb"
        if voice[:2] in ("am", "af"):
            return "en-us"
        return self.settings().get("language", "en-gb")

    def set_voice(self, name):
        self.load()
        if name not in self._kokoro.get_voices():
            raise ValueError(f"unknown voice '{name}' (see /voices)")
        self.voice_override = name

    # ---------- speaking ----------

    def prepare(self, text):
        """The exact text that will be spoken (cleaned and shortened), or ''."""
        cfg = self.settings()
        spoken, _cut = limit_spoken(clean_for_speech(text), int(cfg.get("max_spoken_chars", 700)))
        return spoken

    def synthesize(self, sentence):
        cfg = self.settings()
        voice = self.current_voice()
        speed = min(2.0, max(0.5, float(cfg.get("speed", 1.0))))
        audio, rate = self._kokoro.create(sentence, voice=voice, speed=speed, lang=self.language_for(voice))
        return np.asarray(audio, dtype=np.float32), rate

    def speak(self, text, console=None, on_audio=None):
        """Speak `text`. Returns 'done', 'interrupted' or 'silent' (nothing to say).
        on_audio(levels, seconds_per_level) is called just before each sentence plays (animates the web orb)."""
        self._interrupt.clear()
        spoken = self.prepare(text)
        if not spoken:
            return "silent"
        self.load(console)
        lib = devices.sd()
        device = devices.resolve(self.settings().get("speaker"), "output")
        sentences = split_sentences(spoken)
        ready = queue.Queue(maxsize=2)
        stop = threading.Event()
        failure = []

        def producer():
            try:
                for sentence in sentences:
                    if stop.is_set():
                        return
                    ready.put(self.synthesize(sentence))
            except Exception as e:  # noqa: BLE001 - shown to the user by the caller
                failure.append(e)
            finally:
                ready.put(None)

        worker = threading.Thread(target=producer, daemon=True)
        worker.start()
        try:
            while True:
                item = ready.get()
                if item is None:
                    break
                if self._interrupt.is_set():
                    raise KeyboardInterrupt
                audio, rate = item
                if on_audio:
                    on_audio(*loudness_envelope(audio, rate))
                lib.play(audio, rate, device=device)
                lib.wait()
                if self._interrupt.is_set():
                    raise KeyboardInterrupt
        except KeyboardInterrupt:
            stop.set()
            lib.stop()
            while not ready.empty():  # let the producer finish quickly
                ready.get_nowait()
            return "interrupted"
        finally:
            stop.set()
        if failure:
            raise RuntimeError(f"speech failed ({type(failure[0]).__name__}: {failure[0]})")
        return "done"
