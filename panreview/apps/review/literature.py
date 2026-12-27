"""Related work from public indexes and the web: the search terms, the search, and its record for the panel.

A search tells an outside service what an unpublished document is about, so it is off until
the user turns it on in Settings, and only terms the user saw are sent. ``suggest`` asks the
lineup's own model for them. What comes back is stored as a source of its own, so a finding
about prior work cites the record it rests on and is checked like any other quote.

OpenAlex answers without a key (``OPENALEX_API_KEY`` raises its limit). With
``SEMANTIC_SCHOLAR_API_KEY`` set, Semantic Scholar is asked instead. A web search joins it
when one is set up: Brave (``BRAVE_API_KEY``), else a SearXNG server (``SEARXNG_URL``), else
DuckDuckGo (``PANREVIEW_DUCKDUCKGO=1``).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Awaitable, Callable
from html import unescape
from itertools import zip_longest
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from pydantic import BaseModel

from panreview.apps.review.policy.policy import load_prompt
from panreview.sdk import (
    ChatMessage,
    Conflict,
    GatewayUnavailable,
    JsonSchemaFormat,
    KernelContext,
    LLMRequest,
    ValidationFailed,
    extract_metadata,
    now_iso,
)

__all__ = ["MAX_TERMS", "RelatedWork", "Work", "look_up", "service_name", "suggest"]

MAX_TERMS = 5
MAX_WORDS = 12
MAX_WORKS = 10
_PER_TERM = 8
_ABSTRACT = 1800
_OPENALEX = "https://api.openalex.org/works"
_SCHOLAR = "https://api.semanticscholar.org/graph/v1/paper/search"
_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["queries"],
    "properties": {"queries": {
        "type": "array", "minItems": 2, "maxItems": MAX_TERMS, "items": {"type": "string"},
    }},
}  # fmt: skip


class Work(BaseModel):
    title: str
    year: int | None = None
    authors: list[str] = []
    venue: str = ""
    url: str = ""
    abstract: str = ""


class RelatedWork(BaseModel):
    """What one search returned, stored as the source ``source_id``."""

    source_id: str
    service: str
    terms: list[str]
    count: int


Search = Callable[[httpx.AsyncClient, str], Awaitable[list[Work]]]


def _services() -> dict[str, Search]:
    """The services a search asks now, by name."""
    scholar = bool(os.environ.get("SEMANTIC_SCHOLAR_API_KEY"))
    found: dict[str, Search] = (
        {"Semantic Scholar": _scholar} if scholar else {"OpenAlex": _openalex}
    )
    if os.environ.get("BRAVE_API_KEY"):
        found["Brave"] = _brave
    elif os.environ.get("SEARXNG_URL"):
        found["SearXNG"] = _searxng
    elif os.environ.get("PANREVIEW_DUCKDUCKGO") == "1":
        found["DuckDuckGo"] = _duckduckgo
    return found


def service_name() -> str:
    return " and ".join(_services())


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _clean(terms: list[str], title: str) -> list[str]:
    """The usable terms: short, distinct, and naming neither the document nor its system."""
    system = _plain(title.partition(":")[0]) if ":" in title else ""
    secret = {s for s in (_plain(title), system) if s}
    out: dict[str, str] = {}
    for term in terms:
        words = " ".join(term.replace('"', " ").split()[:MAX_WORDS])
        key = _plain(words)
        if key and not any(f" {s} " in f" {key} " for s in secret):
            out.setdefault(key, words)
    return list(out.values())[:MAX_TERMS]


async def suggest(ctx: KernelContext, source_ids: list[str]) -> list[str]:
    """Terms that describe the topic of ``source_ids[0]`` without its title or system name."""
    binding = ctx.seats.resolve("fast_structured")
    spans = await ctx.sources.spans(source_ids[0])
    title = (await ctx.sources.summary(source_ids[0])).title
    text = "\n".join(s.text for s in spans)[:8000]
    can = ctx.llm.capabilities(binding.route).json_schema
    result = await ctx.llm.generate(LLMRequest(
        model=binding.route, inference=binding.inference,
        messages=[ChatMessage(role="system", content=load_prompt("search_terms.md")),
                  ChatMessage(role="user", content=f"<document>\n{text}\n</document>")],
        response_format=JsonSchemaFormat(name="search_terms", json_schema=_SCHEMA) if can else None,
        tags={"app": "review", "kind": "search_terms"},
    ))  # fmt: skip
    found = re.search(r"\{.*\}", result.content, re.DOTALL)
    try:
        queries = json.loads(found.group())["queries"] if found else []
    except (ValueError, KeyError, TypeError):
        queries = []
    terms = _clean([q for q in queries if isinstance(q, str)], title)
    if not terms:
        raise ValidationFailed("the model suggested no usable search terms; write your own")
    return terms


async def look_up(ctx: KernelContext, terms: list[str], source_ids: list[str]) -> RelatedWork:
    """Search for ``terms`` and store what came back. The document itself is left out: a
    preprint of it would name the authors to a blind reviewer."""
    asked = [t.strip() for t in terms if t.strip()][:MAX_TERMS]
    if not asked:
        raise ValidationFailed("a search needs at least one term")
    own = _plain((await ctx.sources.summary(source_ids[0])).title)
    kept: list[Work] = []
    async with httpx.AsyncClient(
        transport=ctx.http_transport, timeout=20, headers={"User-Agent": "literature-lookup"}
    ) as client:
        for name, search in _services().items():
            answers = await _ask(client, name, search, asked)
            works: dict[str, Work] = {}
            # The best match of every term first, then the second of each.
            for work in (w for row in zip_longest(*answers) for w in row if w is not None):
                key = _plain(work.title)
                if work.abstract and not (own and f" {own} " in f" {key} "):
                    works.setdefault(key, work)
            kept += list(works.values())[:MAX_WORKS]
    service = service_name()
    if not kept:
        raise Conflict(
            f"{service} found nothing with a summary for these terms. Use broader terms, or "
            "start the review without the search."
        )
    cited = _plain(" ".join(
        r.text for r in extract_metadata(await ctx.sources.spans(source_ids[0])).references
    ))  # fmt: skip
    text = _record(kept, asked, service, cited)
    source = await ctx.sources.ingest_text(text, title=f"Related work found in {service}")
    return RelatedWork(source_id=source.source_id, service=service, terms=asked, count=len(kept))


async def _ask(
    client: httpx.AsyncClient, name: str, search: Search, terms: list[str]
) -> list[list[Work]]:
    try:
        return await asyncio.gather(*(search(client, term) for term in terms))
    except (httpx.HTTPError, ValueError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        why = f"it answered {status}" if status else type(exc).__name__
        raise GatewayUnavailable(
            f"the search for related work failed: {name} could not be used ({why}). "
            "Try again later, or start the review without it."
        ) from exc


def _record(works: list[Work], terms: list[str], service: str, cited: str) -> str:
    parts = [
        f"# Related work found in {service}",
        f"A search of {service} on {now_iso()[:10]} for {'; '.join(terms)} returned these "
        "records. They are not part of the submission. Each holds a title and an abstract, "
        "or a web page's summary, not the full text.",
    ]
    for work in works:
        names = ", ".join(work.authors[:4]) + (" and others" if len(work.authors) > 4 else "")
        facts = [f for f in (names, work.venue, str(work.year or ""), work.url) if f]
        listed = "lists" if _plain(work.title) in cited else "does not list"
        parts += [
            f"## {work.title}", ". ".join(facts) + ".",
            f"The submission's references: {listed} this work.", work.abstract[:_ABSTRACT],
        ]  # fmt: skip
    return "\n\n".join(parts) + "\n"


async def _openalex(client: httpx.AsyncClient, term: str) -> list[Work]:
    params = {
        "search": term, "per-page": str(_PER_TERM),
        "select": "title,publication_year,authorships,primary_location,doi,id,"
                  "abstract_inverted_index",
    }  # fmt: skip
    if key := os.environ.get("OPENALEX_API_KEY"):
        params["api_key"] = key
    response = await client.get(_OPENALEX, params=params)
    response.raise_for_status()
    out = []
    for item in response.json().get("results") or []:
        place = (item.get("primary_location") or {}).get("source") or {}
        out.append(Work(
            title=_text(item.get("title")), year=item.get("publication_year"),
            authors=[_text((a.get("author") or {}).get("display_name"))
                     for a in item.get("authorships") or []],
            venue=_text(place.get("display_name")), url=item.get("doi") or item.get("id") or "",
            abstract=_unindex(item.get("abstract_inverted_index") or {}),
        ))  # fmt: skip
    return [w for w in out if w.title]


def _unindex(index: dict[str, list[int]]) -> str:
    """OpenAlex gives an abstract as each word with its positions."""
    placed = sorted((at, word) for word, positions in index.items() for at in positions)
    return _text(" ".join(word for _, word in placed))


async def _scholar(client: httpx.AsyncClient, term: str) -> list[Work]:
    response = await client.get(
        _SCHOLAR,
        params={"query": term, "limit": str(_PER_TERM),
                "fields": "title,year,authors,venue,url,abstract"},
        headers={"x-api-key": os.environ["SEMANTIC_SCHOLAR_API_KEY"]},
    )  # fmt: skip
    response.raise_for_status()
    return [
        Work(
            title=_text(item.get("title")), year=item.get("year"), venue=_text(item.get("venue")),
            authors=[_text(a.get("name")) for a in item.get("authors") or []],
            url=item.get("url") or "", abstract=_text(item.get("abstract")),
        )
        for item in response.json().get("data") or [] if item.get("title")
    ]  # fmt: skip


async def _brave(client: httpx.AsyncClient, term: str) -> list[Work]:
    response = await client.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": term, "count": str(_PER_TERM)},
        headers={"X-Subscription-Token": os.environ["BRAVE_API_KEY"]},
    )
    response.raise_for_status()
    return _pages((response.json().get("web") or {}).get("results"), "description")


async def _searxng(client: httpx.AsyncClient, term: str) -> list[Work]:
    response = await client.get(
        f"{os.environ['SEARXNG_URL'].rstrip('/')}/search",
        params={"q": term, "format": "json", "categories": "general,science"},
    )
    response.raise_for_status()
    return _pages(response.json().get("results"), "content")


_HIT = re.compile(
    r'class="result__a"[^>]*href="(?P<url>[^"]*)"[^>]*>(?P<title>.*?)</a>.*?'
    r'class="result__snippet"[^>]*>(?P<text>.*?)</(?:a|span|div)>',
    re.DOTALL,
)


async def _duckduckgo(client: httpx.AsyncClient, term: str) -> list[Work]:
    response = await client.get("https://html.duckduckgo.com/html/", params={"q": term})
    response.raise_for_status()
    if response.status_code != 200:  # 202 is its page for a client it takes for a robot
        raise ValueError("DuckDuckGo refused the search")
    hits = [m.groupdict() for m in _HIT.finditer(response.text)]
    for hit in hits:
        link = unescape(hit["url"])  # a redirect that carries the page's address
        hit["url"] = parse_qs(urlsplit(link).query).get("uddg", [link])[0]
    return _pages(hits, "text")


def _pages(items: Any, summary: str) -> list[Work]:
    return [
        Work(title=_text(i.get("title")), url=i.get("url") or "", abstract=_text(i.get(summary)))
        for i in (items or [])[:_PER_TERM] if i.get("title")
    ]  # fmt: skip


def _text(value: Any) -> str:
    """One line of plain text: markup out, and no line that could open a heading."""
    bare = re.sub(r"</?(?:b|strong|em|mark)>", "", str(value or ""))
    return " ".join(unescape(re.sub(r"<[^>]{1,80}>", " ", bare)).split()).lstrip("# ")
