from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ai_engine.htr.reference.page import DEFAULT_DET


def test_default_htr_uses_the_validated_khatt_handwriting_model():
    root = Path(__file__).resolve().parents[2]
    config_path = root / "ai_engine" / "htr" / "models" / "arabicocr_khatt.json"
    model_path = root / "ai_engine" / "htr" / "models" / "arabicocr_khatt.onnx"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["model_name"] == "ArabicOCR-KHATT-CTC-ONNX"
    assert config["height"] == 96
    assert config["input_width"] == 1536
    assert config["script"] == "arabic"
    assert config["reading_order_rtl"] is True
    assert model_path.is_file()
    assert hashlib.sha256(model_path.read_bytes()).hexdigest() == config["model_sha256"]


def test_default_text_detector_path_points_to_bundled_detector():
    assert DEFAULT_DET.is_file()
    assert DEFAULT_DET.name == "ppocr_det_v4.onnx"
    assert DEFAULT_DET.parent.name == "models"



def test_arabic_khatt_model_assets_are_pinned_and_existing_baseline_is_kept():
    root = Path(__file__).resolve().parents[2]
    model_dir = root / "ai_engine" / "htr" / "models"
    config_path = model_dir / "arabicocr_khatt.json"
    model_path = model_dir / "arabicocr_khatt.onnx"
    language_model_path = model_dir / "arabicocr_khatt_bigram_lm.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))

    assert model_path.is_file()
    assert language_model_path.is_file()
    assert (model_dir / "FIXFIPS_MIT_LICENSE.txt").is_file()
    assert config["height"] == 96
    assert config["input_width"] == 1536
    assert config["output_layout"] == "TBC"
    assert config["suppressed_class_ids"] == [1, 2, 3]
    assert config["review_threshold"] == 0.9
    assert config["always_review"] is True
    assert len(config["charset"]) + 1 == 75
    assert hashlib.sha256(model_path.read_bytes()).hexdigest() == config["model_sha256"]
