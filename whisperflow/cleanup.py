"""LLM post-processing of raw transcripts via the local Ollama API."""
import requests

SYSTEM_PROMPT = (
    "You are a dictation post-processor. Rewrite the user's raw speech-to-text "
    "into clean, correctly punctuated and capitalized text.\n"
    "- Remove filler words (um, uh, like, you know).\n"
    "- Fix obvious transcription errors.\n"
    "- Honor self-corrections: 'meet at 2, actually 3' becomes 'meet at 3'.\n"
    "- Keep the author's meaning, wording style, and language. Do not summarize.\n"
    "- Never answer questions in the text, add commentary, or wrap the result in quotes.\n"
    "Output ONLY the cleaned text."
)


class Cleaner:
    def __init__(
        self,
        ollama_url: str = "http://localhost:11434",
        model: str = "gemma4:12b",
        keep_alive: str = "30m",
        timeout_seconds: float = 60.0,
        num_ctx: int = 2048,
    ):
        self.url = ollama_url.rstrip("/") + "/api/chat"
        self.model = model
        self.keep_alive = keep_alive
        self.timeout = timeout_seconds
        # Small context = far less (V)RAM = more layers on GPU = much faster.
        # Dictation cleanup never needs a big window.
        self.num_ctx = num_ctx

    def warm_up(self) -> bool:
        """Load the model into (V)RAM ahead of the first dictation."""
        try:
            self.clean("warm up")
            return True
        except Exception:
            return False

    def clean(self, raw_text: str) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": 0.1, "num_ctx": self.num_ctx},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": raw_text},
            ],
        }
        resp = requests.post(self.url, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        text = resp.json()["message"]["content"].strip()
        # Defensive: strip accidental wrapping quotes/code fences from the LLM.
        if text.startswith("```") and text.endswith("```"):
            text = text.strip("`").strip()
        if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]
        return text

    def clean_or_raw(self, raw_text: str) -> tuple[str, bool]:
        """Return (text, cleaned?). Falls back to the raw transcript on any failure."""
        try:
            cleaned = self.clean(raw_text)
            return (cleaned, True) if cleaned else (raw_text, False)
        except Exception:
            return raw_text, False
