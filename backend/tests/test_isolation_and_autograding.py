from __future__ import annotations

import io
import shutil
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.app.api.endpoints.academic import router as academic_router
from backend.app.api.endpoints.ai import router as ai_router
from backend.app.api.endpoints.answers import router as answers_router
from backend.app.api.endpoints.auth import router as auth_router
from backend.app.api.endpoints.grading import router as grading_router
from backend.app.api.endpoints.reports import router as reports_router
from backend.app.api.endpoints.uploads import router as uploads_router
from backend.app.core.security import install_api_auth_middleware
from backend.app.database.database_manager import DatabaseManager


class FakeStructuredHTREngine:
    MODEL_NAME = "fake-structured-htr"
    model_version = "1.0"

    def recognize_page(self, source, paper=True):
        text = "1- ب\n2- صح\n3- الرياض\n4- الخلية هي الوحدة الاساسية لبناء الكائن الحي"
        return {
            "text": text,
            "lines": [
                {"line_number": i + 1, "text": line, "confidence": 0.92, "confidence_percent": 92.0, "needs_review": False, "box": [0, i * 20, 200, 18], "angle_degrees": 0, "alternatives": []}
                for i, line in enumerate(text.splitlines())
            ],
            "line_count": 4,
            "confidence": 0.92,
            "confidence_percent": 92.0,
            "needs_review": False,
            "status": "SUCCEEDED",
            "segmentation_method": "fake",
            "model_name": self.MODEL_NAME,
            "model_version": self.model_version,
        }


def _make_app(tmp_path: Path):
    schema_source = Path(__file__).resolve().parents[1] / "app" / "database" / "schema.sql"
    schema_dir = tmp_path / "backend" / "app" / "database"
    schema_dir.mkdir(parents=True)
    shutil.copy2(schema_source, schema_dir / "schema.sql")
    manager = DatabaseManager(base_dir=tmp_path)
    manager.initialize_database()
    app = FastAPI()
    app.state.db_manager = manager
    app.state.auth_secret = b"isolation-and-autograding-secret-32"
    app.state.htr_engine = FakeStructuredHTREngine()
    install_api_auth_middleware(app)
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(academic_router, prefix="/api/v1")
    app.include_router(uploads_router, prefix="/api/v1")
    app.include_router(ai_router, prefix="/api/v1")
    app.include_router(grading_router, prefix="/api/v1")
    app.include_router(reports_router, prefix="/api/v1")
    app.include_router(answers_router, prefix="/api/v1")
    return TestClient(app), manager


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_teacher_workspace_isolation_and_admin_user_management(tmp_path: Path):
    client, _ = _make_app(tmp_path)
    with client:
        admin = client.post("/api/v1/auth/bootstrap-admin", json={
            "username": "admin_main", "full_name": "Main Admin", "password": "AdminPassword#2026"
        }).json()
        admin_h = _auth_header(admin["access_token"])

        t1 = client.post("/api/v1/auth/register", json={
            "username": "teacher_one", "full_name": "المعلم الأول", "password": "TeacherOnePass#2026"
        }).json()
        t1_h = _auth_header(t1["access_token"])

        t2 = client.post("/api/v1/auth/register", json={
            "username": "teacher_two", "full_name": "المعلم الثاني", "password": "TeacherTwoPass#2026"
        }).json()
        t2_h = _auth_header(t2["access_token"])

        # Teacher 1 creates a course, student, and exam
        course = client.post("/api/v1/academic/courses", headers=t1_h, json={
            "course_code": "AR101", "course_name": "اللغة العربية"
        })
        assert course.status_code == 201
        course_id = course.json()["CourseId"]

        student = client.post("/api/v1/academic/students", headers=t1_h, json={
            "academic_id": "T1-001", "full_name": "طالب المعلم الأول"
        })
        assert student.status_code == 201
        student_id = student.json()["StudentId"]

        exam = client.post("/api/v1/academic/exams", headers=t1_h, json={
            "title": "اختبار المعلم الأول", "subject_name": "اللغة العربية", "course_id": course_id, "total_marks": 20
        })
        assert exam.status_code == 201
        exam_id = exam.json()["ExamId"]

        # Teacher 2 starts with a COMPLETELY clean isolated workspace!
        assert client.get("/api/v1/academic/courses", headers=t2_h).json()["total"] == 0
        assert client.get("/api/v1/academic/exams", headers=t2_h).json()["total"] == 0
        assert client.get("/api/v1/academic/students?limit=500", headers=t2_h).json()["total"] == 0
        t2_overview = client.get("/api/v1/reports/overview", headers=t2_h).json()
        assert t2_overview["summary"]["Exams"] == 0
        assert t2_overview["summary"]["Courses"] == 0
        assert t2_overview["summary"]["Students"] == 0

        # Teacher 2 cannot access Teacher 1's exam, course, or student
        assert client.get(f"/api/v1/academic/exams/{exam_id}", headers=t2_h).status_code == 403
        assert client.get(f"/api/v1/academic/courses/{course_id}", headers=t2_h).status_code == 403
        assert client.get(f"/api/v1/academic/students/{student_id}", headers=t2_h).status_code == 403

        # Admin sees everything and can list & manage all users
        assert client.get("/api/v1/academic/exams", headers=admin_h).json()["total"] == 1
        users_resp = client.get("/api/v1/auth/users", headers=admin_h)
        assert users_resp.status_code == 200
        assert users_resp.json()["total"] == 3

        # Admin cannot deactivate the last active admin
        demote_last_admin = client.patch(
            f"/api/v1/auth/users/{admin['user']['user_id']}",
            headers=admin_h,
            json={"is_active": False},
        )
        assert demote_last_admin.status_code == 409

        # Admin changes Teacher 2 to Reviewer -> Reviewer sees all exams read-only and cannot create
        promote_rev = client.patch(
            f"/api/v1/auth/users/{t2['user']['user_id']}",
            headers=admin_h,
            json={"role_name": "Reviewer"},
        )
        assert promote_rev.status_code == 200
        assert promote_rev.json()["role_name"] == "Reviewer"
        assert client.get("/api/v1/academic/exams", headers=t2_h).json()["total"] == 1
        assert client.post("/api/v1/academic/exams", headers=t2_h, json={
            "title": "Blocked", "subject_name": "Test", "total_marks": 10
        }).status_code == 403


def test_end_to_end_document_extraction_and_batch_autograding_workflow(tmp_path: Path):
    client, _ = _make_app(tmp_path)
    with client:
        admin = client.post("/api/v1/auth/bootstrap-admin", json={
            "username": "sysadmin", "full_name": "Admin", "password": "AdminPassword#2026"
        }).json()
        admin_h = _auth_header(admin["access_token"])

        teacher = client.post("/api/v1/auth/register", json={
            "username": "arabic_teacher", "full_name": "أ. أحمد", "password": "TeacherPassword#2026"
        }).json()
        t_h = _auth_header(teacher["access_token"])

        # 1. Create exam and link student
        exam = client.post("/api/v1/academic/exams", headers=t_h, json={
            "title": "اختبار العلوم النهائي", "subject_name": "العلوم", "total_marks": 20
        }).json()
        exam_id = exam["ExamId"]

        student = client.post("/api/v1/academic/students", headers=t_h, json={
            "academic_id": "2026-100", "full_name": "سارة خالد"
        }).json()
        enroll = client.post(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=t_h, json={
            "student_ids": [student["StudentId"]]
        })
        assert enroll.status_code == 200
        exam_student_id = client.get(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=t_h).json()[0]["ExamStudentId"]

        # 2. Upload Exam Paper & Model Answer documents (.txt)
        exam_paper_text = (
            "1. ما هو الكوكب الأحمر؟ (5 درجات)\n"
            "أ- الأرض\n"
            "ب- المريخ\n"
            "ج- زحل\n"
            "د- المشتري\n\n"
            "2. الشمس نجم مضيء بذاته. (5 درجات)\n\n"
            "3. أكمل: عاصمة المملكة العربية السعودية هي ____. (5 درجات)\n\n"
            "4. عرّف الخلية باختصار. (5 درجات)\n"
        )
        model_answer_text = (
            "1- ب\n"
            "2- صح\n"
            "3- الرياض\n"
            "4- الخلية هي الوحدة الأساسية لبناء الكائن الحي\n"
        )
        up1 = client.post(
            "/api/v1/uploads/exam-document", headers=t_h,
            data={"exam_id": str(exam_id), "document_type": "EXAM_PAPER"},
            files={"file": ("exam.txt", exam_paper_text.encode("utf-8"), "text/plain")},
        )
        assert up1.status_code == 201, up1.text
        up2 = client.post(
            "/api/v1/uploads/exam-document", headers=t_h,
            data={"exam_id": str(exam_id), "document_type": "MODEL_ANSWER"},
            files={"file": ("model.txt", model_answer_text.encode("utf-8"), "text/plain")},
        )
        assert up2.status_code == 201, up2.text

        # 3. Extract questions automatically from uploaded files
        extracted = client.post(f"/api/v1/uploads/exams/{exam_id}/extract-questions", headers=t_h)
        assert extracted.status_code == 200, extracted.text
        parsed = extracted.json()
        assert parsed["count"] == 4
        assert parsed["questions"][0]["question_type"] == "MULTIPLE_CHOICE"
        assert parsed["questions"][1]["question_type"] == "TRUE_FALSE"
        assert parsed["questions"][2]["question_type"] == "FILL_BLANK"
        assert parsed["questions"][3]["question_type"] == "ESSAY"

        # 4. Save extracted questions in bulk
        saved = client.post(
            f"/api/v1/academic/exams/{exam_id}/questions/bulk",
            headers=t_h,
            json={"questions": parsed["questions"]},
        )
        assert saved.status_code == 201, saved.text
        assert saved.json()["created_count"] == 4

        # 5. Upload student answer page image
        img = Image.new("RGB", (1000, 1200), "white")
        draw = ImageDraw.Draw(img)
        draw.line((80, 200, 900, 200), fill="black", width=6)
        draw.line((80, 400, 900, 400), fill="black", width=6)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        up_page = client.post(
            "/api/v1/uploads/answer-page", headers=t_h,
            data={"exam_student_id": str(exam_student_id), "page_number": "1"},
            files={"file": ("student_page.png", buf.getvalue(), "image/png")},
        )
        assert up_page.status_code == 201, up_page.text
        sheet_id = up_page.json()["answer_sheet_id"]

        # 6. Run ONE-CLICK Exam Batch Auto-Grading!
        graded = client.post(f"/api/v1/grading/exams/{exam_id}/grade-all", headers=t_h)
        assert graded.status_code == 200, graded.text
        g_data = graded.json()
        assert g_data["graded_sheets_count"] == 1
        assert g_data["sheets"][0]["total_suggested_score"] == 20.0
        assert g_data["sheets"][0]["percentage"] == 100.0

        # 7. Teacher confirms whole sheet in 1 click
        reviewed = client.post(
            f"/api/v1/academic/answer-sheets/{sheet_id}/teacher-review-all",
            headers=t_h,
            json={"teacher_justification": "تمت مراجعة جميع الإجابات وتأكيدها"},
        )
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["reviewed_count"] == 4

        # 8. Admin approves entire exam in 1 click
        approved = client.post(
            f"/api/v1/academic/exams/{exam_id}/approve-all",
            headers=admin_h,
            json={"approval_note": "اعتماد نهائي للاختبار"},
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["approved_count"] == 4

        # 9. Verify final gradebook & analytics
        results = client.get(f"/api/v1/academic/exams/{exam_id}/results", headers=t_h).json()
        assert results["items"][0]["final_score"] == 20.0
        assert results["items"][0]["result_status"] == "FINAL"
        analytics = client.get(f"/api/v1/reports/exams/{exam_id}/analytics", headers=t_h).json()
        assert analytics["summary"]["average_final_percent"] == 100.0


def test_docx_and_pdf_document_extraction_and_cleanup(tmp_path: Path):
    import zipfile
    import fitz

    client, _ = _make_app(tmp_path)
    with client:
        teacher = client.post("/api/v1/auth/register", json={
            "username": "doc_teacher", "full_name": "Doc Teacher", "password": "DocTeacherPass#2026"
        }).json()
        t_h = _auth_header(teacher["access_token"])

        exam = client.post("/api/v1/academic/exams", headers=t_h, json={
            "title": "DOCX PDF Exam", "subject_name": "General", "total_marks": 10
        }).json()
        exam_id = exam["ExamId"]

        # Create a real PDF exam paper with embedded text
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((50, 72), "1. What is 2 + 2?\nA) 3\nB) 4\nC) 5\n2. Earth is a planet.")
        pdf_bytes = pdf.tobytes()
        pdf.close()

        # Create a real minimal DOCX model answer
        docx_buf = io.BytesIO()
        with zipfile.ZipFile(docx_buf, "w") as zf:
            zf.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>')
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>'
                '<w:p><w:r><w:t>1. B</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>2. True</w:t></w:r></w:p>'
                '</w:body></w:document>',
            )
        docx_bytes = docx_buf.getvalue()

        r1 = client.post(
            "/api/v1/uploads/exam-document", headers=t_h,
            data={"exam_id": str(exam_id), "document_type": "EXAM_PAPER"},
            files={"file": ("exam.pdf", pdf_bytes, "application/pdf")},
        )
        assert r1.status_code == 201, r1.text
        r2 = client.post(
            "/api/v1/uploads/exam-document", headers=t_h,
            data={"exam_id": str(exam_id), "document_type": "MODEL_ANSWER"},
            files={"file": ("model.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert r2.status_code == 201, r2.text

        extracted = client.post(f"/api/v1/uploads/exams/{exam_id}/extract-questions", headers=t_h)
        assert extracted.status_code == 200, extracted.text
        data = extracted.json()
        assert data["count"] == 2
        assert data["questions"][0]["question_type"] == "MULTIPLE_CHOICE"
        correct_q1 = [c["choice_label"] for c in data["questions"][0]["choices"] if c["is_correct"]]
        assert correct_q1 == ["B"]
        assert data["questions"][1]["question_type"] == "TRUE_FALSE"

        # Delete uploaded document
        doc_id = r1.json()["document_id"]
        deleted = client.delete(f"/api/v1/uploads/exam-documents/{doc_id}", headers=t_h)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True


def _make_docx(paragraphs: list[str]) -> bytes:
    import zipfile
    from xml.sax.saxutils import escape

    body = "".join(f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>",
        )
    return buf.getvalue()


def test_arabic_word_exam_model_and_student_docx_auto_grading(tmp_path: Path):
    client, _ = _make_app(tmp_path)
    with client:
        teacher = client.post("/api/v1/auth/register", json={
            "username": "word_teacher", "full_name": "د. سلمى", "password": "WordTeacher#2026"
        }).json()
        t_h = _auth_header(teacher["access_token"])

        exam = client.post("/api/v1/academic/exams", headers=t_h, json={
            "title": "اختبار الفقه المقارن", "subject_name": "الدراسات الإسلامية", "total_marks": 30
        }).json()
        exam_id = exam["ExamId"]

        student = client.post("/api/v1/academic/students", headers=t_h, json={
            "academic_id": "2026-501", "full_name": "عبدالله صالح"
        }).json()
        client.post(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=t_h, json={
            "student_ids": [student["StudentId"]]
        })
        exam_student_id = client.get(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=t_h).json()[0]["ExamStudentId"]

        # Upload real Arabic Word exam paper (with dotted answer lines & footer)
        exam_docx = _make_docx([
            "امتحان نهاية الفصل الدراسي",
            "السؤال الأول: عرّف الزكاة لغة واصطلاحاً، واذكر حكمها. (10 درجات)",
            "................................................................",
            "السؤال الثاني: اذكر شروط وجوب الزكاة مع شرح موجز. (10 درجات)",
            "................................................................",
            "انتهت الأسئلة بالتوفيق",
        ])
        model_docx = _make_docx([
            "نموذج الإجابة الرسمي",
            "إجابة السؤال الأول: (10 درجات)",
            "1) تعريف الزكاة لغة: النماء والزيادة والطهارة والبركة.",
            "2) تعريف الزكاة اصطلاحاً: حق واجب في مال مخصوص لطائفة مخصوصة في وقت مخصوص.",
            "3) حكمها: فرض عين وركن من أركان الإسلام الخمسة.",
            "إجابة السؤال الثاني: (10 درجات)",
            "1) الإسلام والحرية وبلوغ النصاب.",
            "2) تمام الملك وحولان الحول على المال الزكوي.",
            "ملخص توزيع الدرجات: 20 درجة",
        ])
        student_docx = _make_docx([
            "اسم الطالب: عبدالله صالح",
            "إجابة السؤال الأول:",
            "الزكاة لغة هي النماء والزيادة والطهارة والبركة.",
            "واصطلاحاً هي حق واجب في مال مخصوص لطائفة مخصوصة في وقت مخصوص.",
            "حكمها فرض عين وركن من أركان الإسلام الخمسة.",
            "إجابة السؤال الثاني:",
            "من شروط وجوب الزكاة الإسلام وبلوغ النصاب وتمام الملك وحولان الحول على المال الزكوي.",
        ])

        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        r1 = client.post(
            "/api/v1/uploads/exam-document", headers=t_h,
            data={"exam_id": str(exam_id), "document_type": "EXAM_PAPER"},
            files={"file": ("exam.docx", exam_docx, mime)},
        )
        assert r1.status_code == 201, r1.text
        r2 = client.post(
            "/api/v1/uploads/exam-document", headers=t_h,
            data={"exam_id": str(exam_id), "document_type": "MODEL_ANSWER"},
            files={"file": ("model.docx", model_docx, mime)},
        )
        assert r2.status_code == 201, r2.text

        # Notice: Questions were NOT manually extracted yet (0 questions in DB).
        assert len(client.get(f"/api/v1/academic/exams/{exam_id}/questions", headers=t_h).json()) == 0

        # Upload Student Word Answer directly -> auto-extracts questions & grades immediately!
        up_student = client.post(
            "/api/v1/uploads/answer-text-document", headers=t_h,
            data={"exam_student_id": str(exam_student_id), "auto_grade": "true"},
            files={"file": ("student_answer.docx", student_docx, mime)},
        )
        assert up_student.status_code == 201, up_student.text
        res = up_student.json()
        assert res["auto_extracted_questions"] == 2
        assert res["matched_answers"] == 2
        assert res["total_questions"] == 2
        assert res["grading"] is not None
        assert res["grading"]["total_suggested_score"] > 14.0
        assert res["grading"]["max_marks"] == 20.0
        assert res["grading"]["percentage"] >= 70.0

        # Verify multi-section rubrics were preserved in DB
        q_list = client.get(f"/api/v1/academic/exams/{exam_id}/questions", headers=t_h).json()
        assert len(q_list) == 2
        q1_detail = client.get(f"/api/v1/academic/questions/{q_list[0]['QuestionId']}", headers=t_h).json()
        q2_detail = client.get(f"/api/v1/academic/questions/{q_list[1]['QuestionId']}", headers=t_h).json()
        assert len(q1_detail["rubric_criteria"]) == 3
        assert len(q2_detail["rubric_criteria"]) == 2
        assert round(sum(c["AllocatedMarks"] for c in q1_detail["rubric_criteria"]), 2) == 10.0
        assert round(sum(c["AllocatedMarks"] for c in q2_detail["rubric_criteria"]), 2) == 10.0

        # Verify answers in sheet have extracted text + suggested scores
        sheet_id = res["answer_sheet_id"]
        answers = client.get(f"/api/v1/academic/answer-sheets/{sheet_id}/answers", headers=t_h).json()
        assert len(answers) == 2
        assert all((a["ExtractedText"] or "").strip() for a in answers)
        assert all((a["SuggestedScore"] or 0) > 6.0 for a in answers)

        # Verify question grade editing works smoothly both DOWN (10 -> 5) and UP (5 -> 15)
        # even after auto-grading has populated unapproved rubric evaluations!
        q1_id = q_list[0]["QuestionId"]
        down = client.patch(f"/api/v1/academic/questions/{q1_id}", headers=t_h, json={"max_marks": 5})
        assert down.status_code == 200, down.text
        assert down.json()["MaxMarks"] == 5
        assert round(sum(c["AllocatedMarks"] for c in down.json()["rubric_criteria"]), 2) == 5.0

        up = client.patch(f"/api/v1/academic/questions/{q1_id}", headers=t_h, json={"max_marks": 15})
        assert up.status_code == 200, up.text
        assert up.json()["MaxMarks"] == 15
        assert round(sum(c["AllocatedMarks"] for c in up.json()["rubric_criteria"]), 2) == 15.0

        # Verify exam total_marks update works with exact integer values like 40 and 100
        upd_exam = client.patch(f"/api/v1/academic/exams/{exam_id}", headers=t_h, json={"total_marks": 40})
        assert upd_exam.status_code == 200, upd_exam.text
        assert upd_exam.json()["TotalMarks"] == 40


def test_multi_image_batch_uploads_and_enhanced_extraction(tmp_path: Path):
    import zipfile
    from backend.app.services.document_parser import build_questions_from_documents, extract_text_from_file

    client, _ = _make_app(tmp_path)
    with client:
        teacher = client.post("/api/v1/auth/register", json={
            "username": "batch_teacher", "full_name": "أ. نورة", "password": "BatchTeacher#2026"
        }).json()
        t_h = _auth_header(teacher["access_token"])

        exam = client.post("/api/v1/academic/exams", headers=t_h, json={
            "title": "اختبار متعدد الصور", "subject_name": "العلوم", "total_marks": 100
        }).json()
        exam_id = exam["ExamId"]

        student = client.post("/api/v1/academic/students", headers=t_h, json={
            "academic_id": "2026-901", "full_name": "منى علي"
        }).json()
        client.post(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=t_h, json={
            "student_ids": [student["StudentId"]]
        })
        exam_student_id = client.get(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=t_h).json()[0]["ExamStudentId"]

        def _png_bytes(seed: int) -> bytes:
            img = Image.new("RGB", (950, 1200), "white")
            draw = ImageDraw.Draw(img)
            draw.line((80, 180 + seed * 30, 860, 180 + seed * 30), fill="black", width=5)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        # 1. Multi-image upload for EXAM_PAPER merges into one ordered multi-page PDF
        exam_batch = client.post(
            "/api/v1/uploads/exam-documents",
            headers=t_h,
            data={"exam_id": str(exam_id), "document_type": "EXAM_PAPER"},
            files=[
                ("files", ("exam_p1.png", _png_bytes(1), "image/png")),
                ("files", ("exam_p2.png", _png_bytes(2), "image/png")),
            ],
        )
        assert exam_batch.status_code == 201, exam_batch.text
        assert exam_batch.json()["files_merged"] == 2
        assert exam_batch.json()["media_type"] == "application/pdf"

        # 2. Multi-image batch upload for student answer pages (3 at once, then 2 more -> auto pages 4 & 5)
        batch1 = client.post(
            "/api/v1/uploads/answer-pages-batch",
            headers=t_h,
            data={"exam_student_id": str(exam_student_id), "start_page_number": "1"},
            files=[
                ("files", ("p1.png", _png_bytes(1), "image/png")),
                ("files", ("p2.png", _png_bytes(2), "image/png")),
                ("files", ("p3.png", _png_bytes(3), "image/png")),
            ],
        )
        assert batch1.status_code == 201, batch1.text
        assert batch1.json()["pages_processed"] == 3

        batch2 = client.post(
            "/api/v1/uploads/answer-pages-batch",
            headers=t_h,
            data={"exam_student_id": str(exam_student_id), "start_page_number": "1"},
            files=[
                ("files", ("p4.png", _png_bytes(4), "image/png")),
                ("files", ("p5.png", _png_bytes(5), "image/png")),
            ],
        )
        assert batch2.status_code == 201, batch2.text
        assert batch2.json()["pages_processed"] == 2
        assert [p["page_number"] for p in batch2.json()["pages"]] == [4, 5]

    # 3. Verify DOCX auto-numbered lists, inline choices, bidi marks, and sectioned exams
    docx_path = tmp_path / "auto_numbered.docx"
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>')
        zf.writestr(
            "word/numbering.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl></w:abstractNum>'
            '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
            '</w:numbering>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
            '<w:r><w:t>\u200fما عاصمة المملكة العربية السعودية؟ (5 درجات)</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>أ) القاهرة   ب) الرياض   ج) عمّان   د) دمشق</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
            '<w:r><w:t>الشمس نجم مضيء بذاته. (درجتان)</w:t></w:r></w:p>'
            '</w:body></w:document>',
        )
    extracted_exam_text, method = extract_text_from_file(docx_path)
    assert method == "docx_xml"
    parsed = build_questions_from_documents(
        exam_text=extracted_exam_text,
        model_text="\u200f1- ب\n2- ص",
        total_marks=40,
    )
    assert len(parsed) == 2
    assert parsed[0]["question_type"] == "MULTIPLE_CHOICE"
    assert len(parsed[0]["choices"]) == 4
    assert [c["choice_label"] for c in parsed[0]["choices"] if c["is_correct"]] == ["B"]
    assert parsed[0]["max_marks"] == 5.0
    assert parsed[1]["question_type"] == "TRUE_FALSE"
    assert parsed[1]["max_marks"] == 2.0



