"""Related work: nothing leaves without consent, and what comes back is citable evidence."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from panreview.apps.review.jobs import LaunchRequest, launch
from panreview.apps.review.literature import suggest
from panreview.apps.review.manifest import ReviewApp
from panreview.core.errors import Conflict, GatewayUnavailable
from panreview.llm.testing import ScriptedLLM
from panreview.llm.types import LLMRequest
from panreview.runtime.context import KernelContext, build_context
from panreview.sources.parsers import parse

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sources" / "synthetic_systems_paper.md"


def _record(title: str, abstract: str = "It places data near each writer.") -> dict[str, Any]:
    index: dict[str, list[int]] = {}
    for at, word in enumerate(abstract.split()):
        index.setdefault(word, []).append(at)
    return {
        "title": title, "publication_year": 2019, "doi": "https://doi.org/10.1/x",
        "authorships": [{"author": {"display_name": "A. Writer"}}],
        "primary_location": {"source": {"display_name": "Some Venue"}},
        "abstract_inverted_index": index,
    }  # fmt: skip


async def _open(
    home: Path, respond: Callable[[LLMRequest], Any], answer: Callable[[httpx.Request], Any]
) -> KernelContext:
    return await build_context(
        home, ScriptedLLM(default=respond), manifests=[ReviewApp().manifest()],
        lineup="synthetic", parse_fn=parse, http_transport=httpx.MockTransport(answer),
    )  # fmt: skip


async def test_records_become_a_source_the_panel_can_cite(
    lineup_home: Path,
    monkeypatch: pytest.MonkeyPatch,
    review_responder: Callable[[LLMRequest], dict[str, Any]],
) -> None:
    for name in ("SEMANTIC_SCHOLAR_API_KEY", "BRAVE_API_KEY", "PANREVIEW_DUCKDUCKGO"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SEARXNG_URL", "http://search.test")
    sent: list[str] = []
    own: list[str] = []

    def index(request: httpx.Request) -> httpx.Response:
        if request.url.host == "search.test":
            pages = [
                {"title": f"{own[0]} | Some Archive", "url": "https://a.test", "content": "Leak."},
                {"title": "A <b>Placement</b> Tool", "url": "https://b.test",
                 "content": "It ships with a scheduler &amp; a cache."},
            ]  # fmt: skip
            return httpx.Response(200, json={"results": pages})
        sent.append(request.url.params["search"])
        found = [_record(own[0]), _record("# Near Placement"), _record("No Abstract", "")]
        return httpx.Response(200, json={"results": found})

    ctx = await _open(lineup_home, review_responder, index)
    try:
        source = await ctx.sources.ingest_file(FIXTURE)
        own.append(source.title)
        ask = LaunchRequest(
            source_ids=[source.source_id],
            program_id="adaptive_venue",
            search_terms=["data placement", "burst storage"],
        )
        with pytest.raises(Conflict, match="turn it on in Settings"):
            await launch(ctx, ask, start=False)
        assert sent == []
        on = {"literature": {"enabled": True}}
        ctx.preferences.change(lambda p: p.model_validate(p.model_dump() | on))
        job = await launch(ctx, ask, start=False)
        record = await ctx.runs.record(job.run_id)
        [_, found] = record.spec.sources
        text = "\n".join(s.text for s in await ctx.sources.spans(found))
        policy = ctx.policies["review"]
        rules = policy.system_rules(record.spec.participants[0], record.spec)
    finally:
        await ctx.close()
    assert sent == ["data placement", "burst storage"]
    assert "Near Placement" in text and "It places data near each writer." in text
    assert "A Placement Tool" in text and "It ships with a scheduler & a cache." in text
    assert own[0] not in text and "No Abstract" not in text
    assert "does not list this work" in text
    assert found in rules and "is not part of the submission" in rules
    notes = record.spec.meta["provenance_notes"]
    assert any(
        "2 records from OpenAlex and SearXNG for data placement; burst storage" in n for n in notes
    )


async def test_suggested_terms_never_name_the_document(lineup_home: Path) -> None:
    def respond(_: LLMRequest) -> dict[str, Any]:
        return {"queries": ["StripeCast stripe placement", '"write aggregation" for storage',
                            "write aggregation for storage", "storage bursts " * 9]}  # fmt: skip

    ctx = await _open(lineup_home, respond, lambda _: httpx.Response(500))
    try:
        text = "# StripeCast: Placing Stripes\n\n## Abstract\n\nWe place stripes near writers."
        source = await ctx.sources.ingest_text(text, title="x")
        terms = await suggest(ctx, [source.source_id])
        on = {"literature": {"enabled": True}}
        ctx.preferences.change(lambda p: p.model_validate(p.model_dump() | on))
        ask = LaunchRequest(
            source_ids=[source.source_id], program_id="adaptive_venue", search_terms=terms
        )
        with pytest.raises(GatewayUnavailable, match="it answered 500"):
            await launch(ctx, ask)
    finally:
        await ctx.close()
    assert terms[0] == "write aggregation for storage" and len(terms) == 2
    assert len(terms[1].split()) == 12
