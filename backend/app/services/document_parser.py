"""Extract text and structured questions/answer keys from uploaded exam documents."""
from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import fitz
from PIL import Image

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_ARABIC_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED]")

_ORDINAL_MAP = {
    "الاول": 1, "الأول": 1, "اول": 1, "أول": 1, "الاولى": 1, "الأولى": 1,
    "الثاني": 2, "ثاني": 2, "الثانية": 2, "الثانيه": 2,
    "الثالث": 3, "ثالث": 3, "الثالثة": 3, "الثالثه": 3,
    "الرابع": 4, "رابع": 4, "الرابعة": 4, "الرابعه": 4,
    "الخامس": 5, "خامس": 5, "الخامسة": 5, "الخامسه": 5,
    "السادس": 6, "سادس": 6, "السادسة": 6, "السادسه": 6,
    "السابع": 7, "سابع": 7, "السابعة": 7, "السابعه": 7,
    "الثامن": 8, "ثامن": 8, "الثامنة": 8, "الثامنه": 8,
    "التاسع": 9, "تاسع": 9, "التاسعة": 9, "التاسعه": 9,
    "العاشر": 10, "عاشر": 10, "العاشرة": 10, "العاشره": 10,
}

_ORDINAL_PATTERN = "|".join(sorted(_ORDINAL_MAP.keys(), key=len, reverse=True))

_ARABIC_CHOICE_TO_LATIN = {
    "ا": "A", "أ": "A", "إ": "A", "آ": "A", "a": "A",
    "ب": "B", "b": "B",
    "ج": "C", "c": "C",
    "د": "D", "d": "D",
    "ه": "E", "هـ": "E", "e": "E",
    "و": "F", "f": "F",
}

_TRUE_TOKENS = {"صح", "صواب", "صحيح", "صحيحة", "صحيحه", "نعم", "true", "t", "✓", "✔"}
_FALSE_TOKENS = {"خطا", "خطأ", "غلط", "خاطئ", "خاطئة", "خاطئه", "لا", "false", "f", "✗", "✘", "×"}

# Tier 1: Explicit question headings like "السؤال الأول:", "إجابة السؤال الثاني:", "س1:", "Q1:"
_MAJOR_QUESTION_RE = re.compile(
    rf"^\s*(?:(?:إجابة|اجابة|جواب|حل|نموذج\s+إجابة|نموذج\s+اجابة)\s+)?"
    rf"(?:(?:السؤال|سؤال|س|Question|Q)\s*(?:({_ORDINAL_PATTERN})|([0-9]{{1,3}})))\s*[:\-\.\)\u060C]*\s*(.*)$",
    re.IGNORECASE,
)

# Tier 2: Plain numbered list like "1.", "1-", "1)", "(1)"
_NUMBERED_QUESTION_RE = re.compile(
    r"^\s*\(?\s*([0-9]{1,3})\s*[\)\.\-:\u060C]\s*(.*)$"
)

# Sub-item inside an essay answer, e.g., "1) تعريف تشكيل المعادن"
_SUBITEM_RE = re.compile(r"^\s*\(?\s*([0-9]{1,2})\s*[\)\.\-:]\s+(.+)$")

_CHOICE_RE = re.compile(
    r"^\s*[\(\[]?\s*([أإآابجدهوA-Fa-f])\s*[\)\.\-\]:]\s+(.+?)\s*$"
)

_INLINE_ANSWER_RE = re.compile(
    r"(?:^|\n)\s*(?:الإجابة\s*النموذجية|الاجابة\s*النموذجية|الإجابة\s*الصحيحة|الاجابة\s*الصحيحة|"
    r"الإجابة|الاجابة|الجواب|الحل|نموذج\s*الإجابة|Answer|Model\s*Answer|Ans)\s*[:\-]\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)

_MARKS_RE = re.compile(
    r"[\(\[]\s*([0-9]+(?:\.[0-9]+)?)\s*(?:درجة|درجات|درجه|علامة|علامات|نقطة|نقاط|marks?|pts?|points?)\s*[\)\]]",
    re.IGNORECASE,
)

# Lines that are purely dotted/dashed writing placeholders or document footers
_DOTTED_LINE_RE = re.compile(r"^[\s\.\-_…—–=•*]{6,}$")
_FOOTER_STOP_RE = re.compile(
    r"^\s*(?:انتهت\s+الأسئلة|انتهى\s+الاختبار|ملخص\s+توزيع\s+الدرجات|توزيع\s+الدرجات|"
    r"تنبيه\s+علمي|ملاحظة\s+ختامية|مع\s+تمنياتنا|بالتوفيق|End\s+of\s+Exam)",
    re.IGNORECASE,
)


def normalize_digits(text: str) -> str:
    return str(text or "").translate(_ARABIC_DIGITS)


def normalize_simple(text: str) -> str:
    value = unicodedata.normalize("NFC", normalize_digits(text)).strip()
    value = _ARABIC_DIACRITICS.sub("", value).replace("ـ", "")
    value = value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}))
    value = re.sub(r"\s+", " ", value)
    return value.casefold()


def extract_text_from_file(path: Path, htr_engine: Any | None = None) -> tuple[str, str]:
    """Extract readable text from PDF, DOCX, TXT, or image file.

    Returns (extracted_text, extraction_method).
    """
    suffix = path.suffix.lower()

    if suffix == ".txt":
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
            try:
                return raw.decode(encoding).strip(), "text_file"
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="ignore").strip(), "text_file"

    if suffix == ".docx":
        return _extract_docx_text(path), "docx_xml"

    if suffix == ".pdf":
        parts: list[str] = []
        with fitz.open(path) as pdf:
            for page in pdf:
                text = (page.get_text("text") or "").strip()
                if text:
                    parts.append(text)
            combined = "\n".join(parts).strip()
            if len(re.sub(r"\s+", "", combined)) >= 15:
                return combined, "pdf_text"
            if htr_engine is not None:
                ocr_parts: list[str] = []
                for page in pdf:
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
                    result = htr_engine.recognize_page(image)
                    page_text = str(result.get("text") or "").strip()
                    if page_text:
                        ocr_parts.append(page_text)
                return "\n".join(ocr_parts).strip(), "pdf_htr"
        return combined, "pdf_text"

    if suffix in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}:
        if htr_engine is None:
            return "", "image_no_htr"
        result = htr_engine.recognize_page(path)
        return str(result.get("text") or "").strip(), "image_htr"

    return "", "unsupported"


def _extract_docx_text(path: Path) -> str:
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines: list[str] = []
    with zipfile.ZipFile(path) as archive:
        xml_bytes = archive.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    body = root.find("w:body", ns)
    if body is None:
        return ""
    for child in body:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            text = "".join(node.text or "" for node in child.findall(".//w:t", ns)).strip()
            if text:
                lines.append(text)
        elif tag == "tbl":
            for row in child.findall(".//w:tr", ns):
                cells = []
                for cell in row.findall("./w:tc", ns):
                    cell_text = " ".join(
                        "".join(t.text or "" for t in p.findall(".//w:t", ns)).strip()
                        for p in cell.findall(".//w:p", ns)
                    ).strip()
                    if cell_text:
                        cells.append(cell_text)
                if cells:
                    lines.append(" : ".join(cells))
    return "\n".join(lines).strip()


def _clean_block_lines(lines: list[str]) -> list[str]:
    """Remove dotted writing-space lines and trailing exam footers."""
    cleaned: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if _DOTTED_LINE_RE.match(stripped):
            continue
        if _FOOTER_STOP_RE.match(stripped):
            break
        cleaned.append(stripped)
    return cleaned


def split_numbered_blocks(text: str) -> dict[int, str]:
    """Split text into {question_number: block_text}.

    Uses a two-tier strategy so sub-points like '1)', '2)', '3)' inside
    'السؤال الأول' or 'إجابة السؤال الأول' stay grouped under their parent question.
    """
    normalized = normalize_digits(text or "")
    raw_lines = [line.rstrip() for line in normalized.splitlines()]

    # Tier 1: Detect explicit major question headings first
    major_matches: list[tuple[int, int, str]] = []
    for idx, line in enumerate(raw_lines):
        stripped = line.strip()
        if not stripped:
            continue
        match = _MAJOR_QUESTION_RE.match(stripped)
        if match:
            if match.group(1):
                num = _ORDINAL_MAP.get(match.group(1).strip(), 0)
            else:
                num = int(match.group(2))
            if 1 <= num <= 200:
                major_matches.append((idx, num, (match.group(3) or "").strip()))

    if major_matches:
        blocks: dict[int, list[str]] = {}
        current_num: int | None = None
        major_line_map = {idx: (num, rest) for idx, num, rest in major_matches}
        for idx, line in enumerate(raw_lines):
            stripped = line.strip()
            if not stripped:
                continue
            if idx in major_line_map:
                num, rest = major_line_map[idx]
                current_num = num
                blocks.setdefault(current_num, [])
                if rest:
                    blocks[current_num].append(rest)
                continue
            if current_num is not None:
                if _FOOTER_STOP_RE.match(stripped):
                    current_num = None
                    continue
                if not _DOTTED_LINE_RE.match(stripped):
                    blocks[current_num].append(stripped)
        return {
            num: "\n".join(_clean_block_lines(lines)).strip()
            for num, lines in sorted(blocks.items())
            if _clean_block_lines(lines)
        }

    # Tier 2: Fall back to plain numbered items (1., 1-, 1), (1))
    blocks = {}
    current_num = None
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or _DOTTED_LINE_RE.match(stripped):
            continue
        if _FOOTER_STOP_RE.match(stripped):
            break
        match = _NUMBERED_QUESTION_RE.match(stripped)
        if match:
            num = int(match.group(1))
            if 1 <= num <= 200:
                current_num = num
                rest = (match.group(2) or "").strip()
                blocks.setdefault(current_num, [])
                if rest:
                    blocks[current_num].append(rest)
                continue
        if current_num is not None:
            blocks[current_num].append(stripped)

    return {
        num: "\n".join(_clean_block_lines(lines)).strip()
        for num, lines in sorted(blocks.items())
        if _clean_block_lines(lines)
    }


def _parse_single_question_block(block: str) -> dict[str, Any]:
    """Extract question text, marks, choices, and optional inline answer from a block."""
    inline_answer: str | None = None
    body = block
    ans_match = _INLINE_ANSWER_RE.search(block)
    if ans_match:
        inline_answer = ans_match.group(1).strip()
        body = block[: ans_match.start()].strip()

    marks: float | None = None
    marks_match = _MARKS_RE.search(body)
    if marks_match:
        try:
            candidate = float(marks_match.group(1))
            if 0 < candidate <= 1000:
                marks = candidate
                body = (body[: marks_match.start()] + " " + body[marks_match.end():]).strip()
        except ValueError:
            pass

    lines = _clean_block_lines(body.splitlines())
    question_lines: list[str] = []
    choices: list[dict[str, Any]] = []

    for line in lines:
        choice_match = _CHOICE_RE.match(line)
        if choice_match:
            raw_label = choice_match.group(1).strip()
            choice_text = choice_match.group(2).strip()
            label = _ARABIC_CHOICE_TO_LATIN.get(raw_label.lower(), raw_label.upper())
            if not any(c["choice_label"] == label for c in choices):
                choices.append({
                    "choice_label": label,
                    "choice_text": choice_text,
                    "is_correct": False,
                    "sort_order": len(choices) + 1,
                })
        else:
            question_lines.append(line)

    return {
        "question_text": "\n".join(question_lines).strip(),
        "marks": marks,
        "choices": choices,
        "inline_answer": inline_answer,
    }


def _build_rubric_criteria(answer_text: str, max_marks: float) -> list[dict[str, Any]]:
    """Split a structured essay model answer into sub-criteria when numbered sections exist."""
    lines = [line.strip() for line in (answer_text or "").splitlines() if line.strip()]
    sections: list[tuple[str, list[str]]] = []
    current_title: str | None = None
    current_lines: list[str] = []

    for line in lines:
        sub_match = _SUBITEM_RE.match(line)
        if sub_match:
            if current_title is not None and current_lines:
                sections.append((current_title, current_lines))
            heading = sub_match.group(2).strip()
            current_title = heading[:180]
            current_lines = [heading]
        elif current_title is not None:
            current_lines.append(line)

    if current_title is not None and current_lines:
        sections.append((current_title, current_lines))

    if len(sections) >= 2:
        count = len(sections)
        per = round(float(max_marks) / count, 2)
        allocated = 0.0
        criteria: list[dict[str, Any]] = []
        for idx, (title, body_lines) in enumerate(sections):
            marks = round(max(0.0, float(max_marks) - allocated), 2) if idx == count - 1 else per
            allocated += marks
            criteria.append({
                "criterion_title": title[:180],
                "criterion_description": " ".join(body_lines)[:3900],
                "allocated_marks": marks,
                "sort_order": idx + 1,
            })
        return criteria

    return [
        {
            "criterion_title": "تطابق الإجابة مع النموذج",
            "criterion_description": (answer_text or "")[:3900],
            "allocated_marks": float(max_marks),
            "sort_order": 1,
        }
    ]


def _match_choice_index(answer_text: str, choices: list[dict[str, Any]]) -> int | None:
    if not answer_text or not choices:
        return None
    cleaned = answer_text.strip()
    cleaned = re.sub(r"^(?:الإجابة|الاجابة|الجواب|الحل|answer)\s*[:\-]\s*", "", cleaned, flags=re.IGNORECASE).strip()
    letter_match = re.match(r"^[\(\[]?\s*([أإآابجدهوA-Fa-f])\s*[\)\.\-\]:]?(?:\s|$)", cleaned)
    if letter_match:
        target = _ARABIC_CHOICE_TO_LATIN.get(letter_match.group(1).lower(), letter_match.group(1).upper())
        for idx, choice in enumerate(choices):
            if choice["choice_label"].upper() == target:
                return idx
    norm_answer = normalize_simple(cleaned)
    for idx, choice in enumerate(choices):
        norm_choice = normalize_simple(choice["choice_text"])
        if norm_choice and (norm_answer == norm_choice or norm_choice in norm_answer or norm_answer in norm_choice):
            return idx
    return None


def _detect_true_false(text: str) -> bool | None:
    norm = normalize_simple(text)
    if not norm:
        return None
    # Only treat short responses (<= 3 words) as True/False keys
    words = norm.split(" ")
    if len(words) > 3:
        return None
    if norm in _TRUE_TOKENS or words[0] in _TRUE_TOKENS:
        return True
    if norm in _FALSE_TOKENS or words[0] in _FALSE_TOKENS:
        return False
    return None


def _rebalance_rubrics(question: dict[str, Any]) -> None:
    criteria = question.get("rubric_criteria") or []
    if not criteria:
        return
    total = float(question["max_marks"])
    count = len(criteria)
    per = round(total / count, 2)
    allocated = 0.0
    for idx, item in enumerate(criteria):
        if idx == count - 1:
            item["allocated_marks"] = round(max(0.0, total - allocated), 2)
        else:
            item["allocated_marks"] = per
            allocated += per


def _distribute_marks(questions: list[dict[str, Any]], total_marks: float) -> None:
    """Ensure question max_marks are positive and do not exceed total_marks."""
    if not questions:
        return
    explicit_sum = sum(q["max_marks"] for q in questions if q.get("max_marks") is not None)
    missing = [q for q in questions if q.get("max_marks") is None]

    if missing:
        remaining = max(0.0, float(total_marks) - explicit_sum)
        if remaining <= 0:
            per = round(float(total_marks) / len(questions), 2)
            allocated = 0.0
            for idx, q in enumerate(questions):
                if idx == len(questions) - 1:
                    q["max_marks"] = round(max(0.25, float(total_marks) - allocated), 2)
                else:
                    q["max_marks"] = max(0.25, per)
                    allocated += q["max_marks"]
        else:
            per = round(remaining / len(missing), 2)
            allocated = 0.0
            for idx, q in enumerate(missing):
                if idx == len(missing) - 1:
                    q["max_marks"] = round(max(0.25, remaining - allocated), 2)
                else:
                    q["max_marks"] = max(0.25, per)
                    allocated += q["max_marks"]
    elif explicit_sum > float(total_marks) + 1e-6:
        scale = float(total_marks) / explicit_sum
        allocated = 0.0
        for idx, q in enumerate(questions):
            if idx == len(questions) - 1:
                q["max_marks"] = round(max(0.25, float(total_marks) - allocated), 2)
            else:
                q["max_marks"] = round(max(0.25, q["max_marks"] * scale), 2)
                allocated += q["max_marks"]

    for q in questions:
        _rebalance_rubrics(q)


def build_questions_from_documents(
    *,
    exam_text: str,
    model_text: str,
    total_marks: float = 100.0,
    start_question_number: int = 1,
) -> list[dict[str, Any]]:
    """Combine extracted exam paper text and model answer text into QuestionCreate payloads."""
    exam_blocks = split_numbered_blocks(exam_text)
    model_blocks = split_numbered_blocks(model_text)

    all_numbers = sorted(set(exam_blocks) | set(model_blocks))

    if not all_numbers:
        fallback_exam = _clean_block_lines((exam_text or "").splitlines())
        fallback_model = _clean_block_lines((model_text or "").splitlines())
        count = max(len(fallback_exam), len(fallback_model))
        if count == 0:
            return []
        for idx in range(min(count, 50)):
            num = start_question_number + idx
            if idx < len(fallback_exam):
                exam_blocks[num] = fallback_exam[idx]
            if idx < len(fallback_model):
                model_blocks[num] = fallback_model[idx]
        all_numbers = sorted(set(exam_blocks) | set(model_blocks))

    questions: list[dict[str, Any]] = []
    for num in all_numbers:
        exam_block = exam_blocks.get(num, "")
        model_block = model_blocks.get(num, "")

        parsed_exam = _parse_single_question_block(exam_block) if exam_block else {
            "question_text": "",
            "marks": None,
            "choices": [],
            "inline_answer": None,
        }
        parsed_model = _parse_single_question_block(model_block) if model_block else {
            "question_text": "",
            "marks": None,
            "choices": [],
            "inline_answer": None,
        }

        q_text = parsed_exam["question_text"] or (
            parsed_model["question_text"].splitlines()[0]
            if parsed_model["inline_answer"] and parsed_model["question_text"]
            else f"السؤال {num}"
        )
        answer_raw = (
            parsed_model["inline_answer"]
            or parsed_model["question_text"]
            or parsed_exam["inline_answer"]
            or ""
        ).strip()
        marks = parsed_exam["marks"] or parsed_model["marks"]
        choices = parsed_exam["choices"] or parsed_model["choices"]

        # 1) Multiple Choice if choices are present
        if len(choices) >= 2:
            correct_idx = _match_choice_index(answer_raw, choices)
            if correct_idx is None:
                correct_idx = 0
            for idx, choice in enumerate(choices):
                choice["is_correct"] = idx == correct_idx
            questions.append({
                "question_number": num,
                "question_type": "MULTIPLE_CHOICE",
                "question_text": q_text[:9500],
                "model_answer": None,
                "max_marks": marks,
                "choices": choices,
                "accepted_answers": [],
                "rubric_criteria": [],
            })
            continue

        # 2) True/False if model answer is a short True/False token
        tf_value = _detect_true_false(answer_raw)
        if tf_value is not None:
            questions.append({
                "question_number": num,
                "question_type": "TRUE_FALSE",
                "question_text": q_text[:9500],
                "model_answer": None,
                "max_marks": marks,
                "choices": [
                    {"choice_label": "أ", "choice_text": "صح", "is_correct": tf_value is True, "sort_order": 1},
                    {"choice_label": "ب", "choice_text": "خطأ", "is_correct": tf_value is False, "sort_order": 2},
                ],
                "accepted_answers": [],
                "rubric_criteria": [],
            })
            continue

        # 3) Single letter choice answer from model answer when no choices list was parsed
        letter_only = re.match(r"^[\(\[]?\s*([أإآابجدهوA-Fa-f])\s*[\)\.\-\]:]?$", answer_raw)
        if letter_only:
            target = _ARABIC_CHOICE_TO_LATIN.get(letter_only.group(1).lower(), letter_only.group(1).upper())
            default_labels = [("A", "الخيار أ"), ("B", "الخيار ب"), ("C", "الخيار ج"), ("D", "الخيار د")]
            if target not in {lbl for lbl, _ in default_labels}:
                default_labels.append((target, f"الخيار {target}"))
            questions.append({
                "question_number": num,
                "question_type": "MULTIPLE_CHOICE",
                "question_text": q_text[:9500],
                "model_answer": None,
                "max_marks": marks,
                "choices": [
                    {"choice_label": lbl, "choice_text": txt, "is_correct": lbl == target, "sort_order": idx + 1}
                    for idx, (lbl, txt) in enumerate(default_labels)
                ],
                "accepted_answers": [],
                "rubric_criteria": [],
            })
            continue

        # 4) Fill-in-the-blank (only when answer is short AND blank cue is inside the question)
        word_count = len(answer_raw.split()) if answer_raw else 0
        has_blank_cue = ("___" in q_text or "أكمل" in q_text or "اكمل" in q_text or "املأ الفراغ" in q_text)
        if has_blank_cue and 1 <= word_count <= 8:
            variants = [v.strip() for v in re.split(r"\s*(?:/|\||؛)\s*", answer_raw) if v.strip()]
            questions.append({
                "question_number": num,
                "question_type": "FILL_BLANK",
                "question_text": q_text[:9500],
                "model_answer": answer_raw[:9500],
                "max_marks": marks,
                "choices": [],
                "accepted_answers": [
                    {"answer_text": v[:1900], "case_sensitive": False, "normalize_arabic": True, "sort_order": i + 1}
                    for i, v in enumerate(dict.fromkeys(variants))
                ],
                "rubric_criteria": [],
            })
            continue

        # 5) Short answer (<= 5 words) vs Essay (with multi-section rubric extraction)
        effective_answer = (answer_raw or q_text)[:9500]
        if 1 <= word_count <= 5:
            variants = [v.strip() for v in re.split(r"\s*(?:/|\||؛)\s*", effective_answer) if v.strip()]
            questions.append({
                "question_number": num,
                "question_type": "SHORT_ANSWER",
                "question_text": q_text[:9500],
                "model_answer": effective_answer,
                "max_marks": marks,
                "choices": [],
                "accepted_answers": [
                    {"answer_text": v[:1900], "case_sensitive": False, "normalize_arabic": True, "sort_order": i + 1}
                    for i, v in enumerate(dict.fromkeys(variants))
                ],
                "rubric_criteria": [],
            })
        else:
            questions.append({
                "question_number": num,
                "question_type": "ESSAY",
                "question_text": q_text[:9500],
                "model_answer": effective_answer,
                "max_marks": marks,
                "choices": [],
                "accepted_answers": [],
                "rubric_criteria": _build_rubric_criteria(effective_answer, marks or 1.0),
            })

    _distribute_marks(questions, total_marks)
    return questions
