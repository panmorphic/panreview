"""What the command line commands share: which model fills the seats, which there are, and how
a failure reads."""

from __future__ import annotations

import argparse
import sys

from panreview.core.errors import PanReviewError
from panreview.llm.access import ModelAccess
from panreview.store.paths import panreview_home
from panreview.store.preferences import PreferencesFile

__all__ = ["fail", "list_models", "model_arguments"]


def model_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--model", metavar="ROUTE",
        help="one model for every seat, such as claude/sonnet; `panreview models` lists them",
    )  # fmt: skip
    group.add_argument(
        "--lineup", metavar="NAME", help="a saved lineup (default: the one chosen in Settings)"
    )


def fail(command: str, exc: PanReviewError) -> int:
    """Print what went wrong, one line per problem, and return the exit code."""
    print(f"{command}: {exc.detail}", file=sys.stderr)
    for problem in getattr(exc, "errors", []):
        if problem not in exc.detail:
            print(f"  - {problem}", file=sys.stderr)
    return 1


async def list_models() -> int:
    """Print every model a seat can take, by where it comes from. Starts each installed agent
    to ask it; no model is called."""
    models = ModelAccess(PreferencesFile(panreview_home()).get())
    await models.check(agents=True)
    choices = models.choices()
    sources = [(s.id, s.name, s.error) for s in models.servers.values()] + [
        (a.agent.id, a.agent.name, a.state.detail) for a in models.agents.values()
    ]
    for id, name, trouble in sources:
        print(f"{name}: {trouble}" if trouble else name)
        for choice in choices:
            if choice.source == id:
                window = f"{choice.context_window:,} tokens" if choice.context_window else ""
                print(f"  {choice.route:<44} {choice.locality:<6} {window}".rstrip())
    if not choices:
        print("No model yet: add a model server in Settings, or sign in to a coding agent.")
    return 0 if choices else 1
