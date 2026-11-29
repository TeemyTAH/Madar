from __future__ import annotations

import io
import shutil
from pathlib import Path

import fitz
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.app.api.endpoints.auth import router as auth_router
from backend.app.api.endpoints.uploads import router as uploads_router
from backend.app.core.security import create_access_token, install_api_auth_middleware
from backend.app.database.database_manager import DatabaseManager


def _make_app(tmp_path: Path):
    schema_source = Path(__file__).resolve().parents[1] / "app" / "database" / "schema.sql"
    schema_dir = tmp_path / "backend" / "app" / "database"
    schema_dir.mkdir(parents=True)
    shutil.copy2(schema_source, schema_dir / "schema.sql")
    manager = DatabaseManager(base_dir=tmp_path)
    manager.initialize_database()
    app = FastAPI()
    app.state.db_manager = manager
    app.state.auth_secret = b"release-test-signing-secret-32-bytes"
    install_api_auth_middleware(app)
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(uploads_router, prefix="/api/v1")
    return TestClient(app), manager


def _register(client: TestClient, username="teacher_demo"):
    response = client.post("/api/v1/auth/register", json={
        "username": username,
        "full_name": "Demo Teacher",
        "password": "StrongTeacherPassword#2026",
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_public_registration_creates_teacher_and_returns_token(tmp_path):
    client, manager = _make_app(tmp_path)
    with client:
        status = client.get("/api/v1/auth/bootstrap-status")
        assert status.status_code == 200 and status.json()["required"] is True
        registered = _register(client)
        escalation = client.post("/api/v1/auth/register", json={
            "username": "fake_admin", "full_name": "Fake Admin",
            "password": "StrongTeacherPassword#2026", "role_name": "Admin",
        })
        assert escalation.status_code == 422
        assert registered["user"]["role_name"] == "Teacher"
        assert registered["access_token"]
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {registered['access_token']}"})
        assert me.status_code == 200 and me.json()["role_name"] == "Teacher"
    with manager.connection() as conn:
        role = conn.execute("SELECT RoleName FROM Users WHERE Username='teacher_demo'").fetchone()[0]
        assert role == "Teacher"


def test_exam_paper_and_model_answer_documents_are_saved_and_downloadable(tmp_path):
    client, manager = _make_app(tmp_path)
    with manager.connection() as conn:
        user_id = conn.execute(
            "INSERT INTO Users(Username,FullName,PasswordHash,RoleName) VALUES('teacher','Teacher','hash','Teacher')"
        ).lastrowid
        exam_id = conn.execute(
            "INSERT INTO Exams(CreatedByUserId,Title,SubjectName,TotalMarks) VALUES(?,?,?,?)",
            (user_id, "Arabic Final", "Arabic", 100),
        ).lastrowid
    token = create_access_token(user_id, b"release-test-signing-secret-32-bytes")
    headers = {"Authorization": f"Bearer {token}"}
    pdf_doc = fitz.open(); pdf_doc.new_page(width=595, height=842); pdf_bytes = pdf_doc.tobytes(); pdf_doc.close()
    with client:
        for doc_type, filename, payload, media in [
            ("EXAM_PAPER", "exam.pdf", pdf_bytes, "application/pdf"),
            ("MODEL_ANSWER", "key.png", None, "image/png"),
        ]:
            if payload is None:
                image = Image.new("RGB", (64, 64), "white")
                stream = io.BytesIO(); image.save(stream, format="PNG"); payload = stream.getvalue()
            response = client.post(
                "/api/v1/uploads/exam-document",
                headers=headers,
                data={"exam_id": str(exam_id), "document_type": doc_type},
                files={"file": (filename, payload, media)},
            )
            assert response.status_code == 201, response.text
        listed = client.get(f"/api/v1/uploads/exams/{exam_id}/documents", headers=headers)
        assert listed.status_code == 200
        assert {item["DocumentType"] for item in listed.json()["items"]} == {"EXAM_PAPER", "MODEL_ANSWER"}
        document_id = listed.json()["items"][0]["DocumentId"]
        downloaded = client.get(f"/api/v1/uploads/exam-documents/{document_id}", headers=headers)
        assert downloaded.status_code == 200
        with manager.connection() as conn:
            reviewer_id = conn.execute(
                "INSERT INTO Users(Username,FullName,PasswordHash,RoleName) VALUES('reviewer','Reviewer','hash','Reviewer')"
            ).lastrowid
        reviewer_token = create_access_token(reviewer_id, b"release-test-signing-secret-32-bytes")
        reviewer_headers = {"Authorization": f"Bearer {reviewer_token}"}
        assert client.get(f"/api/v1/uploads/exams/{exam_id}/documents", headers=reviewer_headers).status_code == 200
        denied_upload = client.post(
            "/api/v1/uploads/exam-document", headers=reviewer_headers,
            data={"exam_id": str(exam_id), "document_type": "EXAM_PAPER"},
            files={"file": ("denied.pdf", pdf_bytes, "application/pdf")},
        )
        assert denied_upload.status_code == 403


def test_pdf_answer_packet_is_split_into_processed_pages(tmp_path):
    client, manager = _make_app(tmp_path)
    with manager.connection() as conn:
        user_id = conn.execute(
            "INSERT INTO Users(Username,FullName,PasswordHash,RoleName) VALUES('teacher','Teacher','hash','Teacher')"
        ).lastrowid
        student_id = conn.execute(
            "INSERT INTO Students(AcademicId,FullName) VALUES('PDF-1','PDF Student')"
        ).lastrowid
        exam_id = conn.execute(
            "INSERT INTO Exams(CreatedByUserId,Title,SubjectName,TotalMarks) VALUES(?,?,?,?)",
            (user_id, "PDF Exam", "Arabic", 10),
        ).lastrowid
        exam_student_id = conn.execute(
            "INSERT INTO ExamStudents(ExamId,StudentId) VALUES(?,?)", (exam_id, student_id)
        ).lastrowid
    pdf = fitz.open()
    for _ in range(2):
        page = pdf.new_page(width=600, height=850)
        page.draw_line((40, 100), (550, 100), color=(0, 0, 0), width=2)
        page.draw_line((40, 200), (550, 200), color=(0, 0, 0), width=2)
    pdf_bytes = pdf.tobytes(); pdf.close()
    token = create_access_token(user_id, b"release-test-signing-secret-32-bytes")
    headers = {"Authorization": f"Bearer {token}"}
    with client:
        response = client.post(
            "/api/v1/uploads/answer-document",
            headers=headers,
            data={"exam_student_id": str(exam_student_id), "page_number": "1"},
            files={"file": ("answers.pdf", pdf_bytes, "application/pdf")},
        )
        assert response.status_code == 201, response.text
        assert response.json()["pages_processed"] == 2
        with manager.connection() as conn:
            pages = conn.execute("SELECT COUNT(*) FROM AnswerPages").fetchone()[0]
        assert pages == 2
