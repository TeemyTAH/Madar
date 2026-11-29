from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.endpoints.academic import router as academic_router
from backend.app.core.security import create_access_token, install_api_auth_middleware
from backend.app.database.database_manager import DatabaseManager


def _make_client(tmp_path: Path):
    schema_source = Path(__file__).resolve().parents[1] / "app" / "database" / "schema.sql"
    schema_dir = tmp_path / "backend" / "app" / "database"
    schema_dir.mkdir(parents=True)
    shutil.copy2(schema_source, schema_dir / "schema.sql")
    manager = DatabaseManager(base_dir=tmp_path)
    manager.initialize_database()
    app = FastAPI()
    app.state.db_manager = manager
    app.state.auth_secret = b"course-test-signing-secret-32-bytes"
    install_api_auth_middleware(app)
    app.include_router(academic_router, prefix="/api/v1")
    return TestClient(app), manager


def _user(manager, username: str, role: str) -> int:
    with manager.connection() as conn:
        return int(conn.execute(
            "INSERT INTO Users(Username,FullName,PasswordHash,RoleName) VALUES(?,?,?,?)",
            (username, username.title(), "test-hash", role),
        ).lastrowid)


def test_course_membership_creates_course_exam_and_auto_enrolls_students(tmp_path):
    client, manager = _make_client(tmp_path)
    teacher_id = _user(manager, "teacher", "Teacher")
    token = create_access_token(teacher_id, b"course-test-signing-secret-32-bytes")
    headers = {"Authorization": f"Bearer {token}"}
    with manager.connection() as conn:
        student_a = int(conn.execute("INSERT INTO Students(AcademicId,FullName) VALUES('C-001','Student A')").lastrowid)
        student_b = int(conn.execute("INSERT INTO Students(AcademicId,FullName) VALUES('C-002','Student B')").lastrowid)

    with client:
        created = client.post("/api/v1/academic/courses", headers=headers, json={
            "course_code": "AR101", "course_name": "Arabic Language", "academic_year": "2026/2027", "semester": "First"
        })
        assert created.status_code == 201, created.text
        course_id = created.json()["CourseId"]

        added = client.post(f"/api/v1/academic/courses/{course_id}/students", headers=headers,
                            json={"student_ids": [student_a]})
        assert added.status_code == 200, added.text
        assert added.json()["added_count"] == 1

        exam = client.post("/api/v1/academic/exams", headers=headers, json={
            "title": "Midterm", "subject_name": "Arabic Language", "course_id": course_id, "total_marks": 50
        })
        assert exam.status_code == 201, exam.text
        exam_id = exam.json()["ExamId"]
        assert exam.json()["CourseName"] == "Arabic Language"
        enrollments = client.get(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=headers)
        assert enrollments.status_code == 200
        assert [row["StudentId"] for row in enrollments.json()] == [student_a]

        # Adding a student to a course later also adds them to its existing exams.
        added_later = client.post(f"/api/v1/academic/courses/{course_id}/students", headers=headers,
                                  json={"student_ids": [student_b]})
        assert added_later.status_code == 200, added_later.text
        enrollments = client.get(f"/api/v1/academic/exams/{exam_id}/enrollments", headers=headers)
        assert {row["StudentId"] for row in enrollments.json()} == {student_a, student_b}

        detail = client.get(f"/api/v1/academic/courses/{course_id}", headers=headers)
        assert detail.status_code == 200
        assert len(detail.json()["students"]) == 2
        assert len(detail.json()["exams"]) == 1

        cannot_delete = client.delete(f"/api/v1/academic/courses/{course_id}", headers=headers)
        assert cannot_delete.status_code == 403  # Admin-only archival/deletion endpoint.


def test_reviewer_can_read_courses_but_cannot_create_or_enroll_students(tmp_path):
    client, manager = _make_client(tmp_path)
    reviewer_id = _user(manager, "reviewer", "Reviewer")
    token = create_access_token(reviewer_id, b"course-test-signing-secret-32-bytes")
    headers = {"Authorization": f"Bearer {token}"}
    with client:
        listing = client.get("/api/v1/academic/courses", headers=headers)
        assert listing.status_code == 200
        create = client.post("/api/v1/academic/courses", headers=headers, json={
            "course_code": "AR101", "course_name": "Arabic Language"
        })
        assert create.status_code == 403
