"""PanReview CLI entry point.

``panreview <command> ...`` runs a command registered under the ``panreview.cli``
entry-point group. An entry point is either an object with ``name``,
``add_arguments(parser)`` and ``run(args) -> int``, or a callable
``register(subparsers)`` that adds its own parser and sets ``run`` as the
parser default. The kernel discovers commands through package metadata only,
so it never imports an app by name.

``panreview serve`` (the local server), ``panreview models`` (what can fill a seat),
``panreview run`` (one spec, events printed),
``panreview openapi`` (the API document), ``panreview data``, ``panreview
cassette`` (LLM cassette export and import) and ``panreview ai-text`` (the AI-text
estimate of a file, a stored source or stdin) are kernel built-ins.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import EntryPoint, entry_points, version
from pathlib import Path
from typing import Any

COMMAND_GROUP = "panreview.cli"


def _command_entry(name: str) -> EntryPoint | None:
    return next((ep for ep in entry_points(group=COMMAND_GROUP) if ep.name == name), None)


def _load_env() -> None:
    """Read ``.env`` from the working directory upward. Set variables win."""
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True), override=False)


def run_command(argv: Sequence[str]) -> int | None:
    """Run the registered command named by ``argv[0]``, or return None if there is none."""
    if not argv or argv[0].startswith("-"):
        return None
    entry = _command_entry(argv[0])
    if entry is None:
        return None
    _load_env()
    command: Any = entry.load()
    parser = argparse.ArgumentParser(prog="panreview")
    subparsers = parser.add_subparsers(dest="command", required=True)
    if callable(getattr(command, "run", None)):
        sub = subparsers.add_parser(command.name, help=getattr(command, "help", None))
        command.add_arguments(sub)
        sub.set_defaults(run=command.run)
    else:
        command(subparsers)
    args = parser.parse_args(list(argv))
    from panreview.core.errors import PanReviewError
    from panreview.runtime.commands import fail

    try:
        return int(args.run(args))
    except PanReviewError as exc:
        return fail(argv[0], exc)


def serve_main(argv: Sequence[str]) -> int:
    """``panreview serve [--host] [--port] [--allow-remote] [--app ...] [--lineup]``."""
    _load_env()
    from panreview.api.serve import add_serve_arguments, serve

    parser = argparse.ArgumentParser(prog="panreview serve", description="Start the local server")
    add_serve_arguments(parser)
    return serve(parser.parse_args(list(argv)))


def run_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="panreview run", description="Ingest sources, run a spec and print its events"
    )
    parser.add_argument("spec", help="RunSpec YAML or JSON file")
    parser.add_argument(
        "--source", action="append", default=[], metavar="FILE",
        help="Source file to ingest (repeatable); replaces the spec's source_files",
    )  # fmt: skip
    parser.add_argument("--follow", action="store_true", help="Also stream model tokens")
    parser.add_argument("--lineup", default=None, help="Lineup name (default PANREVIEW_LINEUP)")
    parser.add_argument("--model", default=None, help="Route for every AI participant")
    parser.add_argument(
        "--replay", default=None, metavar="CASSETTE", type=Path,
        help="Import CASSETTE and run offline in replay_strict: a request it lacks fails",
    )  # fmt: skip
    return parser


def run_main(argv: Sequence[str]) -> int:
    """``panreview run <spec> [--source FILE ...] [--follow] [--lineup] [--model] [--replay]``."""
    _load_env()
    args = run_parser().parse_args(list(argv))
    if args.replay is not None and not args.replay.is_file():
        print(f"panreview run: no cassette at {args.replay}", file=sys.stderr)
        return 2
    import asyncio

    from panreview.api.v1.runner import run_spec

    try:
        return asyncio.run(run_spec(args))
    except KeyboardInterrupt:
        return 130


def models_main(argv: Sequence[str]) -> int:
    """``panreview models``: every model that can fill a seat, by where it comes from."""
    argparse.ArgumentParser(prog="panreview models", description=models_main.__doc__).parse_args(
        list(argv)
    )
    _load_env()
    import asyncio

    from panreview.core.errors import PanReviewError
    from panreview.runtime.commands import fail, list_models

    try:
        return asyncio.run(list_models())
    except PanReviewError as exc:
        return fail("models", exc)


def openapi_main(argv: Sequence[str]) -> int:
    """``panreview openapi``: print the server's OpenAPI document (no network, no token)."""
    argparse.ArgumentParser(prog="panreview openapi").parse_args(list(argv))
    import asyncio
    import json

    from panreview.api.v1.runner import openapi_document

    schema = asyncio.run(openapi_document())
    sys.stdout.write(json.dumps(schema, indent=2, sort_keys=True) + "\n")
    return 0


def data_main(argv: Sequence[str]) -> int:
    """Print the resolved state root and database location without creating them."""
    import json
    import os

    from panreview.api.settings import load_settings
    from panreview.store.paths import db_path

    parser = argparse.ArgumentParser(prog="panreview data")
    parser.add_argument("--config")
    parser.add_argument("--data-root")
    args = parser.parse_args(list(argv))
    try:
        settings = load_settings(vars(args))
    except (ValueError, OSError) as exc:
        print(f"panreview data: invalid configuration: {exc}", file=sys.stderr)
        return 2
    database = db_path({**os.environ, "PANREVIEW_HOME": str(settings.data_root)})
    print(json.dumps({"data_root": str(settings.data_root), "database": str(database)}, indent=2))
    return 0


def cassette_main(argv: Sequence[str]) -> int:
    """``panreview cassette export [RUN_ID] [--source SOURCE_ID] -o FILE`` or
    ``panreview cassette import FILE``.

    Export writes the LLM cache rows recorded by RUN_ID or tagged with
    SOURCE_ID, such as reader exchanges on that source (all rows without
    either), as JSONL, gzipped when FILE ends in ``.gz``. Import loads a cassette into
    the store's cache; keys already cached keep their response.
    """
    parser = argparse.ArgumentParser(prog="panreview cassette", description=cassette_main.__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    export = sub.add_parser("export", help="Write cached LLM responses as a cassette")
    export.add_argument("run_id", nargs="?", default=None, help="Rows this run recorded")
    export.add_argument(
        "--source", dest="source_id", default=None, metavar="SOURCE_ID",
        help="Rows tagged with this source, such as reader exchanges on it",
    )  # fmt: skip
    export.add_argument("-o", "--out", type=Path, required=True, metavar="FILE")
    load = sub.add_parser("import", help="Load a cassette into the LLM cache")
    load.add_argument("file", type=Path)
    args = parser.parse_args(list(argv))
    _load_env()
    import asyncio

    from panreview.core.errors import PanReviewError

    try:
        print(asyncio.run(_cassette(args)))
    except (PanReviewError, OSError, ValueError) as exc:
        print(f"panreview cassette: {exc}", file=sys.stderr)
        return 1
    return 0


async def _cassette(args: argparse.Namespace) -> str:
    from panreview.llm.cache import export_cassette, import_cassette
    from panreview.store import Store
    from panreview.store.paths import db_path

    store = await Store.open(db_path())
    try:
        if args.action == "export":
            count = await export_cassette(
                store, args.out, run_id=args.run_id, source_id=args.source_id
            )
            return f"exported {count} responses to {args.out}"
        count = await import_cassette(store, args.file)
        return f"imported {count} new responses from {args.file}"
    finally:
        await store.close()


def ai_text_main(argv: Sequence[str]) -> int:
    """``panreview ai-text TARGET [--json]``: model-typical style patterns and AI-use statements.

    TARGET is a file (PDF or any format PanReview parses; ``.txt`` and ``.md`` are read as
    text), a stored source id (``src_...``), or ``-`` for stdin. Nothing is stored. The
    signal is not a probability of AI authorship; it is a hint for a human reader, not
    evidence about the work.
    """
    parser = argparse.ArgumentParser(prog="panreview ai-text", description=ai_text_main.__doc__)
    parser.add_argument("target", help="A file, a source id, or - for stdin")
    parser.add_argument("--json", action="store_true", help="Print the full report as JSON")
    args = parser.parse_args(list(argv))
    _load_env()
    import asyncio

    from panreview.core.errors import PanReviewError

    try:
        report = asyncio.run(_ai_text(args.target))
    except (PanReviewError, OSError, ValueError) as exc:
        print(f"panreview ai-text: {exc}", file=sys.stderr)
        return 1
    print(report.model_dump_json(indent=2) if args.json else _ai_text_lines(report))
    return 0


async def _ai_text(target: str) -> Any:
    from panreview.sources.aitext import analyze, analyze_text

    if target == "-":
        return analyze_text(sys.stdin.read())
    if target.startswith("src_") and not Path(target).exists():
        from panreview.sources.aitext.service import AiTextService
        from panreview.store import Store
        from panreview.store.paths import db_path

        store = await Store.open(db_path())
        try:
            return await AiTextService(store).get(target)
        finally:
            await store.close()
    path = Path(target)
    if not path.is_file():
        raise ValueError(f"{target} is not a file or a source id")
    if path.suffix.lower() in (".txt", ".md", ".markdown"):
        return analyze_text(path.read_text(encoding="utf-8"))
    import asyncio

    from panreview.sources.parsers import IngestOptions, ParseRequest, detect_format, parse
    from panreview.sources.segment import assemble

    request = ParseRequest(
        fmt=detect_format(path.name, path=path), filename=path.name,
        options=IngestOptions(fast=True), path=str(path),
    )  # fmt: skip
    output = await asyncio.to_thread(parse, request)
    spans, _ = assemble("src_cli", output.segments)
    return analyze(spans)


def _ai_text_lines(report: Any) -> str:
    band = {
        "ai_stated": "AI assistance declared", "ai_typical": "strong style-pattern signal",
        "mixed": "mixed style patterns", "human_typical": "few style patterns",
    }[report.band]  # fmt: skip
    declared = report.disclosure
    lines = [
        f"Style-pattern signal {report.style_likelihood}/100 ({band}, "
        f"{report.confidence} signal confidence; not an authorship probability)",
        "Declared AI assistance: "
        + ((", ".join(declared.scopes) or "unspecified purpose") if declared.disclosed
           else "the writers state they did not use AI" if declared.denied
           else "no AI-use statement found"),
        report.summary,
    ]  # fmt: skip
    if declared.vendors:
        lines.append(f"Vendors the writers name: {', '.join(declared.vendors)}")
    lines.append("")
    for s in report.signals:
        bar = "#" * round(10 * s.strength)
        examples = f"  {' · '.join(s.examples)}" if s.examples else ""
        lines.append(f"  {s.label:<45} {bar:<10} {s.value}{examples}")
    measured = [s for s in report.sections if s.likelihood is not None]
    if measured:
        lines.append("")
        lines.append("Sections, strongest style-pattern signal first:")
        for s in sorted(measured, key=lambda s: -(s.likelihood or 0))[:6]:
            lines.append(f"  {s.likelihood:>3}  {s.title}")
    lines += ["", *(f"Note: {x}" for x in report.limits)]
    return "\n".join(lines)


_BUILTINS = {
    "serve": (serve_main, "start the local server and the web UI"),
    "models": (models_main, "list every model a seat can take"),
    "ai-text": (ai_text_main, "estimate how much of a text a model wrote"),
    "data": (data_main, "print where your work is kept"),
    "run": (run_main, "run a spec file and print its events"),
    "cassette": (cassette_main, "export or import recorded model answers"),
    "openapi": (openapi_main, "print the API document"),
}


def _usage() -> str:
    """Every command with what it does; an app's own help says what its command does."""
    apps = [(ep.name, ep.load()) for ep in entry_points(group=COMMAND_GROUP)]
    lines = [(name, getattr(command, "help", "")) for name, command in sorted(apps)]
    lines += [(name, text) for name, (_, text) in _BUILTINS.items()]
    listed = "\n".join(f"  {name:<10} {text}" for name, text in lines)
    return (
        "usage: panreview <command> [options]\n\n"
        f"{listed}\n\n`panreview <command> --help` lists a command's options."
    )


def main() -> None:
    argv = sys.argv[1:]
    if argv and argv[0] in _BUILTINS:
        sys.exit(_BUILTINS[argv[0]][0](argv[1:]))
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(_usage())
        sys.exit(0)
    if argv[0] == "--version":
        print(version("panreview"))
        sys.exit(0)
    code = run_command(argv)
    if code is None:
        print(f"panreview: no command {argv[0]!r}\n\n{_usage()}", file=sys.stderr)
        code = 2
    sys.exit(code)


if __name__ == "__main__":
    main()
