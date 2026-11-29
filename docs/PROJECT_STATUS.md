# Madar Project Status — Initial Integrated Academic Release

## Delivery state

- Phase 1 — Database foundation and integrity: completed.
- Phase 2 — Arabic HTR engine: implemented; production accuracy remains subject to representative handwriting validation.
- Phase 3 — Backend image/HTR processing integration: implemented and covered by tests.
- Phase 4 — Objective grading and review-only rubric baseline: implemented and covered by tests.
- Phase 5 — Academic management and access control: implemented and covered by tests.
- Phase 6 — Reports, analytics, and Excel/CSV exports: implemented and covered by tests.
- Phase 7 — Arabic RTL React interface: integrated with role-aware navigation and teacher workflows.
- Phase 8 — Frontend/API/database integration: integrated for courses, students, course-linked exams, questions, attachments, answer uploads, HTR, review, approval, and exports.

## Current verification

- Backend compilation: PASS.
- Backend test suite: **70 passed**.
- Additive SQLite migration from schema v2 to v3: PASS; existing student and exam data preserved.
- Course API and course-student auto-enrollment integration tests: PASS.
- Public Teacher registration and role-escalation rejection: PASS.
- Exam-paper/model-answer upload, listing, and download: PASS.
- Multi-page PDF answer packet conversion: PASS.
- Reviewer read-only access and write denial: PASS.
- Existing HTR, grading, image processing, reporting, final approval, and Excel/CSV export tests: PASS.
- Frontend syntax parse: 13 JS/JSX files parsed with zero syntax errors.
- Frontend npm install/lint/build: not verified in this packaging environment because npm registry access timed out; run on Windows with `npm ci`, `npm run lint`, and `npm run build`.

## Workflow capabilities

1. Admin signs in with the Admin account; existing users sign in; new users self-register as Teacher.
2. Teacher creates courses and associates existing student records with each course.
3. Teacher creates exams linked to courses; course members are enrolled automatically, including students added later.
4. Teacher enters questions and structured answer keys, and attaches the original exam paper and model-answer reference.
5. Teacher selects the enrolled student from the database and uploads multiple images, captures with a mobile camera, or uploads a multi-page PDF.
6. Madar processes pages; teacher maps answer regions, runs HTR, reviews extracted text, and reviews score suggestions.
7. Teacher adjusts scores; Admin approves final scores. The Results tab exports Excel or CSV.

## Important limitations

- Uploaded model-answer files are references; the system does not automatically extract structured answer keys from PDF/DOCX.
- HTR confidence is not a calibrated accuracy guarantee; extracted text requires visual review.
- Rubric evaluation is a transparent lexical evidence-overlap heuristic, not a trained semantic grading model.
- Final-grade totals and exports exclude unapproved scores.
- Production deployment still requires HTTPS, network controls, rate limiting, token lifecycle hardening, and verified backup/recovery.

## Local run

Backend from project root:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Frontend from `frontend` in a second terminal:

```powershell
npm ci
npm run dev
```

Open `http://127.0.0.1:5173/`. If 5173 is occupied, use `npm run dev -- --host 127.0.0.1 --port 5174`.
