"""``panreview review compliance``: run a program's intake checks over documents.

    panreview review compliance <files-or-packets...> --program adaptive_venue [--json]

Ingests each input (reusing sources already parsed) and prints every check with the
spans that decided it. Nothing is stored and no panel runs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from panreview.apps.review.batch import discover_inputs
from panreview.apps.review.intake.compliance import ComplianceResult
from panreview.apps.review.intake.submissions import compute_compliance
from panreview.apps.review.manifest import manifest
from panreview.apps.review.programs.store import ProgramStore
from panreview.sdk import (
    IngestOptions,
    ValidationFailed,
    open_kernel,
    vision_options,
)

__all__ = ["compliance_command", "render_compliance"]


class ComplianceCommand:
    name = "compliance"
    help = "Run a program's intake compliance checks over documents"

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("inputs", nargs="+", type=Path, help="files, folders or packets")
        parser.add_argument("--program", required=True, help="program id")
        parser.add_argument("--json", action="store_true", help="print results as JSON lines")
        parser.add_argument("--findings", type=int, default=5, help="findings shown per check")

    def run(self, args: argparse.Namespace) -> int:
        return asyncio.run(_main(args))


compliance_command = ComplianceCommand()


async def _main(args: argparse.Namespace) -> int:
    ctx = await open_kernel(policies={}, manifests=[manifest])
    try:
        program = await ProgramStore(ctx).get(args.program)
        for key, path in discover_inputs(args.inputs):
            options = IngestOptions(vlm=vision_options(ctx.lineup, ctx.llm))
            source = await ctx.sources.ingest_file(path, options)
            if source.status != "ready":
                raise ValidationFailed(f"ingest of {path.name} failed: {source.error}")
            result = await compute_compliance(ctx, program, [source.source_id])
            if args.json:
                print(json.dumps({"submission": key, **result.model_dump(mode="json")}))
            else:
                print(render_compliance(key, result, args.findings))
    finally:
        await ctx.close()
    return 0


def render_compliance(key: str, result: ComplianceResult, shown: int = 5) -> str:
    pages = f"{result.pages} pages" if result.pages is not None else "no page locators"
    flags = " ".join(result.flags) or "ok"
    lines = [f"{key}: {flags} ({pages}, {result.words} words)"]
    for c in result.checks:
        lines.append(f"  {c.check}: {c.status}. {c.detail}")
        if c.status != "fail":
            continue
        for f in c.findings[:shown]:
            where = f" [{f.span_id}, p{f.page}]" if f.span_id else ""
            lines.append(f"    - {f.note}{where}: {f.quote[:100]!r}" if f.quote else
                         f"    - {f.note}")  # fmt: skip
        more = len(c.findings) - shown + c.omitted
        if more > 0:
            lines.append(f"    - and {more} more")
    return "\n".join(lines)
