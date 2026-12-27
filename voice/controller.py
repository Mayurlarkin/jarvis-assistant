"""The one object main.py talks to for voice: listen, speak, status, and the "when to speak" rule."""
import importlib.util

from core.config import load_yaml
from voice import devices
from voice.stt import Listener
from voice.tts import Speaker

PACKAGES = ("faster_whisper", "kokoro_onnx", "sounddevice")


class VoiceController:
    def __init__(self):
        self.listener = Listener()
        self.speaker = Speaker()
        self.override = None  # None = follow config, "always" or "never" (set by /voice on|off)

    # ---------- state ----------

    def enabled(self):
        return bool(load_yaml("voice.yaml").get("enabled", True))

    def missing_packages(self):
        return [p for p in PACKAGES if importlib.util.find_spec(p) is None]

    def speak_mode(self):
        return self.override or load_yaml("voice.yaml").get("speak", "when_spoken")

    def should_speak(self, spoke_to_jarvis):
        mode = self.speak_mode()
        return mode == "always" or (mode == "when_spoken" and spoke_to_jarvis)

    def set_mode(self, word):
        """word: on | off | auto. Returns a message."""
        word = (word or "").lower()
        if word == "on":
            self.override = "always"
        elif word == "off":
            self.override = "never"
        elif word == "auto":
            self.override = None
        else:
            return "Usage: /voice [on|off|auto]"
        return f"Voice replies: {self.describe_mode()}."

    def describe_mode(self):
        return {"always": "always spoken", "never": "off", "when_spoken": "spoken only when you talked to Jarvis"}.get(self.speak_mode(), self.speak_mode())

    def status_lines(self):
        lines = [f"Voice replies: {self.describe_mode()}  (change with /voice on, /voice off, /voice auto)"]
        missing = self.missing_packages()
        if missing:
            lines.append(f"Missing packages: {', '.join(missing)} (run: pip install -r requirements.txt)")
        inp = load_yaml("voice.yaml").get("input") or {}
        lines.append(f"Listening model: {inp.get('whisper_model', 'small.en')} ({'loaded' if self.listener._model else 'loads on first use'})")
        lines.append(f"Voice: {self.speaker.current_voice()} ({'loaded' if self.speaker._kokoro else 'loads on first use'})")
        lines.append("To talk: press Enter on an empty line, speak, then pause. Press Ctrl+C while Jarvis is talking to stop it.")
        return lines

    # ---------- doing things (each returns text for the user instead of raising) ----------

    def listen(self, console, on_status=None, on_level=None):
        """(text, message). On success message is ''. Never raises."""
        try:
            if self.listener._model is None:
                console.print("[dim]Loading speech recognition (the first time downloads the model, about 0.5 GB)...[/dim]")
            text, problem, info = self.listener.listen(console, on_status, on_level)
        except RuntimeError as e:
            return "", f"Voice input problem: {e}"
        except KeyboardInterrupt:
            return "", "Cancelled."
        if problem:
            return "", problem
        return text, "stopped at the time limit" if info.get("state") == "too_long" else ""

    def speak(self, text, console, on_audio=None):
        """Speak text. Returns a message for the user or ''. Never raises."""
        try:
            if self.speaker._kokoro is None:
                console.print("[dim]Loading the voice (the first time downloads about 350 MB)...[/dim]")
            result = self.speaker.speak(text, console, on_audio)
        except RuntimeError as e:
            return f"Voice output problem: {e}"
        return "Stopped." if result == "interrupted" else ""

    def stop_speaking(self):
        self.speaker.stop()

    def cancel_listening(self):
        self.listener.cancel()

    def mic_test(self):
        """Record one phrase without transcribing. Returns lines to show."""
        try:
            audio, info = self.listener.record()
        except RuntimeError as e:
            return [f"Microphone problem: {e}"]
        lines = [f"Room noise threshold: {info['threshold']:.4f}   Loudest moment: {info['peak']:.4f}"]
        if audio is None:
            lines.append("No speech was detected. Speak louder or closer, check the right microphone is selected (/devices), "
                         "or that Windows is not muting it (Settings > Privacy > Microphone).")
        else:
            lines.append(f"Speech detected: about {info['speech_seconds']:.1f} seconds. The microphone works.")
        return lines
