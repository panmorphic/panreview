"""One image description through the gateway, for ``panreview.sources.vision``.

The sources layer may not import the llm layer, so the runtime wires this describer
into ``SourceService`` as a plain callable. Going through ``LLMGateway.generate``
gives each crop the served-model check, the cache and usage counts.
"""

from __future__ import annotations

import base64
from collections.abc import Awaitable, Callable

from panreview.core.spec import InferenceParams
from panreview.llm.errors import sanitize_error_message
from panreview.llm.gateway import LLMGateway
from panreview.llm.types import ChatMessage, LLMRequest

__all__ = ["ImageNotDescribed", "image_describer"]

_SEED = 0


class ImageNotDescribed(RuntimeError):
    """The model call failed, or its answer was empty or cut off."""


def image_describer(
    llm: LLMGateway,
) -> Callable[[str, InferenceParams, str, bytes, str], Awaitable[tuple[str, dict[str, int]]]]:
    """A describer over ``llm``: route, inference, prompt, PNG and tag kind to text and usage."""

    async def describe(
        route: str, inference: InferenceParams, prompt: str, png: bytes, kind: str
    ) -> tuple[str, dict[str, int]]:
        url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        request = LLMRequest(
            model=route,
            messages=[ChatMessage(role="user", content=prompt, images=[url])],
            inference=inference,
            seed=_SEED,
            tags={"kind": kind},
        )
        try:
            result = await llm.generate(request)
        except Exception as exc:
            detail = sanitize_error_message(exc)
            raise ImageNotDescribed(f"{type(exc).__name__}: {detail}") from exc
        if result.finish_reason == "length":
            raise ImageNotDescribed(f"{route} ran out of tokens describing the image")
        if not result.content.strip():
            raise ImageNotDescribed(f"{route} returned no text for the image")
        usage = result.usage.model_dump(exclude={"cost"})
        return result.content.strip(), usage

    return describe
