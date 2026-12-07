from __future__ import annotations

import httpx


class OllamaChatClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: float,
        keep_alive: str,
        num_ctx: int,
        num_predict: int,
    ):
        self.base_url = base_url
        self.model = model
        self.keep_alive = keep_alive
        self.options = {
            "temperature": 0.0,
            "num_ctx": num_ctx,
            "num_predict": num_predict,
        }
        timeout = httpx.Timeout(timeout_seconds, connect=min(3.0, timeout_seconds))
        self.client = httpx.AsyncClient(timeout=timeout)

    def _payload(self, system_prompt: str, user_prompt: str) -> dict[str, object]:
        return {
            "model": self.model,
            "stream": False,
            "think": False,
            "format": {
                "type": "object",
                "properties": {
                    "sentences": {"type": "array", "items": {"type": "integer"}, "maxItems": 3},
                },
                "required": ["sentences"],
                "additionalProperties": False,
            },
            "keep_alive": self.keep_alive,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": self.options,
        }

    async def answer(self, system_prompt: str, user_prompt: str) -> str:
        response = await self.client.post(
            f"{self.base_url}/api/chat",
            json=self._payload(system_prompt, user_prompt),
        )
        response.raise_for_status()
        content = response.json().get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Ollama không trả về nội dung hợp lệ.")
        return content.strip()

    async def available_models(self) -> set[str]:
        response = await self.client.get(f"{self.base_url}/api/tags", timeout=3)
        response.raise_for_status()
        return {model["name"] for model in response.json()["models"]}

    async def close(self) -> None:
        await self.client.aclose()
