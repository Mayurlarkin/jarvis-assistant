"""Turns text into numbers (vectors) so memories can be found by meaning, not just keywords.
Uses fastembed: a small model that runs on the CPU. The first run downloads the model
(about 90 MB) into data/models/. After that it works offline.

If the model can't be loaded (e.g. no internet on the very first run) we remember the error
and memory falls back to plain keyword search, so Jarvis never crashes because of it."""
import numpy as np


class Embedder:
    def __init__(self, model_name, cache_dir):
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._model = None
        self.error = None

    def load(self):
        """Load (and on first run, download) the model. Safe to call many times."""
        if self._model is not None or self.error:
            return
        try:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self.model_name, cache_dir=str(self.cache_dir))
        except Exception as e:  # noqa: BLE001 - any failure just means "use keyword search"
            self.error = str(e)

    @property
    def ready(self):
        self.load()
        return self._model is not None

    def embed(self, texts):
        """Returns an array with one normalised vector per text, or None if unavailable."""
        if not self.ready:
            return None
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1
        return vectors / norms
