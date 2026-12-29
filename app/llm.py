"""Thin client for the local Ollama server."""
import httpx

from app import config


class ModelUnavailable(Exception):
    pass


class Ollama:
    def __init__(self, url: str = config.OLLAMA_URL, model: str = config.MODEL):
        self.model = model
        self.http = httpx.Client(base_url=url, timeout=httpx.Timeout(600, connect=5))

    def _post(self, messages: list[dict], tools: list[dict]) -> dict:
        try:
            response = self.http.post("/api/chat", json={
                "model": self.model, "messages": messages, "tools": tools,
                "stream": False, "think": False, "keep_alive": -1,
                "options": {"temperature": 0, "num_ctx": config.NUM_CTX,
                            "num_predict": config.NUM_PREDICT},
            })
        except httpx.HTTPError as error:
            raise ModelUnavailable(f"Cannot reach the model server: {error}")
        if response.status_code == 500 and "tool call" in response.text.lower():
            # Ollama could not parse what the model wrote. Let the agent loop correct it.
            return {"message": {"content": "<tool_call>unparseable</tool_call>"}}
        if response.is_error:
            raise ModelUnavailable(f"Model server error {response.status_code}: {response.text[:200]}")
        return response.json()

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        return self._post(messages, tools)["message"]

    def load(self) -> None:
        """An empty chat makes Ollama load the model into memory."""
        self._post([], [])

    def status(self) -> dict:
        def listed(path: str) -> bool:
            names = [m["name"] for m in self.http.get(path, timeout=5).json().get("models") or []]
            return self.model in names or f"{self.model}:latest" in names
        try:
            return {"server": True, "downloaded": listed("/api/tags"), "loaded": listed("/api/ps")}
        except (httpx.HTTPError, ValueError):
            return {"server": False, "downloaded": False, "loaded": False}
