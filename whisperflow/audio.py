"""Microphone capture: records 16 kHz mono float32 while active."""
import threading

import numpy as np
import sounddevice as sd


class Recorder:
    def __init__(self, samplerate: int = 16000):
        self.samplerate = samplerate
        self.level = 0.0  # RMS of the most recent block (read by the overlay)
        self._frames: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._stream is not None:
                return
            self._frames = []
            self.level = 0.0
            self._stream = sd.InputStream(
                samplerate=self.samplerate,
                channels=1,
                dtype="float32",
                callback=self._callback,
            )
            self._stream.start()

    def _callback(self, indata, frames, time_info, status) -> None:
        self._frames.append(indata.copy())
        self.level = float(np.sqrt(np.mean(indata ** 2)))

    def stop(self) -> np.ndarray:
        """Stop recording and return the captured audio as a 1-D float32 array."""
        with self._lock:
            if self._stream is None:
                return np.zeros(0, dtype=np.float32)
            self._stream.stop()
            self._stream.close()
            self._stream = None
            self.level = 0.0
            if not self._frames:
                return np.zeros(0, dtype=np.float32)
            audio = np.concatenate(self._frames).flatten()
            self._frames = []
            return audio

    def duration_of(self, audio: np.ndarray) -> float:
        return len(audio) / float(self.samplerate)
