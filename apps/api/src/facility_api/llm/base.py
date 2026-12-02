from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)
ModelTier = Literal["chat", "grader"]


class LLM(Protocol):
    async def structured(self, *, system: str, user: str, schema: type[M], tier: ModelTier = "chat") -> M:
        """Returns an instance of `schema` produced by the model (JSON schema-constrained output)."""
        ...


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
