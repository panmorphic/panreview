"""Real source-pinned reader evaluation. No run recovery or deliberation is started."""

import os
from pathlib import Path

import pytest

from panreview.eval.reading import ReadingDataset
from panreview.store.paths import panreview_home
from scripts.reading_eval import _save, evaluate_dataset, evaluation_client


async def test_reader_live(tmp_path: Path) -> None:
    cases = os.environ.get("PANREVIEW_READING_CASES")
    if not cases:
        pytest.skip("set PANREVIEW_READING_CASES to a private source-pinned question set")
    dataset = ReadingDataset.model_validate_json(Path(cases).read_text())
    repeats = int(os.environ.get("PANREVIEW_READING_REPEATS", "1"))
    home = panreview_home()
    async with evaluation_client(home, "http://127.0.0.1:5023", True) as client:
        result = await evaluate_dataset(client, dataset, measure_first_token=False, repeats=repeats)
    result["transport"] = "in_process"
    output = tmp_path / "reading-results.json"
    _save(output, result)
    print(result["summary"])
    print(f"Results: {output}")
    assert result["summary"]["passed"] == len(dataset.cases) * repeats
