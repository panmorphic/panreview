"""Model discovery for ``LiteLLMGateway``.

A LiteLLM proxy reports each deployment at ``/v1/model/info`` with its
upstream ``api_base``, context window and capability flags. Other
OpenAI-compatible servers list names at ``/v1/models``, and most add a context
length and capabilities under a name of their own; LM Studio and Ollama keep
those at an endpoint of their own.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import httpx

from panreview.llm.model_identity import classify_locality, model_family
from panreview.llm.types import Locality, ModelCapability, ModelInfo, ModelTier

__all__ = ["fetch_model_info", "info_from_listing", "info_from_model_info", "overlay"]

logger = logging.getLogger("panreview.llm.gateway_discovery")

_FLAG_CAPABILITIES: dict[str, ModelCapability] = {
    "supports_function_calling": ModelCapability.FUNCTION_CALLING,
    "supports_response_schema": ModelCapability.STRUCTURED_OUTPUT,
    "supports_vision": ModelCapability.VISION,
    "supports_reasoning": ModelCapability.EXTENDED_THINKING,
}
_LOCALITY_RANK: dict[str, int] = {"local": 0, "lan": 1, "cloud": 2}


def _root(api_base: str) -> str:
    base = api_base.rstrip("/")
    return base[: -len("/v1")] if base.endswith("/v1") else base


def _info(
    model_id: str, locality: Locality, families: Mapping[str, str], **fields: Any
) -> ModelInfo:
    return ModelInfo(
        model_id=model_id,
        provider=model_id.split("/", 1)[0] if "/" in model_id else "gateway",
        family=model_family(model_id, families),
        locality=locality,
        tier=ModelTier.CLOUD_API if locality == "cloud" else ModelTier.LOCAL,
        **fields,
    )


def info_from_model_info(
    entry: Mapping[str, Any], families: Mapping[str, str] | None = None
) -> ModelInfo | None:
    """Build ``ModelInfo`` from one ``/v1/model/info`` deployment.

    A deployment without an ``api_base`` uses its provider's hosted endpoint,
    so it counts as ``cloud``.
    """
    name = entry.get("model_name")
    meta = entry.get("model_info") or {}
    if not isinstance(name, str) or not name or meta.get("mode") == "embedding":
        return None
    params = entry.get("litellm_params") or {}
    capabilities = {ModelCapability.STREAMING} | {
        cap for flag, cap in _FLAG_CAPABILITIES.items() if meta.get(flag)
    }
    context = meta.get("max_input_tokens") or meta.get("max_tokens") or 0
    return _info(
        name,
        classify_locality(params.get("api_base")),
        families or {},
        capabilities=capabilities,
        max_context=int(context) if isinstance(context, int) else 0,
        display_name=name,
    )


_CONTEXT_KEYS = (
    "loaded_context_length", "context_length", "max_model_len", "context_window",
    "max_context_length", "context", "n_ctx", "n_ctx_train",
)  # fmt: skip
_CAPABILITY_WORDS: dict[str, ModelCapability] = {
    "tools": ModelCapability.FUNCTION_CALLING, "tool_use": ModelCapability.FUNCTION_CALLING,
    "function_calling": ModelCapability.FUNCTION_CALLING,
    "structured_outputs": ModelCapability.STRUCTURED_OUTPUT,
    "vision": ModelCapability.VISION, "image": ModelCapability.VISION,
    "vlm": ModelCapability.VISION,
    "reasoning": ModelCapability.EXTENDED_THINKING, "thinking": ModelCapability.EXTENDED_THINKING,
}  # fmt: skip


def _facts(entry: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The entry and the objects servers nest facts in: ``meta`` and what is inside it,
    ``top_provider`` and ``architecture``."""
    out = [entry]
    for value in entry.values():
        if isinstance(value, dict):
            out += [value, *(v for v in value.values() if isinstance(v, dict))]
    return out


def _context(entry: Mapping[str, Any]) -> int:
    for facts in _facts(entry):
        for key in _CONTEXT_KEYS:
            value = facts.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                return value
    return 0


def _named_capabilities(entry: Mapping[str, Any]) -> set[ModelCapability]:
    words: set[str] = {str(entry.get("type"))}
    for facts in _facts(entry):
        for key in ("supported_parameters", "input_modalities", "capabilities"):
            value = facts.get(key)
            if isinstance(value, list):
                words |= {str(v) for v in value}
        words |= {word for word in _CAPABILITY_WORDS if facts.get(word) is True}
    return {_CAPABILITY_WORDS[word] for word in words if word in _CAPABILITY_WORDS}


def info_from_listing(
    entry: Mapping[str, Any], api_base: str, families: Mapping[str, str] | None = None
) -> ModelInfo | None:
    """Build ``ModelInfo`` from a ``/v1/models`` entry, located at the endpoint host."""
    name = entry.get("id")
    if not isinstance(name, str) or not name or "embed" in name.lower():
        return None
    return _info(
        name,
        classify_locality(api_base),
        families or {},
        capabilities={ModelCapability.STREAMING} | _named_capabilities(entry),
        max_context=_context(entry),
        display_name=name,
    )


async def _native_facts(
    client: httpx.AsyncClient, root: str, names: list[str]
) -> dict[str, dict[str, Any]]:
    """What LM Studio (``/api/v0/models``) or Ollama (``/api/show``) adds about its models."""
    try:
        response = await client.get(f"{root}/api/v0/models")
        if response.status_code == 200:
            rows = response.json().get("data") or []
            return {str(row.get("id")): row for row in rows if isinstance(row, dict)}
        if (await client.get(f"{root}/api/version")).status_code != 200:
            return {}
        found: dict[str, dict[str, Any]] = {}
        for name in names[:64]:
            shown = (await client.post(f"{root}/api/show", json={"model": name})).json()
            lengths = [
                v
                for k, v in (shown.get("model_info") or {}).items()
                if k.endswith(".context_length")
            ]
            found[name] = {
                "capabilities": shown.get("capabilities") or [],
                **({"context_length": lengths[0]} if lengths else {}),
            }  # fmt: skip
        return found
    except (httpx.HTTPError, ValueError, AttributeError):
        return {}


def _merge(found: dict[str, ModelInfo], info: ModelInfo) -> None:
    """Keep the first deployment of a name but the least private locality of all."""
    first = found.get(info.model_id)
    if first is None:
        found[info.model_id] = info
    elif _LOCALITY_RANK[info.locality] > _LOCALITY_RANK[first.locality]:
        found[info.model_id] = first.model_copy(
            update={"locality": info.locality, "tier": info.tier}
        )


async def fetch_model_info(
    api_base: str, api_key: str, *, family_overrides: Mapping[str, str] | None = None
) -> dict[str, ModelInfo]:
    """Read ``/v1/model/info``, falling back to ``/v1/models``."""
    headers = {"Authorization": f"Bearer {api_key}"}
    found: dict[str, ModelInfo] = {}
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        response = await client.get(f"{_root(api_base)}/v1/model/info")
        if response.status_code == 200 and isinstance(response.json().get("data"), list):
            for entry in response.json()["data"]:
                info = info_from_model_info(entry, family_overrides)
                if info is not None:
                    _merge(found, info)
            return found
        logger.info("%s has no /v1/model/info (%d)", api_base, response.status_code)
        base = api_base.rstrip("/")
        response = await client.get(f"{base}/models")
        if response.status_code == 404 and not base.endswith("/v1"):
            response = await client.get(f"{base}/v1/models")
        response.raise_for_status()
        entries = [e for e in response.json().get("data") or [] if isinstance(e, dict)]
        native: dict[str, dict[str, Any]] = {}
        if entries and not any(_context(e) for e in entries):
            names = [str(e.get("id")) for e in entries]
            native = await _native_facts(client, _root(api_base), names)
        for entry in entries:
            merged = {**entry, **native.get(str(entry.get("id")), {}), "id": entry.get("id")}
            info = info_from_listing(merged, api_base, family_overrides)
            if info is not None:
                _merge(found, info)
    return found


def overlay(discovered: ModelInfo, explicit: ModelInfo) -> ModelInfo:
    """Apply the fields a caller set explicitly, for example from a lineup."""
    update = {
        field: getattr(explicit, field)
        for field in explicit.model_fields_set
        if field != "model_id"
    }
    return discovered.model_copy(update=update)
