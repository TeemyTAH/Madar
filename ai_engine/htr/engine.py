from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from .reference.charset import Charset
from .reference.decode import beam_search
from .reference.text import from_output, from_visual


class _CharacterBigramLM:
    """Small adapter for the bundled character bigram model."""

    order = 2

    def __init__(self, data: dict[str, Any], vocab: list[str], weight: float) -> None:
        self.alpha = max(0.0, float(weight))
        self.beta = 0.0
        self.lm = self
        self.token_ids = {token: index for index, token in enumerate(vocab)}
        self.default = float(data.get("default", -5.0))
        self.bigrams = {
            tuple(int(part) for part in key.split(",")): float(value)
            for key, value in data.get("bigrams", {}).items()
        }

    def logp(self, context: str, char: str) -> float:
        if not context:
            return 0.0
        previous_id = self.token_ids.get(context[-1])
        next_id = self.token_ids.get("<eos>" if char == "\x03" else char)
        if previous_id is None or next_id is None:
            return self.default
        return self.bigrams.get((previous_id, next_id), self.default)


class HTRConfigurationError(RuntimeError):
    """Raised when the Arabic HTR model/configuration is inconsistent."""


class ArabicHTREngine:
    """Arabic line/page recognizer backed by the bundled ONNX CTC model.

    The default bundled recognizer is a line-level Arabic CRNN trained on KHATT.
    The prior small CTC model remains available as a fallback. Beam confidence is a
    search-posterior indicator and is not a calibrated character-accuracy estimate.
    """

    MODEL_NAME = "ArabicOCR-KHATT-CRNN-ONNX"

    def __init__(
        self,
        model_path: str | Path | None = None,
        config_path: str | Path | None = None,
        detector_path: str | Path | None = None,
        threads: int = 1,
        beam_size: int = 16,
        review_threshold: float | None = None,
    ) -> None:
        model_dir = Path(__file__).resolve().parent / "models"
        if model_path is None:
            preferred_model = model_dir / "arabicocr_khatt.onnx"
            if preferred_model.is_file():
                model_path = preferred_model
                config_path = config_path or model_dir / "arabicocr_khatt.json"
            else:
                model_path = model_dir / "ar.onnx"
                config_path = config_path or model_dir / "ar.json"
        elif config_path is None:
            default_config = (
                "arabicocr_khatt.json"
                if Path(model_path).name == "arabicocr_khatt.onnx"
                else "ar.json"
            )
            config_path = model_dir / default_config

        self.model_path = Path(model_path).expanduser().resolve()
        self.config_path = Path(config_path).expanduser().resolve()
        self.detector_path = Path(detector_path or model_dir / "ppocr_det_v4.onnx").expanduser().resolve()

        if not self.model_path.is_file():
            raise FileNotFoundError(f"Arabic HTR model not found: {self.model_path}")
        if not self.config_path.is_file():
            raise FileNotFoundError(f"Arabic HTR configuration not found: {self.config_path}")
        try:
            self.meta = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
            self.charset_text = str(self.meta["charset"])
            self.height = int(self.meta["height"])
            self.downsample = int(self.meta["downsample"])
            self.script = str(self.meta["script"])
            rtl_value = self.meta["rtl"]
            if not isinstance(rtl_value, bool):
                raise TypeError("rtl must be a JSON boolean")
            self.rtl = rtl_value
            reading_order_rtl = self.meta.get("reading_order_rtl", rtl_value)
            if not isinstance(reading_order_rtl, bool):
                raise TypeError("reading_order_rtl must be a JSON boolean")
            self.reading_order_rtl = reading_order_rtl
            self.input_width = int(self.meta.get("input_width", 0))
            self.output_layout = str(self.meta.get("output_layout", "BTC"))
            self.output_order = str(self.meta.get("output_order", "logical"))
            self.preprocessing = str(self.meta.get("preprocessing", "legacy"))
            self.suppressed_classes = tuple(
                int(value) for value in self.meta.get("suppressed_class_ids", [])
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise HTRConfigurationError(f"Invalid HTR model configuration: {exc}") from exc

        if not self.charset_text or len(set(self.charset_text)) != len(self.charset_text):
            raise HTRConfigurationError("HTR charset is empty or contains duplicate characters")
        if self.height not in (64, 96) or self.downsample <= 0 or self.input_width < 0:
            raise HTRConfigurationError("Unsupported HTR image height/width/downsample configuration")
        if self.input_width and self.input_width < self.downsample * 4:
            raise HTRConfigurationError("HTR input width is too small")
        if self.script != "arabic":
            raise HTRConfigurationError("The bundled HTR model must support Arabic")
        if self.output_layout not in ("BTC", "TBC"):
            raise HTRConfigurationError(f"Unsupported HTR output layout: {self.output_layout}")
        configured_review_threshold = (
            self.meta.get("review_threshold", 0.60)
            if review_threshold is None
            else review_threshold
        )
        if not 0.0 <= float(configured_review_threshold) <= 1.0:
            raise ValueError("review_threshold must be between 0 and 1")

        try:
            import onnxruntime as ort
        except ImportError as exc:  # lazy import keeps non-AI API tools importable
            raise RuntimeError("onnxruntime is required for Arabic HTR inference") from exc

        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, int(threads))
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(
            str(self.model_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )

        inputs = self.session.get_inputs()
        outputs = self.session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1:
            raise HTRConfigurationError("Expected one input and one output tensor")
        input_meta, output_meta = inputs[0], outputs[0]
        if len(input_meta.shape) != 4 or input_meta.shape[1] != 1 or input_meta.shape[2] != self.height:
            raise HTRConfigurationError(f"Unexpected HTR input tensor shape: {input_meta.shape}")
        if self.input_width and isinstance(input_meta.shape[3], int) and input_meta.shape[3] != self.input_width:
            raise HTRConfigurationError(f"Unexpected HTR input width: {input_meta.shape[3]}")
        if output_meta.shape[-1] != len(self.charset_text) + 1:
            raise HTRConfigurationError(
                "Model output classes do not match charset length plus CTC blank"
            )

        self.input_name = input_meta.name
        self.output_name = output_meta.name
        self.charset = Charset(self.charset_text)
        if any(index <= 0 or index >= self.charset.num_classes for index in self.suppressed_classes):
            raise HTRConfigurationError("Suppressed CTC class index is outside the model vocabulary")
        self.providers = self.session.get_providers()
        configured_beam = self.meta.get("beam_size", beam_size)
        self.beam_size = max(1, min(int(configured_beam), 64))
        self.review_threshold = float(configured_review_threshold)
        # Beam-search scores are not calibrated probabilities. A model can return a
        # deceptively high score for a partial line, so model metadata can require
        # human review until a representative Madar validation set calibrates it.
        self.always_review = bool(self.meta.get("always_review", False))
        self.model_name = str(self.meta.get("model_name", self.MODEL_NAME))
        model_digest = hashlib.sha256(self.model_path.read_bytes()).hexdigest()
        expected_digest = self.meta.get("model_sha256")
        if expected_digest and expected_digest != model_digest:
            raise HTRConfigurationError("HTR model checksum does not match its configuration")
        self.model_version = model_digest[:16]
        self.lm: _CharacterBigramLM | None = None
        lm_name = self.meta.get("bigram_lm")
        if lm_name:
            lm_path = self.config_path.parent / str(lm_name)
            if not lm_path.is_file():
                raise FileNotFoundError(f"Arabic HTR language model not found: {lm_path}")
            try:
                lm_data = json.loads(lm_path.read_text(encoding="utf-8"))
                vocab = self.meta["vocab"]
                self.lm = _CharacterBigramLM(
                    lm_data,
                    [str(token) for token in vocab],
                    float(self.meta.get("bigram_lm_weight", 0.3)),
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                raise HTRConfigurationError(f"Invalid HTR language model: {exc}") from exc
        self._detector: Any | None = None
        self.ppocr_rec_path = model_dir / "ppocr_arabic_rec.onnx"
        self.ppocr_dict_path = model_dir / "ppocr_arabic_dict.txt"
        self._ppocr_recognizer: Any | None = None

    def preprocess_line(self, source: str | Path | Image.Image) -> np.ndarray:
        """Apply the preprocessing profile recorded for this HTR model."""
        if getattr(self, "preprocessing", "legacy") == "khatt_clahe_otsu_v1":
            return self._preprocess_khatt_line(source)

        if isinstance(source, Image.Image):
            image = source.copy()
        else:
            with Image.open(source) as opened:
                image = ImageOps.exif_transpose(opened).copy()

        image = ImageOps.autocontrast(image.convert("L"), cutoff=1)
        width, height = image.size
        if width <= 0 or height <= 0:
            raise ValueError("Invalid line image dimensions")

        new_width = max(self.downsample * 4, round(width * self.height / height))
        new_width = min(new_width, 2048)
        image = image.resize((new_width, self.height), Image.Resampling.BILINEAR)
        array = 1.0 - np.asarray(image, dtype=np.float32) / 255.0
        if self.rtl:
            array = np.ascontiguousarray(array[:, ::-1])

        padded_width = ((new_width + self.downsample - 1) // self.downsample) * self.downsample
        if padded_width != new_width:
            array = np.pad(array, ((0, 0), (0, padded_width - new_width)), mode="constant")
        return np.ascontiguousarray(array[None, None, :, :], dtype=np.float32)

    def _preprocess_khatt_line(self, source: str | Path | Image.Image) -> np.ndarray:
        """Match the KHATT checkpoint's CLAHE, Otsu, height-96, white-pad pipeline."""
        import cv2

        if isinstance(source, Image.Image):
            image = source.copy()
        else:
            with Image.open(source) as opened:
                image = ImageOps.exif_transpose(opened).copy()

        gray = np.asarray(image.convert("L"), dtype=np.uint8)
        if gray.ndim != 2 or gray.size == 0:
            raise ValueError("Invalid line image dimensions")

        gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        _, inverse = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

        def text_likelihood(candidate: np.ndarray) -> float:
            black_ratio = float((candidate == 0).mean())
            horizontal_profile = (candidate == 0).sum(axis=1).astype(np.float32)
            return -abs(black_ratio - 0.25) + float(horizontal_profile.var()) / 1e6

        image_array = binary if text_likelihood(binary) > text_likelihood(inverse) else inverse
        black_ratio = float((image_array == 0).mean())
        if black_ratio < 0.03 or black_ratio > 0.90:
            image_array = cv2.adaptiveThreshold(
                gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 15
            )
        if float(image_array.mean()) < 127:
            image_array = 255 - image_array
        image_array = cv2.medianBlur(image_array, 3)
        image_array = cv2.morphologyEx(
            image_array, cv2.MORPH_OPEN, np.ones((1, 2), dtype=np.uint8), iterations=1
        )

        image = Image.fromarray(image_array)
        width, height = image.size
        if width <= 0 or height <= 0:
            raise ValueError("Invalid line image dimensions")
        resized_width = max(1, int(width * (self.height / height)))
        image = image.resize((resized_width, self.height), Image.Resampling.LANCZOS)
        if self.input_width and image.width > self.input_width:
            image = image.resize((self.input_width, self.height), Image.Resampling.LANCZOS)

        if self.input_width:
            canvas = Image.new("L", (self.input_width, self.height), 255)
            canvas.paste(image, (0, 0))
            image = canvas
        pixels = np.asarray(image, dtype=np.float32) / 255.0
        return np.ascontiguousarray(pixels[None, None, :, :], dtype=np.float32)

    def _run_logits(self, tensor: np.ndarray) -> np.ndarray:
        output = self.session.run([self.output_name], {self.input_name: tensor})[0]
        layout = getattr(self, "output_layout", "BTC")
        if output.ndim != 3:
            raise HTRConfigurationError(f"Unexpected HTR output shape: {output.shape}")
        if layout == "TBC":
            if output.shape[1] != 1:
                raise HTRConfigurationError(f"Unexpected HTR output batch shape: {output.shape}")
            logits = output[:, 0, :]
        else:
            if output.shape[0] != 1:
                raise HTRConfigurationError(f"Unexpected HTR output batch shape: {output.shape}")
            logits = output[0]
        if logits.shape[-1] != self.charset.num_classes:
            raise HTRConfigurationError("Runtime output class count does not match configured charset")
        suppressed = getattr(self, "suppressed_classes", ())
        if suppressed:
            logits = logits.copy()
            logits[:, list(suppressed)] = -1.0e9
        return logits

    def decode(self, logits: np.ndarray) -> str:
        """CTC greedy decoder retained for baseline comparison and compatibility."""
        ids = np.argmax(logits, axis=-1)
        return self.charset.decode_greedy(ids)

    def restore_text_order(self, text: str) -> str:
        if getattr(self, "output_order", "logical") == "visual_ltr":
            return from_visual(text)
        return from_output(text, self.script)

    def recognize_line(self, source: str | Path | Image.Image, beam_size: int | None = None) -> dict[str, Any]:
        total_start = time.perf_counter()
        prep_start = time.perf_counter()
        tensor = self.preprocess_line(source)
        prep_ms = (time.perf_counter() - prep_start) * 1000

        inference_start = time.perf_counter()
        logits = self._run_logits(tensor)
        inference_ms = (time.perf_counter() - inference_start) * 1000

        decode_start = time.perf_counter()
        decoded = beam_search(
            logits,
            self.charset,
            beam=max(1, min(int(beam_size or self.beam_size), 64)),
            lm=getattr(self, "lm", None),
        )
        text = self.restore_text_order(decoded.text).strip()
        alternatives = [
            {"text": self.restore_text_order(candidate).strip(), "posterior": round(float(score), 6)}
            for candidate, score in decoded.alternatives[:5]
        ]
        decode_ms = (time.perf_counter() - decode_start) * 1000
        total_ms = (time.perf_counter() - total_start) * 1000
        confidence = max(0.0, min(1.0, float(decoded.confidence)))
        needs_review = (
            getattr(self, "always_review", False)
            or (not text)
            or (not decoded.valid)
            or confidence < self.review_threshold
        )

        return {
            "text": text,
            "raw_text": decoded.text,
            "confidence": round(confidence, 6),
            "confidence_percent": round(confidence * 100, 2),
            "needs_review": bool(needs_review),
            "decoder": "ctc_prefix_beam_search",
            "beam_size": max(1, min(int(beam_size or self.beam_size), 64)),
            "alternatives": alternatives,
            "preprocessing_ms": round(prep_ms, 2),
            "inference_ms": round(inference_ms, 2),
            "decoding_ms": round(decode_ms, 2),
            "total_ms": round(total_ms, 2),
            "frames": int(logits.shape[0]),
            "classes": int(logits.shape[1]),
            "input_shape": list(tensor.shape),
            "model_name": getattr(self, "model_name", self.MODEL_NAME),
            "model_version": self.model_version,
        }

    def _get_detector(self):
        if self._detector is None:
            if not self.detector_path.is_file():
                raise FileNotFoundError(f"Arabic text detector not found: {self.detector_path}")
            from .reference.page import TextDetector
            self._detector = TextDetector(path=self.detector_path)
        return self._detector

    def _get_ppocr_recognizer(self):
        rec_path = getattr(self, "ppocr_rec_path", None)
        dict_path = getattr(self, "ppocr_dict_path", None)
        if not rec_path or not dict_path or not Path(rec_path).is_file() or not Path(dict_path).is_file():
            return None
        if getattr(self, "_ppocr_recognizer", None) is None:
            from .ppocr_arabic import PPOCRArabicRecognizer
            self._ppocr_recognizer = PPOCRArabicRecognizer(rec_path=rec_path, dict_path=dict_path)
        return self._ppocr_recognizer

    @staticmethod
    def _load_page(source: str | Path | Image.Image) -> np.ndarray:
        import cv2
        if isinstance(source, Image.Image):
            image = ImageOps.exif_transpose(source).convert("RGB")
        else:
            with Image.open(source) as opened:
                image = ImageOps.exif_transpose(opened).convert("RGB")
        rgb = np.asarray(image, dtype=np.uint8)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    def _format_ocr_candidate(self, candidate: dict[str, Any], total_start: float) -> dict[str, Any]:
        lines = candidate.get("lines") or []
        text = str(candidate.get("text") or "").strip()
        confidence = float(candidate.get("confidence") or 0.0)
        method = str(candidate.get("method") or "ppocr_arabic")
        needs_review = (not lines) or (not text) or confidence < self.review_threshold
        return {
            "text": text,
            "lines": lines,
            "line_count": len(lines),
            "confidence": round(confidence, 6),
            "confidence_percent": round(confidence * 100.0, 2),
            "needs_review": bool(needs_review),
            "status": "REQUIRES_REVIEW" if needs_review else "SUCCEEDED",
            "segmentation_method": method,
            "model_name": "Madar-Hybrid-ArabicOCR" if method != "dbnet" else getattr(self, "model_name", self.MODEL_NAME),
            "model_version": self.model_version,
            "detector_name": "Windows-WinRT-ArabicOCR" if method == "windows_arabic_ocr" else "PP-OCRv4-DBNet",
            "total_ms": round((time.perf_counter() - total_start) * 1000, 2),
            "confidence_note": "Hybrid Arabic OCR (Windows WinRT / PP-OCR Arabic ONNX / KHATT Handwriting CTC).",
        }

    def recognize_page(
        self,
        source: str | Path | Image.Image,
        beam_size: int | None = None,
        paper: bool = True,
        use_detector: bool = True,
    ) -> dict[str, Any]:
        """Detect text lines on a page and recognize them in Arabic reading order."""
        total_start = time.perf_counter()
        page = self._load_page(source)

        # Hybrid high-accuracy printed/scanned OCR path (active on real Arabic engines, skipped in unit-test fakes)
        best_ocr: tuple[float, dict[str, Any]] | None = None
        if use_detector and getattr(self, "script", "") == "arabic" and getattr(self, "ppocr_rec_path", None):
            from .ppocr_arabic import readability_score, recognize_page_windows_ocr

            win_cand = recognize_page_windows_ocr(page)
            if win_cand and win_cand.get("text"):
                win_score = readability_score(win_cand["text"], float(win_cand.get("confidence") or 0.0))
                best_ocr = (win_score, win_cand)
                if win_score >= 0.72:
                    return self._format_ocr_candidate(win_cand, total_start)

            ppocr = self._get_ppocr_recognizer()
            if ppocr is not None:
                try:
                    pp_cand = ppocr.recognize_page(page, detector=self._get_detector(), det_side=1600)
                    if pp_cand and pp_cand.get("text"):
                        pp_score = readability_score(pp_cand["text"], float(pp_cand.get("confidence") or 0.0))
                        if best_ocr is None or pp_score > best_ocr[0]:
                            best_ocr = (pp_score, pp_cand)
                        if pp_score >= 0.60:
                            return self._format_ocr_candidate(pp_cand, total_start)
                except Exception:
                    pass

        from .reference.page import segment_page

        work_page = page
        if getattr(self, "ppocr_rec_path", None):
            import cv2
            gray_check = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY) if page.ndim == 3 else page
            if float(np.median(gray_check)) < 110.0:
                work_page = 255 - page

        lines = []
        segmentation_method = "dbnet"
        if use_detector:
            lines = segment_page(
                work_page,
                method="db",
                rtl=getattr(self, "reading_order_rtl", self.rtl),
                paper=paper,
                det=self._get_detector(),
            )
        if not lines:
            segmentation_method = "blobs_fallback"
            lines = segment_page(work_page, method="blobs", rtl=getattr(self, "reading_order_rtl", self.rtl), paper=paper)
        if not lines:
            segmentation_method = "projection_fallback"
            lines = segment_page(work_page, method="projection", rtl=getattr(self, "reading_order_rtl", self.rtl), paper=paper)

        recognized: list[dict[str, Any]] = []
        for index, line in enumerate(lines, start=1):
            line_array = line.image
            if getattr(self, "preprocessing", "legacy") == "khatt_clahe_otsu_v1" and line_array.ndim == 3:
                import cv2
                line_array = cv2.cvtColor(line_array, cv2.COLOR_BGR2RGB)
            line_image = Image.fromarray(line_array)
            result = self.recognize_line(line_image, beam_size=beam_size)
            recognized.append({
                "line_number": index,
                "text": result["text"],
                "confidence": result["confidence"],
                "confidence_percent": result["confidence_percent"],
                "needs_review": result["needs_review"],
                "box": [int(v) for v in line.box],
                "angle_degrees": round(float(line.angle), 3),
                "alternatives": result["alternatives"],
                "timing_ms": {
                    "preprocessing": result["preprocessing_ms"],
                    "inference": result["inference_ms"],
                    "decoding": result["decoding_ms"],
                    "total": result["total_ms"],
                },
            })

        full_text = "\n".join(item["text"] for item in recognized if item["text"])
        confidences = [item["confidence"] for item in recognized]
        confidence = min(confidences) if confidences else 0.0

        if best_ocr is not None:
            from .ppocr_arabic import readability_score
            htr_score = readability_score(full_text, float(np.mean(confidences)) if confidences else 0.0)
            if best_ocr[0] >= htr_score:
                return self._format_ocr_candidate(best_ocr[1], total_start)

        needs_review = (not recognized) or any(item["needs_review"] for item in recognized)
        return {
            "text": full_text,
            "lines": recognized,
            "line_count": len(recognized),
            "confidence": round(confidence, 6),
            "confidence_percent": round(confidence * 100, 2),
            "needs_review": bool(needs_review),
            "status": "REQUIRES_REVIEW" if needs_review else "SUCCEEDED",
            "segmentation_method": segmentation_method,
            "model_name": getattr(self, "model_name", self.MODEL_NAME),
            "model_version": self.model_version,
            "detector_name": "PP-OCRv4-DBNet" if segmentation_method == "dbnet" else None,
            "total_ms": round((time.perf_counter() - total_start) * 1000, 2),
            "confidence_note": "Beam posterior is an uncalibrated hypothesis score, not a validated accuracy probability.",
        }
