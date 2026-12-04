from __future__ import annotations

import csv
from pathlib import Path

from PIL import Image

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


def test_page_segmentation_does_not_split_a_handwritten_arabic_terminal_stroke():
    project_root = Path(__file__).resolve().parents[2]
    images = project_root / "ai_engine" / "htr" / "dataset" / "golden_test" / "images"
    first_line = Image.open(images / "line_001.png").convert("RGB")
    second_line = Image.open(images / "line_002.png").convert("RGB")
    page = Image.new("RGB", (1000, 500), "white")
    page.paste(first_line, (200, 80))
    page.paste(second_line, (150, 250))

    result = ArabicHTREngine(threads=2).recognize_page(page)

    assert result["line_count"] == 2
    assert result["needs_review"] is True


def test_page_pipeline_keeps_the_validated_handwriting_model_as_default():
    project_root = Path(__file__).resolve().parents[2]
    golden_root = project_root / "ai_engine" / "htr" / "dataset" / "golden_test"
    with (golden_root / "labels.csv").open(encoding="utf-8-sig", newline="") as manifest:
        samples = list(csv.DictReader(manifest))

    engine = ArabicHTREngine(threads=2)
    errors = 0
    characters = 0
    for sample in samples:
        result = engine.recognize_page(golden_root / sample["image_path"])
        errors += _edit_distance(result["text"].replace("\n", ""), sample["ground_truth"])
        characters += len(sample["ground_truth"])
        assert result["model_name"] == "ArabicOCR-KHATT-CTC-ONNX"
        assert result["line_count"] == 1
        assert result["needs_review"] is True

    assert errors == 0
    assert characters == 24
