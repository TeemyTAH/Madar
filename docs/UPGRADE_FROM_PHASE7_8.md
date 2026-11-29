# Upgrade from the previous Madar Phase 7/8 folder

This ZIP contains the application source and does not bundle private local records or uploaded student papers. To continue with the existing users, students, exams, answer sheets, authentication key, and uploaded files, carry forward the previous installation's `storage` folder.

## Safe upgrade on Windows

1. Stop the old Madar Backend and Frontend terminal windows with `Ctrl+C`.
2. Make a separate backup copy of the old `Madar_Final_Project\storage` folder before changing anything.
3. Extract this release. Its project folder is `Madar_Final_Project`.
4. Copy the entire old `storage` folder into the new `Madar_Final_Project` folder. Merge/replace only the storage contents; do not replace the new `backend`, `frontend`, `ai_engine`, or `scripts` folders.
5. Keep at least these items from the old storage folder:
   - `SmartArabicGraderDB.sqlite3`
   - `.madar_auth_secret` (preserves existing login tokens until expiry)
   - `original_images`, `processed_images`, and `exam_documents` (preserves answer pages and exam/model-answer attachments)
   - `exports` and `backups` if you want to retain earlier exports and backups
6. Start the new release. On startup, the backend applies additive SQLite migration v3, adding the course catalog and exam-course relationship. Existing records are not replaced.

## Start the new release

From the new project root:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Set-ExecutionPolicy -Scope Process Bypass -Force
.\scripts\start_madar.ps1
```

The startup script opens the login page and chooses the next free Vite port if 5173 is occupied. If it reports that port 8000 is serving another/older Madar instance, close the old Backend terminal and run the script again.

**Do not delete the old project or its storage backup until you have signed in and verified that the existing users, courses, students, exams, and uploaded images are visible in the new release.**
