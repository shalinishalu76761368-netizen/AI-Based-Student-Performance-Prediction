# AI-Based Student Performance Prediction System

Database-backed Flask academic analytics for student records, marks, attendance, reports, announcements, and carefully evaluated machine-learning predictions.

## Run locally

Use Python 3.10 or newer. In PowerShell, create and activate a virtual environment, then install dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Existing installation

Keep the current `instance\academic_analytics.db` file and administrator credentials. Back up the database, then apply the schema upgrade. It preserves existing records and makes the legacy student email field optional:

```powershell
$backup = ".\instance\academic_analytics.pre-upgrade.$(Get-Date -Format yyyyMMddHHmmssfff).$([guid]::NewGuid().ToString('N').Substring(0,8)).db"
Copy-Item -LiteralPath .\instance\academic_analytics.db -Destination $backup -NoClobber
flask --app app upgrade-db
flask --app app run --host 127.0.0.1 --port 5050
```

Open http://127.0.0.1:5050. Do not run `init-db` on an existing installation; it is only for a new, empty database. The live database is stored at `instance\academic_analytics.db`. Set `DATABASE_URL` to use another SQLAlchemy database URI.

### New installation

Only for a new, empty installation, configure an administrator and initialize the database:

```powershell
$env:ADMIN_USERNAME = "admin"
$env:ADMIN_PASSWORD = "Choose-A-Strong-Password"
$env:SECRET_KEY = "replace-with-a-long-random-secret"
flask --app app init-db
flask --app app run --host 127.0.0.1 --port 5050
```

## Modules

- Separate `/admin/login` and `/student/login` portals, plus the compatible combined `/login` route; hashed passwords, role-protected routes, user activation, and password changes.
- Student self-registration at `/student/register` using student name, USN / Student ID, and password only. USNs are unique, passwords are hashed, and new accounts can sign in to their own academic portal.
- Student and subject CRUD, duplicate checks, searchable/filterable student records, profiles, hashed student credentials, and a student portal for marks, attendance, and announcements.
- Marks and attendance entry/editing with server-side validation and database-backed summaries.
- Dashboard and responsive Chart.js analytics based on saved records. Student charts and marks are scoped to the signed-in student's own data.
- Scikit-learn predictions trained on actual marks and attendance. Evaluation metrics are computed from a student-grouped held-out test split and are withheld until sufficient valid records are available.
- CSV academic reports and individual student PDF reports. CSV exports use unique names under `instance\exports`; source CSV uploads are read-only and never overwritten.
- Admin CSV imports for students, marks, and attendance. Required headers are shown in Student Reports and are case-insensitive. Existing records are matched by USN or USN + subject code. Newly imported student accounts are inactive until an admin sets a password and activates them.
- Import/update history and a `weekly-maintenance` command that writes uniquely named SQLite, student CSV, and academic CSV backups under `instance\backups`.
- Targeted or campus-wide in-app notifications, academic events, and recent administrator activity.

### Weekly backups on Windows

Run `.\setup_weekly_task.ps1` once from PowerShell in this project folder to register a Sunday 03:00 Task Scheduler job for the current Windows user. It invokes the `weekly-maintenance` Flask CLI command using the selected `python` command. To run a backup immediately:

```powershell
flask --app app weekly-maintenance
```

The job requires the same Python environment and dependencies used to run Flask. If `python` resolves to another interpreter, edit the `$python` selection in `setup_weekly_task.ps1` before registering it.

### Supported CSV headers

- Students: `USN, Full Name, Department, Semester, Section`; optional `Email, Phone, DOB` (`YYYY-MM-DD`).
- Marks: `USN, Subject Code, Internal Marks, Assignment Marks, Exam Marks`; optional `Study Hours`.
- Attendance: `USN, Subject Code, Present, Total Classes`.

Imports validate subject mark maxima, attendance bounds, unknown identifiers, duplicates, and uniqueness of optional imported email values. Each import is committed atomically; rejected rows and reasons are recorded in the update history. The SQLite database is the source of truth; weekly CSV files are snapshots, not a mutable mirror.

## Notes

Configure HTTPS, a strong `SECRET_KEY`, regular database backups, external mail/SMS delivery if required, retention policies, and production WSGI hosting before deployment with real student data. Notifications are delivered to the in-app student portal; external email/SMS delivery is not configured.
