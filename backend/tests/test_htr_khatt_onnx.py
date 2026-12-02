from __future__ import annotations

import csv
from pathlib import Path

from ai_engine.htr.engine import ArabicHTREngine


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, 1):
        current = [i]
        for j, right_char in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left_char != right_char)))
        previous = current
    return previous[-1]


def test_bundled_khatt_onnx_runs_on_madar_golden_lines_and_routes_them_to_review():
    project_root = Path(__file__).resolve().parents[2]
    golden_root = project_root / "ai_engine" / "htr" / "dataset" / "golden_test"
    with (golden_root / "labels.csv").open(encoding="utf-8-sig", newline="") as manifest:
        samples = list(csv.DictReader(manifest))

    engine = ArabicHTREngine(threads=2)
    assert engine.model_name == "ArabicOCR-KHATT-CTC-ONNX"
    assert engine.session.get_inputs()[0].shape == [1, 1, 96, 1536]

    errors = 0
    characters = 0
    for sample in samples:
        result = engine.recognize_line(golden_root / sample["image_path"])
        errors += _edit_distance(result["text"], sample["ground_truth"])
        characters += len(sample["ground_truth"])
        assert result["needs_review"] is True

    assert len(samples) == 2
    assert errors == 1
    assert characters == 24
    assert errors / characters < 0.05