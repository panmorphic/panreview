"""The decision app manifest, registered under the ``panreview.apps`` entry points."""

from __future__ import annotations

from pathlib import Path

from panreview.apps.decision.api import decision_router
from panreview.apps.decision.orchestrate import program_for_spec
from panreview.apps.decision.policy import DecisionPolicy
from panreview.apps.decision.report import adr_template
from panreview.sdk import AppManifest, KernelContext, ReportTemplate, RunSpec, UIPlugin

__all__ = ["manifest"]


def report_templates(ctx: KernelContext, spec: RunSpec) -> list[ReportTemplate]:
    if ctx.lineup is None:
        return []
    return [adr_template(program_for_spec(spec), ctx.lineup)]


manifest = AppManifest(
    name="decision", display_name="Decision", version="0.1.0",
    description="Weigh a decision record: assessors, one advocate per option and a judge "
    "decide which option the evidence favors and whether the record supports its choice.",
    policies={"decision": lambda ctx: DecisionPolicy()},
    migrations_dir=Path(__file__).resolve().parent / "migrations",
    router=decision_router,
    ui=UIPlugin(route_prefix="/decision", nav_label="Decide", icon="scale"),
    report_templates=report_templates,
)  # fmt: skip
