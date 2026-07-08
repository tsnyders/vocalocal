"""Speech-to-text via faster-whisper (CTranslate2)."""
import numpy as np
from faster_whisper import WhisperModel


class Transcriber:
    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str | None = None,
    ):
        # Loaded once and kept warm; cold-loading per dictation is the latency killer.
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)
        self.language = language

    def transcribe(self, audio: np.ndarray) -> str:
        segments, _info = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=1,  # greedy: fastest on CPU, fine for dictation
            vad_filter=True,  # trim leading/trailing silence
            condition_on_previous_text=False,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()
