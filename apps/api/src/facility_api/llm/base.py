import base64
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)
ModelTier = Literal["chat", "grader"]


@dataclass(frozen=True, slots=True)
class ImageInput:
    """An image passed to a vision-capable model. Bytes are already validated and moderated."""

    data: bytes
    media_type: str

    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{base64.b64encode(self.data).decode()}"


class LLM(Protocol):
    async def structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[M],
        tier: ModelTier = "chat",
        images: Sequence[ImageInput] = (),
    ) -> M:
        """Returns an instance of `schema` produced by the model (JSON schema-constrained output).
        `images` are sent alongside the user message to a vision-capable deployment."""
        ...


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class ImageGenerator(Protocol):
    async def generate(self, prompt: str) -> bytes:
        """Returns a PNG."""
        ...
