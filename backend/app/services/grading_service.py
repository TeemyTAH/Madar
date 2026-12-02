from __future__ import annotations

import json
import logging
import re
import unicodedata
from typing import Any

from backend.app.database.database_manager import DatabaseManager
from backend.app.services.processing_runs import ProcessingRunTracker, refresh_answer_sheet_status
from backend.app.services.rubric_evaluator import KeywordEvidenceEvaluator, RubricEvaluator

logger = logging.getLogger(__name__)


class GradingServiceError(RuntimeError):
    pass


class GradingNotFoundError(GradingServiceError):
    pass


class GradingConflictError(GradingServiceError):
    pass


class GradingConfigurationError(GradingServiceError):
    pass


class GradingProcessingError(GradingServiceError):
    pass


def normalize_answer_text(text: str, normalize_arabic: bool = True, case_sensitive: bool = False) -> str:
    value = unicodedata.normalize("NFC", str(text or "")).strip()
    value = re.sub(r"\s+", " ", value)
    if normalize_arabic:
        value = re.sub(r"[\u064B-\u065F\u0670\u06D6-\u06ED]", "", value).replace("ـ", "")
        value = value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي"}))
    return value if case_sensitive else value.casefold()


class GradingService:
    """Deterministic objective grading plus a conservative rubric evidence baseline.

    No semantic-language model is bundled/configured in this package. Free-response
    suggestions are therefore explicitly heuristic and ALWAYS require teacher review.
    This service never writes AdjustedScore or ApprovedScore.
    """

    MODEL_NAME = "Madar-Grading-Rules"
    MODEL_VERSION = "1.0.0"

    def __init__(self, manager: DatabaseManager, rubric_evaluator: RubricEvaluator | None = None) -> None:
        self.manager = manager
        self.runs = ProcessingRunTracker(manager)
        self.rubric_evaluator = rubric_evaluator or KeywordEvidenceEvaluator()

    def _load_answer(self, answer_id: int) -> tuple[Any, list[Any], list[Any], list[Any]]:
        with self.manager.connection() as conn:
            answer = conn.execute(
                """
                SELECT QA.*, Q.QuestionNumber, Q.QuestionType, Q.QuestionText,
                       Q.ModelAnswer, Q.MaxMarks, S.ProcessingStatus
                FROM QuestionAnswers QA
                JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                JOIN AnswerSheets S ON S.AnswerSheetId=QA.AnswerSheetId
                WHERE QA.AnswerId=?
                """,
                (answer_id,),
            ).fetchone()
            if answer is None:
                return None, [], [], []
            choices = conn.execute(
                "SELECT ChoiceId, ChoiceLabel, ChoiceText, IsCorrect FROM QuestionChoices WHERE QuestionId=? ORDER BY SortOrder",
                (answer["QuestionId"],),
            ).fetchall()
            accepted = conn.execute(
                "SELECT AnswerText, CaseSensitive, NormalizeArabic FROM AcceptedAnswers WHERE QuestionId=? ORDER BY SortOrder",
                (answer["QuestionId"],),
            ).fetchall()
            criteria = conn.execute(
                "SELECT CriterionId, CriterionTitle, CriterionDescription, AllocatedMarks, SortOrder FROM RubricCriteria WHERE QuestionId=? ORDER BY SortOrder",
                (answer["QuestionId"],),
            ).fetchall()
        return answer, list(choices), list(accepted), list(criteria)

    def _create_run(self, answer, stage: str, model_name: str | None = None, model_version: str | None = None) -> tuple[int, float]:
        run_id = self.runs.create(
            answer_sheet_id=int(answer["AnswerSheetId"]),
            answer_id=int(answer["AnswerId"]),
            stage=stage,
            model_name=model_name or self.MODEL_NAME,
            model_version=model_version or self.MODEL_VERSION,
        )
        return run_id, self.runs.start(run_id)

    def evaluate(self, answer_id: int) -> dict[str, Any]:
        answer, choices, accepted, criteria = self._load_answer(answer_id)
        if answer is None:
            raise GradingNotFoundError(f"Answer {answer_id} was not found")
        if answer["IsApproved"]:
            raise GradingConflictError("This answer already has a final approved score; new AI evaluation is blocked")

        question_type = answer["QuestionType"]
        if question_type in {"MULTIPLE_CHOICE", "TRUE_FALSE"}:
            return self._evaluate_choice(answer, choices)
        if question_type == "FILL_BLANK":
            return self._evaluate_accepted_text(answer, accepted)
        if question_type == "SHORT_ANSWER" and accepted:
            return self._evaluate_accepted_text(answer, accepted)
        return self._evaluate_rubric(answer, criteria)

    def _persist_deterministic(
        self,
        answer,
        *,
        score: float,
        explanation: str,
        method: str,
        needs_review: bool = False,
    ) -> dict[str, Any]:
        run_id, started = self._create_run(answer, "SEMANTIC_EVALUATION", model_name=method)
        result = {
            "answer_id": int(answer["AnswerId"]),
            "question_number": int(answer["QuestionNumber"]),
            "question_type": answer["QuestionType"],
            "suggested_score": round(float(score), 2),
            "max_marks": float(answer["MaxMarks"]),
            "evaluation_confidence": None if needs_review else 100.0,
            "needs_grading_review": bool(needs_review),
            "status": "REQUIRES_REVIEW" if needs_review else "SUCCEEDED",
            "method": method,
            "explanation": explanation,
            "final_approval": "NOT_APPROVED",
        }
        try:
            with self.manager.connection() as conn:
                cursor = conn.execute(
                    """
                    UPDATE QuestionAnswers
                    SET SuggestedScore=?, SuggestedJustification=?, EvaluationConfidence=?,
                        NeedsGradingReview=?, UpdatedAt=CURRENT_TIMESTAMP
                    WHERE AnswerId=? AND IsApproved=0
                    """,
                    (round(float(score), 2), explanation, None if needs_review else 100, int(needs_review), answer["AnswerId"]),
                )
                if cursor.rowcount != 1:
                    raise GradingConflictError("The answer was approved while grading was running")
                conn.execute(
                    """
                    INSERT INTO AuditLogs(EntityName, EntityId, ActionType, NewValue, Details)
                    VALUES ('QuestionAnswers', ?, 'DETERMINISTIC_SCORE_SUGGESTED', ?, ?)
                    """,
                    (str(answer["AnswerId"]), str(round(float(score), 2)), json.dumps(result, ensure_ascii=False)),
                )
            self.runs.finish(
                run_id, started,
                status="REQUIRES_REVIEW" if needs_review else "SUCCEEDED",
                output=result,
            )
            result["answer_sheet_status"] = refresh_answer_sheet_status(
                self.manager, int(answer["AnswerSheetId"])
            )
        except Exception as exc:
            self.runs.fail_if_running(run_id, started, exc)
            raise
        return {**result, "processing_run_id": run_id}

    def _evaluate_choice(self, answer, choices: list[Any]) -> dict[str, Any]:
        correct = [choice for choice in choices if int(choice["IsCorrect"]) == 1]
        if len(correct) != 1:
            raise GradingConfigurationError(
                "Published objective question must contain exactly one correct choice"
            )
        if answer["QuestionType"] == "TRUE_FALSE" and len(choices) != 2:
            raise GradingConfigurationError("TRUE_FALSE question must contain exactly two choices")
        if answer["QuestionType"] == "MULTIPLE_CHOICE" and len(choices) < 2:
            raise GradingConfigurationError("MULTIPLE_CHOICE question must contain at least two choices")
        selected_id = answer["SelectedChoiceId"]
        if selected_id is not None and not any(int(c["ChoiceId"]) == int(selected_id) for c in choices):
            raise GradingConfigurationError("Selected choice does not belong to this question")
        is_correct = selected_id is not None and int(selected_id) == int(correct[0]["ChoiceId"])
        score = float(answer["MaxMarks"]) if is_correct else 0.0
        explanation = "الإجابة المحددة صحيحة." if is_correct else (
            "لم تُسجّل إجابة محددة." if selected_id is None else "الإجابة المحددة لا تطابق الخيار الصحيح."
        )
        return self._persist_deterministic(
            answer, score=score, explanation=explanation,
            method="deterministic-choice-v1",
            needs_review=bool(answer["NeedsOcrReview"]),
        )

    def _evaluate_accepted_text(self, answer, accepted: list[Any]) -> dict[str, Any]:
        if not accepted:
            raise GradingConfigurationError("No accepted answer variants are configured for this question")
        submitted = answer["EditedText"] if answer["EditedText"] is not None else answer["ExtractedText"]
        submitted = str(submitted or "").strip()
        matched = False
        matched_variant = None
        if submitted:
            for variant in accepted:
                expected = str(variant["AnswerText"])
                actual_norm = normalize_answer_text(
                    submitted,
                    normalize_arabic=bool(variant["NormalizeArabic"]),
                    case_sensitive=bool(variant["CaseSensitive"]),
                )
                expected_norm = normalize_answer_text(
                    expected,
                    normalize_arabic=bool(variant["NormalizeArabic"]),
                    case_sensitive=bool(variant["CaseSensitive"]),
                )
                if actual_norm == expected_norm:
                    matched = True
                    matched_variant = expected
                    break
        score = float(answer["MaxMarks"]) if matched else 0.0
        explanation = (
            f"تمت مطابقة الإجابة مع إجابة مقبولة: {matched_variant}." if matched
            else "لم تتطابق الإجابة مع أي صيغة مقبولة مسجلة؛ يلزم التحقق من الإجابة إذا كانت صياغتها صحيحة بمعنى مختلف."
        )
        return self._persist_deterministic(
            answer,
            score=score,
            explanation=explanation,
            method="deterministic-accepted-answer-v1",
            needs_review=(not matched) or bool(answer["NeedsOcrReview"]),
        )

    def _evaluate_rubric(self, answer, criteria: list[Any]) -> dict[str, Any]:
        semantic_run, semantic_started = self._create_run(
            answer, "SEMANTIC_EVALUATION", model_name="semantic-model-not-configured", model_version="none"
        )
        rubric_run = None
        rubric_started = None
        try:
            submitted = answer["EditedText"] if answer["EditedText"] is not None else answer["ExtractedText"]
            submitted = str(submitted or "").strip()
            max_marks = float(answer["MaxMarks"])
            rubric_total = sum(float(c["AllocatedMarks"]) for c in criteria)
            reasons: list[str] = []
            if not submitted:
                reasons.append("لا يوجد نص إجابة صالح للتقييم.")
            if not criteria:
                reasons.append("لا توجد معايير Rubric مرتبطة بالسؤال.")
            if criteria and not math_isclose(rubric_total, max_marks):
                reasons.append("مجموع درجات المعايير لا يساوي الدرجة الكلية للسؤال.")
            if criteria and any(not str(c["CriterionDescription"] or "").strip() for c in criteria):
                reasons.append("يجب إضافة وصف واضح قابل للتقييم لكل معيار Rubric.")

            semantic_output = {
                "answer_id": int(answer["AnswerId"]),
                "status": "REQUIRES_REVIEW",
                "semantic_model_configured": False,
                "message": "لا يوجد نموذج دلالي Semantic Model مهيأ في هذه النسخة؛ لن ندّعي فهماً دلالياً غير موجود.",
            }
            self.runs.finish(
                semantic_run, semantic_started, status="REQUIRES_REVIEW", output=semantic_output
            )

            rubric_run, rubric_started = self._create_run(
                answer, "RUBRIC", model_name=self.rubric_evaluator.model_name,
                model_version=self.rubric_evaluator.model_version
            )
            if reasons:
                result = {
                    "answer_id": int(answer["AnswerId"]),
                    "question_number": int(answer["QuestionNumber"]),
                    "question_type": answer["QuestionType"],
                    "suggested_score": None,
                    "max_marks": max_marks,
                    "evaluation_confidence": None,
                    "needs_grading_review": True,
                    "status": "REQUIRES_REVIEW",
                    "review_reasons": reasons,
                    "semantic_model_configured": False,
                    "final_approval": "NOT_APPROVED",
                }
                with self.manager.connection() as conn:
                    cursor = conn.execute(
                        "UPDATE QuestionAnswers SET SuggestedScore=NULL, SuggestedJustification=?, EvaluationConfidence=NULL, NeedsGradingReview=1, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=? AND IsApproved=0",
                        (" ".join(reasons), answer["AnswerId"]),
                    )
                    if cursor.rowcount != 1:
                        raise GradingConflictError("The answer was approved while grading was running")
                self.runs.finish(rubric_run, rubric_started, status="REQUIRES_REVIEW", output=result)
                result["answer_sheet_status"] = refresh_answer_sheet_status(
                    self.manager, int(answer["AnswerSheetId"])
                )
                return {**result, "semantic_processing_run_id": semantic_run, "rubric_processing_run_id": rubric_run}

            suggestions = self.rubric_evaluator.evaluate(submitted, criteria)
            if len(suggestions) != len(criteria):
                reasons.append("معيار واحد على الأقل لا يحتوي مفردات دليل كافية في وصفه.")

            if reasons or len(suggestions) != len(criteria):
                result = {
                    "answer_id": int(answer["AnswerId"]),
                    "question_number": int(answer["QuestionNumber"]),
                    "suggested_score": None,
                    "max_marks": max_marks,
                    "evaluation_confidence": None,
                    "needs_grading_review": True,
                    "status": "REQUIRES_REVIEW",
                    "review_reasons": reasons or ["تعذر استخراج مفردات تقييم كافية من معيار واحد على الأقل."],
                    "semantic_model_configured": False,
                    "final_approval": "NOT_APPROVED",
                }
                with self.manager.connection() as conn:
                    cursor = conn.execute(
                        "UPDATE QuestionAnswers SET SuggestedScore=NULL, SuggestedJustification=?, EvaluationConfidence=NULL, NeedsGradingReview=1, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=? AND IsApproved=0",
                        (" ".join(result["review_reasons"]), answer["AnswerId"]),
                    )
                    if cursor.rowcount != 1:
                        raise GradingConflictError("The answer was approved while grading was running")
                self.runs.finish(rubric_run, rubric_started, status="REQUIRES_REVIEW", output=result)
                result["answer_sheet_status"] = refresh_answer_sheet_status(
                    self.manager, int(answer["AnswerSheetId"])
                )
                return {**result, "semantic_processing_run_id": semantic_run, "rubric_processing_run_id": rubric_run}

            suggested_score = round(sum(item.awarded_marks for item in suggestions), 2)
            if suggested_score > max_marks + 1e-6:
                raise GradingConfigurationError("Rubric suggestion exceeds the question maximum marks")
            result = {
                "answer_id": int(answer["AnswerId"]),
                "question_number": int(answer["QuestionNumber"]),
                "question_type": answer["QuestionType"],
                "suggested_score": suggested_score,
                "max_marks": max_marks,
                "evaluation_confidence": None,
                "needs_grading_review": True,
                "status": "REQUIRES_REVIEW",
                "method": self.rubric_evaluator.model_name,
                "evaluator_version": self.rubric_evaluator.model_version,
                "semantic_model_configured": bool(self.rubric_evaluator.semantic_model_configured),
                "review_reasons": [
                    "الدرجة اقتراح أولي قائم على تطابق مفردات وصف المعايير فقط.",
                    "لا يوجد نموذج دلالي مدرّب أو مهيأ لفهم إعادة الصياغة والمرادفات.",
                    "يجب على المعلم مراجعة الإجابة والصورة قبل اعتماد الدرجة.",
                ],
                "criteria": [
                    {
                        "criterion_id": item.criterion_id,
                        "title": item.title,
                        "allocated_marks": item.allocated_marks,
                        "awarded_marks": item.awarded_marks,
                        "matched_terms": list(item.matched_terms),
                        "required_terms": list(item.required_terms),
                        "coverage": round(item.coverage, 4),
                        "explanation": item.explanation,
                    }
                    for item in suggestions
                ],
                "final_approval": "NOT_APPROVED",
            }
            with self.manager.connection() as conn:
                conn.execute(
                    "UPDATE AnswerCriterionEvaluations SET IsCurrent=0, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=? AND IsCurrent=1",
                    (answer["AnswerId"],),
                )
                for item in suggestions:
                    conn.execute(
                        """
                        INSERT INTO AnswerCriterionEvaluations (
                            AnswerId, CriterionId, ProcessingRunId, EvaluationMethod,
                            AwardedMarks, EvidenceText, Explanation, Confidence, IsCurrent
                        ) VALUES (?, ?, ?, 'AUTOMATIC', ?, ?, ?, NULL, 1)
                        """,
                        (
                            answer["AnswerId"], item.criterion_id, rubric_run,
                            item.awarded_marks, "، ".join(item.matched_terms), item.explanation,
                        ),
                    )
                cursor = conn.execute(
                    """
                    UPDATE QuestionAnswers
                    SET SuggestedScore=?, SuggestedJustification=?, EvaluationConfidence=NULL,
                        NeedsGradingReview=1, UpdatedAt=CURRENT_TIMESTAMP
                    WHERE AnswerId=? AND IsApproved=0
                    """,
                    (suggested_score, " ".join(result["review_reasons"]), answer["AnswerId"]),
                )
                if cursor.rowcount != 1:
                    raise GradingConflictError("The answer was approved while grading was running")
                conn.execute(
                    """
                    INSERT INTO AuditLogs(EntityName, EntityId, ActionType, NewValue, Details)
                    VALUES ('QuestionAnswers', ?, 'HEURISTIC_RUBRIC_SUGGESTED', ?, ?)
                    """,
                    (str(answer["AnswerId"]), str(suggested_score), json.dumps(result, ensure_ascii=False)),
                )
            self.runs.finish(rubric_run, rubric_started, status="REQUIRES_REVIEW", output=result)
            result["answer_sheet_status"] = refresh_answer_sheet_status(
                self.manager, int(answer["AnswerSheetId"])
            )
            return {**result, "semantic_processing_run_id": semantic_run, "rubric_processing_run_id": rubric_run}
        except Exception as exc:
            if rubric_run is not None and rubric_started is not None:
                self.runs.fail_if_running(rubric_run, rubric_started, exc)
            self.runs.fail_if_running(semantic_run, semantic_started, exc)
            raise

    @staticmethod
    def _match_extracted_choice(text: str, choices: list[Any]) -> int | None:
        from backend.app.services.document_parser import _detect_true_false, _match_choice_index

        if not text or not choices:
            return None
        formatted = [
            {
                "choice_id": int(c["ChoiceId"]),
                "choice_label": str(c["ChoiceLabel"]),
                "choice_text": str(c["ChoiceText"]),
            }
            for c in choices
        ]
        idx = _match_choice_index(text, formatted)
        if idx is not None:
            return formatted[idx]["choice_id"]
        tf_val = _detect_true_false(text)
        if tf_val is not None and len(formatted) == 2:
            for item in formatted:
                choice_tf = _detect_true_false(item["choice_text"])
                if choice_tf is tf_val:
                    return item["choice_id"]
        # Token-overlap fallback for OCR-noisy choice text
        from backend.app.services.document_parser import normalize_simple
        norm_tokens = set(normalize_simple(text).split())
        if norm_tokens:
            best_id = None
            best_overlap = 0.0
            for item in formatted:
                c_tokens = set(normalize_simple(item["choice_text"]).split())
                if not c_tokens:
                    continue
                overlap = len(norm_tokens & c_tokens) / len(c_tokens)
                if overlap >= 0.5 and overlap > best_overlap:
                    best_overlap = overlap
                    best_id = item["choice_id"]
            if best_id is not None:
                return best_id
        return None

    def _populate_answers_from_pages(
        self,
        answer_sheet_id: int,
        htr_service: Any | None,
        *,
        force_ocr: bool = False,
    ) -> dict[str, Any]:
        """Run HTR on linked regions or full uploaded pages and map answers to exam questions."""
        from backend.app.services.document_parser import split_numbered_blocks

        with self.manager.connection() as conn:
            pages = conn.execute(
                "SELECT PageId, PageNumber FROM AnswerPages WHERE AnswerSheetId=? ORDER BY PageNumber, PageId",
                (answer_sheet_id,),
            ).fetchall()
            answers = conn.execute(
                """SELECT QA.AnswerId, QA.QuestionId, QA.SelectedChoiceId, QA.ExtractedText, QA.EditedText,
                          QA.IsEmptyAnswer, QA.IsApproved, Q.QuestionNumber, Q.QuestionType
                   FROM QuestionAnswers QA
                   JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                   WHERE QA.AnswerSheetId=?
                   ORDER BY Q.QuestionNumber""",
                (answer_sheet_id,),
            ).fetchall()
            region_counts = {
                int(row["AnswerId"]): int(row["Cnt"])
                for row in conn.execute(
                    """SELECT AnswerId, COUNT(*) AS Cnt FROM QuestionAnswerPages
                       WHERE AnswerId IN (SELECT AnswerId FROM QuestionAnswers WHERE AnswerSheetId=?)
                       GROUP BY AnswerId""",
                    (answer_sheet_id,),
                ).fetchall()
            }

        if not pages or not answers:
            return {"pages_scanned": 0, "ocr_text": "", "ocr_errors": []}
        if htr_service is None:
            raise GradingProcessingError(
                "تعذر بدء OCR رغم وجود صور إجابات؛ لم يتم احتساب درجات لهذه الورقة."
            )

        ocr_errors: list[str] = []
        unmapped_needing_ocr: list[Any] = []

        # Step 1: Answers that already have explicit manual regions -> use recognize_answer
        for ans in answers:
            if int(ans["IsApproved"]):
                continue
            ans_id = int(ans["AnswerId"])
            has_response = (
                ans["SelectedChoiceId"] is not None
                or (ans["EditedText"] is not None and str(ans["EditedText"]).strip() != "")
                or (ans["ExtractedText"] is not None and str(ans["ExtractedText"]).strip() != "")
                or int(ans["IsEmptyAnswer"]) == 1
            )
            if region_counts.get(ans_id, 0) > 0:
                if force_ocr or not has_response:
                    try:
                        res = htr_service.recognize_answer(ans_id)
                        if not str(res.get("text") or "").strip():
                            ocr_errors.append(
                                f"س{ans['QuestionNumber']}: لم يتمكن OCR من قراءة الإجابة؛ يلزم فحصها يدوياً."
                            )
                            continue
                        if ans["QuestionType"] in {"MULTIPLE_CHOICE", "TRUE_FALSE"} and res.get("text"):
                            self._apply_extracted_choice(
                                ans_id,
                                int(ans["QuestionId"]),
                                str(res["text"]),
                                needs_review=bool(res.get("needs_review", True)),
                            )
                    except Exception:
                        logger.exception("HTR failed for answer %s", ans_id)
                        ocr_errors.append(
                            f"س{ans['QuestionNumber']}: فشلت معالجة صورة الإجابة؛ راجع سجلات Backend."
                        )
            elif force_ocr or not has_response:
                unmapped_needing_ocr.append(ans)

        if ocr_errors:
            raise GradingProcessingError(
                "تعذر استخراج النص من صفحة أو أكثر؛ أُوقف التصحيح لتجنب احتساب درجات على إجابات لم تُقرأ. "
                + "؛ ".join(ocr_errors)
            )

        if not unmapped_needing_ocr:
            return {"pages_scanned": 0, "ocr_text": "", "ocr_errors": ocr_errors}

        # Step 2: Run full-page HTR across uploaded pages and split/map by question number
        page_texts: list[str] = []
        confidences: list[float] = []
        for page in pages:
            try:
                page_res = htr_service.recognize_page(int(page["PageId"]))
                text = str(page_res.get("text") or "").strip()
                if text:
                    page_texts.append(text)
                else:
                    ocr_errors.append(
                        f"صفحة {page['PageNumber']}: لم يعثر OCR على كتابة قابلة للقراءة؛ يلزم فحص الصورة يدوياً."
                    )
                if page_res.get("confidence_percent") is not None:
                    confidences.append(float(page_res["confidence_percent"]))
            except Exception:
                logger.exception("HTR failed for answer page %s", page["PageId"])
                ocr_errors.append(
                    f"صفحة {page['PageNumber']}: فشلت معالجة الصورة؛ راجع سجلات Backend."
                )

        if ocr_errors:
            raise GradingProcessingError(
                "تعذر استخراج النص من صفحة أو أكثر؛ أُوقف التصحيح لتجنب احتساب درجات على إجابات لم تُقرأ. "
                + "؛ ".join(ocr_errors)
            )

        combined_text = "\n".join(page_texts).strip()
        if not combined_text:
            return {"pages_scanned": len(pages), "ocr_text": "", "ocr_errors": ocr_errors}

        avg_conf = round(min(confidences), 2) if confidences else 0.0
        numbered = split_numbered_blocks(combined_text)
        raw_lines = [line.strip() for line in combined_text.splitlines() if line.strip()]


        # If HTR did not detect clear question numbers, distribute text cleanly across questions
        fallback_chunks: list[str] = []
        if not numbered and unmapped_needing_ocr:
            if len(unmapped_needing_ocr) == 1:
                fallback_chunks = [combined_text]
            elif len(page_texts) == len(unmapped_needing_ocr):
                fallback_chunks = list(page_texts)
            elif len(raw_lines) >= len(unmapped_needing_ocr):
                q_total = len(unmapped_needing_ocr)
                base_sz, extra = divmod(len(raw_lines), q_total)
                pos = 0
                for i in range(q_total):
                    take = base_sz + (1 if i < extra else 0)
                    fallback_chunks.append("\n".join(raw_lines[pos:pos + take]))
                    pos += take
            else:
                fallback_chunks = list(raw_lines)

        unmapped_question_numbers: list[int] = []
        with self.manager.connection() as conn:
            for idx, ans in enumerate(unmapped_needing_ocr):
                ans_id = int(ans["AnswerId"])
                q_num = int(ans["QuestionNumber"])
                q_type = str(ans["QuestionType"])

                extracted = numbered.get(q_num, "")
                if not extracted and idx < len(fallback_chunks):
                    extracted = fallback_chunks[idx]

                if not extracted:
                    unmapped_question_numbers.append(q_num)
                    continue

                if q_type in {"MULTIPLE_CHOICE", "TRUE_FALSE"}:
                    choices = conn.execute(
                        "SELECT ChoiceId, ChoiceLabel, ChoiceText, IsCorrect FROM QuestionChoices WHERE QuestionId=? ORDER BY SortOrder",
                        (ans["QuestionId"],),
                    ).fetchall()
                    choice_id = self._match_extracted_choice(extracted, list(choices))
                    conn.execute(
                        """UPDATE QuestionAnswers
                           SET ExtractedText=?, SelectedChoiceId=?,
                               OcrConfidence=?, NeedsOcrReview=?, IsEmptyAnswer=0, UpdatedAt=CURRENT_TIMESTAMP
                           WHERE AnswerId=? AND IsApproved=0""",
                        (extracted, choice_id, avg_conf,
                         1 if choice_id is None or avg_conf < 60 else 0, ans_id),
                    )
                else:
                    conn.execute(
                        """UPDATE QuestionAnswers
                           SET ExtractedText=?, OcrConfidence=?, NeedsOcrReview=?, IsEmptyAnswer=0,
                               UpdatedAt=CURRENT_TIMESTAMP
                           WHERE AnswerId=? AND IsApproved=0""",
                        (extracted, avg_conf, 1 if avg_conf < 60 else 0, ans_id),
                    )

        if unmapped_question_numbers:
            missing_questions = "، ".join(str(number) for number in unmapped_question_numbers)
            raise GradingProcessingError(
                f"لم يمكن ربط النص المستخرج بالأسئلة {missing_questions}؛ أُوقف التصحيح لتجنب درجات غير موثوقة."
            )

        return {"pages_scanned": len(pages), "ocr_text": combined_text, "ocr_errors": ocr_errors}

    def _apply_extracted_choice(
        self, answer_id: int, question_id: int, text: str, *, needs_review: bool = True
    ) -> None:
        with self.manager.connection() as conn:
            choices = conn.execute(
                "SELECT ChoiceId, ChoiceLabel, ChoiceText, IsCorrect FROM QuestionChoices WHERE QuestionId=? ORDER BY SortOrder",
                (question_id,),
            ).fetchall()
            choice_id = self._match_extracted_choice(text, list(choices))
            conn.execute(
                """UPDATE QuestionAnswers
                   SET SelectedChoiceId=?, NeedsOcrReview=?, UpdatedAt=CURRENT_TIMESTAMP
                   WHERE AnswerId=? AND IsApproved=0""",
                (choice_id, int(needs_review or choice_id is None), answer_id),
            )

    def grade_answer_sheet(
        self,
        answer_sheet_id: int,
        *,
        htr_service: Any | None = None,
        force_ocr: bool = False,
    ) -> dict[str, Any]:
        """Run OCR extraction (if pages exist) and evaluate every unapproved answer on a sheet."""
        from backend.app.services.academic_service import ensure_answer_rows

        with self.manager.connection() as conn:
            sheet = conn.execute(
                """SELECT S.AnswerSheetId, S.ExamStudentId, S.ProcessingStatus,
                          ES.ExamId, ST.StudentId, ST.AcademicId, ST.FullName, E.TotalMarks
                   FROM AnswerSheets S
                   JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                   JOIN Students ST ON ST.StudentId=ES.StudentId
                   JOIN Exams E ON E.ExamId=ES.ExamId
                   WHERE S.AnswerSheetId=?""",
                (answer_sheet_id,),
            ).fetchone()
            if sheet is None:
                raise GradingNotFoundError(f"Answer sheet {answer_sheet_id} was not found")
            ensure_answer_rows(conn, answer_sheet_id)
            answers = conn.execute(
                """SELECT QA.AnswerId, QA.IsApproved, QA.ApprovedScore, Q.QuestionNumber, Q.MaxMarks
                   FROM QuestionAnswers QA
                   JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                   WHERE QA.AnswerSheetId=?
                   ORDER BY Q.QuestionNumber""",
                (answer_sheet_id,),
            ).fetchall()

        if not answers:
            raise GradingConfigurationError("لا توجد أسئلة في هذا الاختبار بعد. أضف الأسئلة أو استخرجها من ملفات الاختبار أولاً.")

        ocr_info = self._populate_answers_from_pages(answer_sheet_id, htr_service, force_ocr=force_ocr)

        items: list[dict[str, Any]] = []
        graded_count = 0
        approved_count = 0
        error_count = 0
        total_score = 0.0
        total_max = 0.0

        for row in answers:
            ans_id = int(row["AnswerId"])
            max_m = float(row["MaxMarks"])
            total_max += max_m
            if int(row["IsApproved"]):
                approved_count += 1
                approved_val = float(row["ApprovedScore"] or 0.0)
                total_score += approved_val
                items.append({
                    "answer_id": ans_id,
                    "question_number": int(row["QuestionNumber"]),
                    "status": "ALREADY_APPROVED",
                    "suggested_score": approved_val,
                    "max_marks": max_m,
                })
                continue
            try:
                ev = self.evaluate(ans_id)
                graded_count += 1
                if ev.get("suggested_score") is not None:
                    total_score += float(ev["suggested_score"])
                items.append(ev)
            except Exception as exc:
                error_count += 1
                items.append({
                    "answer_id": ans_id,
                    "question_number": int(row["QuestionNumber"]),
                    "status": "ERROR",
                    "error": str(exc),
                    "suggested_score": None,
                    "max_marks": max_m,
                })

        sheet_status = refresh_answer_sheet_status(self.manager, answer_sheet_id)
        percentage = round((total_score / total_max) * 100, 2) if total_max > 0 else 0.0
        return {
            "answer_sheet_id": answer_sheet_id,
            "exam_id": int(sheet["ExamId"]),
            "student_id": int(sheet["StudentId"]),
            "academic_id": str(sheet["AcademicId"]),
            "full_name": str(sheet["FullName"]),
            "total_questions": len(answers),
            "graded_count": graded_count,
            "already_approved_count": approved_count,
            "error_count": error_count,
            "total_suggested_score": round(total_score, 2),
            "max_marks": round(total_max, 2),
            "percentage": percentage,
            "answer_sheet_status": sheet_status,
            "pages_scanned": ocr_info["pages_scanned"],
            "ocr_text": ocr_info["ocr_text"],
            "ocr_errors": ocr_info["ocr_errors"],
            "items": items,
        }

    def grade_exam(
        self,
        exam_id: int,
        *,
        htr_service: Any | None = None,
        force_ocr: bool = False,
    ) -> dict[str, Any]:
        """Grade all uploaded answer sheets for an exam in one batch."""
        with self.manager.connection() as conn:
            exam = conn.execute("SELECT ExamId, Title, TotalMarks FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
            if exam is None:
                raise GradingNotFoundError(f"Exam {exam_id} was not found")
            q_count = int(conn.execute("SELECT COUNT(*) FROM Questions WHERE ExamId=?", (exam_id,)).fetchone()[0])
            if q_count == 0:
                raise GradingConfigurationError("لا توجد أسئلة في هذا الاختبار بعد. أضف الأسئلة أو استخرجها من نموذج الإجابة أولاً.")
            enrolled_count = int(conn.execute("SELECT COUNT(*) FROM ExamStudents WHERE ExamId=?", (exam_id,)).fetchone()[0])
            sheets = conn.execute(
                """SELECT S.AnswerSheetId
                   FROM AnswerSheets S
                   JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                   JOIN Students ST ON ST.StudentId=ES.StudentId
                   WHERE ES.ExamId=?
                   ORDER BY ST.FullName COLLATE NOCASE""",
                (exam_id,),
            ).fetchall()

        if not sheets:
            raise GradingConfigurationError("لا توجد أوراق إجابة مرفوعة للطلاب في هذا الاختبار بعد.")

        sheet_results: list[dict[str, Any]] = []
        for row in sheets:
            sheet_results.append(
                self.grade_answer_sheet(
                    int(row["AnswerSheetId"]),
                    htr_service=htr_service,
                    force_ocr=force_ocr,
                )
            )

        avg_pct = round(sum(item["percentage"] for item in sheet_results) / len(sheet_results), 2) if sheet_results else 0.0
        return {
            "exam_id": exam_id,
            "exam_title": str(exam["Title"]),
            "question_count": q_count,
            "enrolled_count": enrolled_count,
            "graded_sheets_count": len(sheet_results),
            "missing_sheets_count": max(0, enrolled_count - len(sheet_results)),
            "average_suggested_percent": avg_pct,
            "sheets": sheet_results,
        }


def math_isclose(left: float, right: float, tolerance: float = 0.01) -> bool:
    return abs(float(left) - float(right)) <= tolerance

