"""High-accuracy Arabic OCR backends (cross-platform PP-OCR Arabic ONNX + optional Windows WinRT Arabic OCR).

Used by ArabicHTREngine.recognize_page() to dramatically improve extraction accuracy on printed,
photographed, scanned, and dark/light-background Arabic exam pages while keeping 100% compatibility
with the bundled handwriting recognizer (ar.onnx).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np

DEFAULT_PPOCR_REC = Path(__file__).resolve().parent / "models" / "ppocr_arabic_rec.onnx"
DEFAULT_PPOCR_DICT = Path(__file__).resolve().parent / "models" / "ppocr_arabic_dict.txt"

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_LTR_RUN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@%+-]*[A-Za-z0-9]|[A-Za-z0-9]")
_WIN_OCR_AVAILABLE: bool | None = None


def fix_arabic_visual_to_logical(raw: str) -> str:
    """Convert visual L->R Arabic OCR output into logical RTL while keeping English/numbers LTR."""
    if not raw:
        return ""
    rev = raw[::-1]
    return _LTR_RUN_RE.sub(lambda m: m.group(0)[::-1], rev).strip()


def fix_winrt_rtl_line(words: list[str]) -> str:
    """Windows.Media.Ocr returns words in L->R visual order on Arabic lines; restore RTL order
    while preserving consecutive Latin/numeric phrases in L->R order."""
    if not words:
        return ""
    joined = " ".join(words)
    if not _ARABIC_CHAR_RE.search(joined):
        return joined.strip()

    # Group consecutive pure-LTR words so multi-word English phrases (e.g. 'Foreign Keys') stay LTR
    groups: list[list[str]] = []
    for w in words:
        is_ltr = bool(re.search(r"[A-Za-z]", w)) and not bool(_ARABIC_CHAR_RE.search(w))
        if groups and is_ltr and groups[-1][0] == "LTR":
            groups[-1].append(w)
        else:
            groups.append(["LTR" if is_ltr else "RTL", w])

    ordered_tokens: list[str] = []
    for grp in reversed(groups):
        if grp[0] == "LTR":
            ordered_tokens.extend(grp[1:])
        else:
            ordered_tokens.append(grp[1])
    return " ".join(ordered_tokens).strip()


def readability_score(text: str, confidence: float) -> float:
    """Heuristic quality score to compare OCR candidates (penalizes '#' garbage & favors Arabic words)."""
    cleaned = (text or "").strip()
    if not cleaned:
        return 0.0
    non_space = re.sub(r"\s+", "", cleaned)
    if not non_space:
        return 0.0
    arabic_or_alnum = len(re.findall(r"[\u0600-\u06FF0-9A-Za-z]", non_space))
    garbage = len(re.findall(r"[#؟?]", non_space))
    valid_ratio = arabic_or_alnum / max(len(non_space), 1)
    garbage_ratio = garbage / max(len(non_space), 1)
    words = [w for w in cleaned.split() if len(w) >= 2]
    word_bonus = min(1.0, len(words) / 4.0)
    return max(0.0, (confidence * 0.65 + valid_ratio * 0.35 - garbage_ratio * 0.8) * (0.4 + 0.6 * word_bonus))


class PPOCRArabicRecognizer:
    """Cross-platform Arabic text recognizer using PP-OCRv4 DBNet + PP-OCRv3 Arabic ONNX."""

    MODEL_NAME = "PPOCR-Arabic-ONNX"

    def __init__(
        self,
        rec_path: str | Path = DEFAULT_PPOCR_REC,
        dict_path: str | Path = DEFAULT_PPOCR_DICT,
        threads: int = 2,
    ) -> None:
        self.rec_path = Path(rec_path)
        self.dict_path = Path(dict_path)
        if not self.rec_path.is_file() or not self.dict_path.is_file():
            raise FileNotFoundError("PP-OCR Arabic ONNX model or dictionary not found")
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, int(threads))
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(str(self.rec_path), opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.chars = ["blank"] + [
            line.rstrip("\r\n")
            for line in self.dict_path.read_text(encoding="utf-8").splitlines()
        ] + [" "]

    def _decode(self, probs: np.ndarray) -> tuple[str, float]:
        preds_idx = probs.argmax(axis=-1)
        preds_prob = probs.max(axis=-1)
        out_chars: list[str] = []
        confs: list[float] = []
        prev = 0
        for idx, p in zip(preds_idx, preds_prob):
            i = int(idx)
            if i != 0 and i != prev and i < len(self.chars):
                out_chars.append(self.chars[i])
                confs.append(float(p))
            prev = i
        text = fix_arabic_visual_to_logical("".join(out_chars))
        conf = float(np.mean(confs)) if confs else 0.0
        return text, max(0.0, min(1.0, conf))

    def recognize_crop(self, crop_bgr: np.ndarray) -> tuple[str, float]:
        if crop_bgr.size == 0 or crop_bgr.shape[0] < 4 or crop_bgr.shape[1] < 4:
            return "", 0.0
        work = crop_bgr
        gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY) if work.ndim == 3 else work
        # Invert dark-background crops (white text on dark UI/chalkboard) to black-on-white
        if float(np.median(gray)) < 115.0:
            work = 255 - work
        if work.ndim == 2:
            work = cv2.cvtColor(work, cv2.COLOR_GRAY2BGR)
        ch, cw = work.shape[:2]
        # Slight horizontal expansion (1.12x) preserves Arabic inter-word spacing on tight fonts
        nw = max(16, min(1800, int(round(cw * 48.0 * 1.12 / max(ch, 1)))))
        resized = cv2.resize(work, (nw, 48), interpolation=cv2.INTER_CUBIC)
        tensor = ((resized.astype(np.float32) / 255.0 - 0.5) / 0.5).transpose(2, 0, 1)[None]
        probs = self.session.run(None, {self.input_name: tensor})[0][0]
        return self._decode(probs)

    def recognize_page(self, page_bgr: np.ndarray, detector: Any, det_side: int = 1600) -> dict[str, Any]:
        h_img, w_img = page_bgr.shape[:2]
        prob = detector.prob_map(page_bgr, side=det_side)
        mask = (prob > 0.30).astype(np.uint8)
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

        boxes: list[tuple[int, int, int, int]] = []
        for cnt in contours:
            x, y, cw, ch = cv2.boundingRect(cnt)
            if cw < 8 or ch < 8:
                continue
            if float(prob[y:y + ch, x:x + cw].mean()) < 0.45:
                continue
            pad_y = max(3, int(ch * 0.35))
            pad_x = max(4, int(ch * 0.45))
            x0, y0 = max(0, x - pad_x), max(0, y - pad_y)
            x1, y1 = min(w_img, x + cw + pad_x), min(h_img, y + ch + pad_y)
            boxes.append((y0, x0, x1, y1))

        if not boxes:
            return {"text": "", "lines": [], "confidence": 0.0, "method": "ppocr_arabic"}

        # Group boxes that share the same horizontal text line
        boxes.sort(key=lambda b: (b[0], -b[1]))
        rows: list[list[tuple[int, int, int, int]]] = []
        for b in boxes:
            placed = False
            for row in rows:
                ry0 = min(r[0] for r in row)
                ry1 = max(r[3] for r in row)
                ov = min(b[3], ry1) - max(b[0], ry0)
                if ov >= 0.45 * min(b[3] - b[0], ry1 - ry0):
                    row.append(b)
                    placed = True
                    break
            if not placed:
                rows.append([b])

        rows.sort(key=lambda row: min(r[0] for r in row))
        lines: list[dict[str, Any]] = []
        for row in rows:
            row.sort(key=lambda b: -b[1])  # RTL: right-to-left within the row
            parts: list[str] = []
            row_confs: list[float] = []
            for y0, x0, x1, y1 in row:
                txt, conf = self.recognize_crop(page_bgr[y0:y1, x0:x1])
                if txt and conf >= 0.40:
                    parts.append(txt)
                    row_confs.append(conf)
            if not parts:
                continue
            line_text = " ".join(parts).strip()
            line_conf = float(np.mean(row_confs))
            rx0 = min(r[1] for r in row)
            ry0 = min(r[0] for r in row)
            rx1 = max(r[2] for r in row)
            ry1 = max(r[3] for r in row)
            lines.append({
                "line_number": len(lines) + 1,
                "text": line_text,
                "confidence": round(line_conf, 6),
                "confidence_percent": round(line_conf * 100.0, 2),
                "needs_review": line_conf < 0.60,
                "box": [int(rx0), int(ry0), int(rx1), int(ry1)],
                "angle_degrees": 0.0,
                "alternatives": [],
            })

        text = "\n".join(item["text"] for item in lines if item["text"]).strip()
        avg_conf = float(np.mean([item["confidence"] for item in lines])) if lines else 0.0
        return {
            "text": text,
            "lines": lines,
            "confidence": round(avg_conf, 6),
            "method": "ppocr_arabic",
        }


_WINRT_OCR_PS = r"""
$ImgPath = $env:MADAR_OCR_IMG
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrResult, Windows.Media.Ocr, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null
[System.IO.WindowsRuntimeStreamExtensions] | Out-Null

$langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
$arLang = $langs | Where-Object { $_.LanguageTag -like 'ar*' } | Select-Object -First 1
if (-not $arLang) { Write-Output '{"available":false,"lines":[]}'; exit 0 }
$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($arLang)
$fs = [System.IO.File]::OpenRead($ImgPath)
try {
    $ras = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ras)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($ocr.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $outLines = @()
    foreach ($ln in $res.Lines) {
        $words = @()
        $x0 = 999999; $y0 = 999999; $x1 = 0; $y1 = 0
        foreach ($w in $ln.Words) {
            $words += $w.Text
            $r = $w.BoundingRect
            if ($r.X -lt $x0) { $x0 = [int]$r.X }
            if ($r.Y -lt $y0) { $y0 = [int]$r.Y }
            if (($r.X + $r.Width) -gt $x1) { $x1 = [int]($r.X + $r.Width) }
            if (($r.Y + $r.Height) -gt $y1) { $y1 = [int]($r.Y + $r.Height) }
        }
        $outLines += @{ words = $words; box = @($x0, $y0, $x1, $y1) }
    }
    @{ available = $true; lines = $outLines } | ConvertTo-Json -Depth 4 -Compress
} finally {
    $fs.Dispose()
}
"""


def recognize_page_windows_ocr(page_bgr: np.ndarray) -> dict[str, Any] | None:
    """Use Windows built-in WinRT Arabic OCR (ar-SA) when running on Windows with Arabic pack installed."""
    global _WIN_OCR_AVAILABLE
    if sys.platform != "win32" or os.getenv("MADAR_DISABLE_WIN_OCR") == "1":
        return None
    if _WIN_OCR_AVAILABLE is False:
        return None

    tmp_img: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_img = Path(tf.name)
        ok, buf = cv2.imencode(".png", page_bgr)
        if not ok:
            return None
        tmp_img.write_bytes(buf.tobytes())

        env = os.environ.copy()
        env["MADAR_OCR_IMG"] = str(tmp_img)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINRT_OCR_PS],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=20,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        raw_out = proc.stdout.strip().splitlines()[-1]
        data = json.loads(raw_out)
        if not data.get("available"):
            _WIN_OCR_AVAILABLE = False
            return None
        _WIN_OCR_AVAILABLE = True

        raw_lines = data.get("lines") or []
        if isinstance(raw_lines, dict):
            raw_lines = [raw_lines]

        lines: list[dict[str, Any]] = []
        for item in raw_lines:
            words = item.get("words") or []
            if isinstance(words, str):
                words = [words]
            text = fix_winrt_rtl_line([str(w) for w in words if str(w).strip()])
            if not text:
                continue
            box = item.get("box") or [0, 0, 0, 0]
            lines.append({
                "line_number": len(lines) + 1,
                "text": text,
                "confidence": 0.90,
                "confidence_percent": 90.0,
                "needs_review": False,
                "box": [int(v) for v in box[:4]],
                "angle_degrees": 0.0,
                "alternatives": [],
            })

        full_text = "\n".join(ln["text"] for ln in lines).strip()
        return {
            "text": full_text,
            "lines": lines,
            "confidence": 0.90 if lines else 0.0,
            "method": "windows_arabic_ocr",
        }
    except Exception:
        return None
    finally:
        if tmp_img is not None:
            tmp_img.unlink(missing_ok=True)
