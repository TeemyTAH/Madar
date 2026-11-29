# Madar — Initial Integrated Academic Release Readiness

## Delivered in this release

- Arabic RTL React interface integrated with the FastAPI backend.
- Three sign-in entry modes: Admin account, existing user account, and new-user self-registration. Public registration always creates a Teacher account and cannot assign Admin.
- Course catalog with unique course codes, academic year/semester metadata, student membership, linked exams, and course archive.
- Exam creation with optional course association; current course members are automatically enrolled. Students added later to a course are also enrolled in its linked exams.
- Manual structured question setup for MCQ, true/false, fill-in, short answer, essay, and assignment questions; accepted answers and Rubric marks are validated.
- Exam paper and model-answer reference attachments (PDF, DOCX, and supported images). Model-answer files are stored as references; structured per-question keys are still entered in the Questions tab.
- Student answer upload using multiple image files, mobile camera capture, and multi-page PDF packet rendering. The student picker reads names from the exam's database enrollments.
- HTR processing, teacher text review and score adjustment, Admin final approval, analytics, and Excel/CSV exports. Final-grade safety rules remain enforced.

## Data compatibility

- Additive SQLite schema migration version 3 adds `Courses`, `CourseStudents`, and nullable `Exams.CourseId`.
- Existing accounts, students, exams, questions, answer sheets, image paths, AI processing runs, audit logs, and grade history are not intentionally replaced. Legacy exams without a course remain supported.
- A course cannot be deleted while linked exams exist; archive it to preserve its history. Removing a student from course membership does not erase historical exam registrations or grades.

## Verification performed

- `python -m compileall -q backend` — passed.
- `python -m pytest -q` — **70 passed**.
- Legacy schema v2 to v3 additive migration test — passed; existing student and exam records were retained.
- Course create, course membership, automatic exam enrollment, and Reviewer read-only permissions — passed.
- Existing public Teacher registration, exam/model-answer file upload, multi-page PDF answer packet, HTR, grading, review, approval, reporting, and Excel/CSV tests — passed.
- JavaScript/JSX syntax parse — 13 source files parsed with zero syntax errors.
- Frontend `npm ci`, lint, and production build — not verified here because npm registry access timed out and required packages were not cached. Run the frontend verification on the target Windows machine.

## Windows startup

Terminal 1, from the project root:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Terminal 2:

```powershell
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173/`. If the port is already in use, start Vite with `npm run dev -- --host 127.0.0.1 --port 5174` and open `http://127.0.0.1:5174/`. Keep the API bound to localhost until deployment hardening is complete.

## Important limitations

- Model-answer files are reference attachments. Automatic extraction of structured answer keys from PDF/DOCX is not included.
- HTR confidence is not a calibrated accuracy guarantee; extracted text requires visual review.
- Rubric evaluation is a transparent lexical evidence-overlap heuristic, not a trained semantic grading model.
- Final totals and exports exclude unapproved scores.
- Production deployment still requires HTTPS, network controls, rate limiting, token lifecycle hardening, and verified backup/recovery.
