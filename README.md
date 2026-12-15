# Smart Campus Management System

A modular, role-based web application for managing academic and campus operations across **Admin**, **Faculty**, and **Student** portals. Built as a generic, institution-agnostic academic platform using **Python**, **Flask**, **SQLAlchemy**, **MySQL** (with local **SQLite** fallback), **Bootstrap 5**, **Chart.js**, and **scikit-learn**.

---

## Objectives & Overview

- Provide a unified portal for campus administration, attendance, assessments, assignments, study materials, notices, complaints, timetables, and academic analytics.
- Enforce server-side role-based access control and Admin-controlled account provisioning without self-registration.
- Implement VTU 2022 scheme academic grading and credit-weighted SGPA calculations alongside separate rule-based early academic support alerts.
- Keep experimental machine learning (`ml_experiments/`) isolated from official marks and dashboards until validated on real institutional records.

---

## Technology Stack

- **Backend**: Python, Flask (modular Blueprints), Flask-Login, Flask-WTF, Werkzeug, SQLAlchemy
- **Database**: MySQL 8.0+ (`mysql-connector-python` / `PyMySQL`), with SQLite (`instance/smart_campus.db`) local fallback
- **Frontend**: HTML5, CSS3, JavaScript, Bootstrap 5, Bootstrap Icons, Chart.js
- **Document Processing & Exports**: `openpyxl`, `python-docx`, `pypdf`, `python-dateutil`, `python-dotenv`
- **ML Experiments & Testing**: `pandas`, `numpy`, `scikit-learn`, `pytest`

---

## Implemented Modules & Features

### 1. Security & Authentication
- Admin-controlled Student and Faculty provisioning (no self-registration).
- Password hashing with Werkzeug (`generate_password_hash` / `check_password_hash`).
- Server-side role decorators (`@admin_required`, `@faculty_required`, `@student_required`, `@role_required`) and mid-session deactivation enforcement.
- Flask-WTF CSRF protection, HTTP-only `Lax` session cookies, safe redirect checks, authorized file downloads, and configurable institution branding (name, short name, tagline, logo, alert thresholds).

### 2. Admin Module
- **Dashboard**: Counts of students, faculty, departments, active courses, subjects, conducted sessions, overall attendance %, pending complaints, important notices, upcoming deadlines, and department breakdown chart.
- **User Management**: Create, search/filter, edit, activate/deactivate, reset passwords for, and safely delete Student and Faculty accounts.
- **Academic Configuration**: Manage Departments, Academic Years, Semesters (1st–8th), Sections, Courses, Subjects (including VTU `evaluation_scheme` and `see_required`), Faculty Subject Assignments, Student Enrollments, VC Attendance Condonation (`75%–84.99%`), and Non-Credit Activity completion status.
- **Timetable & Academic Calendar**: Manual slot creation with overlap/faculty/room conflict checks, CSV/XLSX bulk import with per-row error reporting, faculty change request review, and Academic Calendar events.
- **Reports & Exports**: CSV and Excel (`.xlsx`) downloads for Attendance, Marks, Department Performance, Faculty Assignments, Complaints, and Rule-Based Academic Progress.

### 3. Faculty Module
- **Dashboard**: Assigned subjects/classes, today's schedule, pending assignment reviews, recent attendance sessions, and rule-based low-attendance/marks counts.
- **Attendance Management**: Individual marking and bulk "Mark All Present" mode, **Cancelled** session marking (excluded from conducted totals), duplicate-date prevention, authorized edits, and automatic low-attendance notifications.
- **Marks Management**: Enter/edit assessment marks (with `math.isfinite()` validation and locking) plus assessment-level special status codes (`AB`, `IC`, `W`, `AU`).
- **Assignments & Study Materials**: Create assignments, review/grade submissions, track late submissions, upload PDF/DOC/DOCX/PPT/PPTX materials or validated `http`/`https` links.
- **Class Performance & Analytics**: Subject-wise student attendance/marks comparison charts, safe `N/A` display for special-status-only records, and deterministic Rule-Based Academic Alerts.

### 4. Student Module
- **Dashboard**: Overall attendance, overall numerical marks %, current-semester VTU SGPA (isolated strictly to the student's current semester, showing `Provisional` or `SGPA N/A` where appropriate), today's classes, pending assignments, notices, deadlines, and rule-based support alerts.
- **Attendance & Marks**: Subject-wise attendance percentages, session history, shortage indicators, subject marks chart, detailed assessment records, and a semester-wise **VTU 2022 Scheme Grade Card & SGPA**.
- **Assignments, Materials, Notices & Complaints**: Text/file assignment submissions with deadline enforcement, material downloads, category-filtered notices, complaint submission/tracking with attachment support, and in-app notification inbox.

### 5. VTU 2022 Grading, SGPA & Special Statuses (`services/vtu_grading_service.py`)
Implements the VTU B.E./B.Tech. 2022 Regulations and Revised CIE/SEE Circular (13 June 2023):
- **Regular Theory (2/3-credit & 1-credit 50-MCQ SEE)**: `IAT >= 10/25`, `CCA >= 10/25`, Total CIE `>= 20/50`, SEE `>= 18/50` (scaled from 100 or 50 MCQ), combined `>= 40/100`.
- **IPCC (3- or 4-credit Integrated Courses)**: Separate component minimums — Theory IA (`>= 6/15`), Theory CCA (`>= 4/10`), Theory CIE (`>= 10/25`), Practical Record (`>= 6/15`), Practical Test (`>= 4/10`), Practical CIE (`>= 10/25`), Total CIE `>= 20/50`, SEE `>= 18/50`, combined `>= 40/100`. Legacy unsplit `practical_cie` on IPCC remains `PENDING` with a diagnostic note rather than fabricating split marks.
- **Standalone Practical (Annexure VI Clause A6.1.3)**: `60:40` CIE split (`30` record + `20` test = `50`, general CIE `>= 20/50`) and SEE scaled from 100 (`>= 18/50`), plus safe evaluation of unsplit legacy `practical_cie` standalone lab records.
- **CIE-Only & Non-Credit Mandatory Courses**: Supports `see_required=False` (Clause `22OB 6.1(3)`) graded purely on CIE, and `non_credit` courses evaluated via attendance (`>= 75%`) and activity completion (`PP` / `NP` / `AU`), excluded from SGPA.
- **Attendance, Condonation & `DX`**: Enforces `>= 85%` normal attendance (`75%–<85%` eligible only with VC condonation approval; `< 75%` or CIE failure yields `DX` per Clause `22OB 3.7` & `6.3(7)`).
- **Special Statuses & SGPA**:
  - `AB` on `SEE` carries `0` grade points and is included in the SGPA denominator; `AB` on IA/CCA/practical CIE assessments counts as `0` marks for that specific component without overwriting the subject grade.
  - `F` carries `0` grade points and is included in the SGPA denominator.
  - `PP`, `NP`, `AU`, `IC`, `W`, and `PENDING` are excluded from the SGPA denominator; `IC`, `W`, `PENDING`, and `DX` flag the SGPA as **Provisional**.
  - When zero eligible credits exist in the denominator, `calculate_sgpa()` returns `None` (`SGPA: Unavailable` / `SGPA N/A`) instead of `0.00`.
  - Under the documented `22OB 6.2` vs. `22OB 6.6` ambiguity, `DX` credits are excluded by default (`include_dx_in_sgpa=False`).
  - Exact percentages are preserved without premature rounding (e.g., `89.5%` maps to `A+`, not `O`).

### 6. AI-Powered Smart Notice Analyzer (`services/notice_analyzer.py`)
- Uses local, zero-cost text extraction (`pypdf`, `python-docx`, `python-dateutil`, regex) with no paid external APIs.
- Detects dynamic DB departments, semester, section, category, priority (`High Priority`, `Medium Priority`, `General`), dates/deadlines, and action items with confidence scores and notes.
- Always saves analyzed notices as `draft`; distribution requires explicit Admin review and approval.

### 7. Machine Learning Experiments (`ml_experiments/`)
- Kept strictly separate from live dashboards, official marks, and VTU grading.
- Evaluates **3 base regression algorithms** (`LinearRegression`, `DecisionTreeRegressor`, `RandomForestRegressor`) plus **4 `VotingRegressor` ensembles** across **4 feature sets** (`28` models total) to predict `Actual_SEE_Marks` (`0–50`) on a **synthetic** VTU-oriented dataset (`Smart_Campus_VTU_Student_Subject_Dataset_3000.csv`: `3,000` records, `300` students, `20` subjects).
- Uses student-wise `GroupShuffleSplit` (`210` training / `45` validation / `45` testing students, zero student overlap), selecting **Experiment C – Linear Regression + Random Forest** by validation RMSE (`445`-record unseen test set: `MAE 4.4317`, `RMSE 5.5943`, `R² 0.4456`, secondary category accuracy `62.92%`).
- **Important Limitation**: The dataset is completely synthetic and not collected from real VTU college examinations. These experimental results do **not** represent proven or validated real-world VTU student performance. See [`ml_experiments/README.md`](ml_experiments/README.md) for full details.

---

## Project Structure

```text
smart-campus-management-system/
├── app.py
├── config.py
├── requirements.txt
├── .env.example
├── README.md
├── database/
│   ├── schema.sql
│   ├── db.py
│   ├── models.py
│   └── init_db.py
├── routes/
│   ├── auth.py
│   ├── admin.py
│   ├── student.py
│   ├── faculty.py
│   ├── attendance.py
│   ├── marks.py
│   ├── assignments.py
│   ├── materials.py
│   ├── notices.py
│   ├── complaints.py
│   ├── timetable.py
│   ├── analytics.py
│   └── notifications.py
├── services/
│   ├── security_utils.py
│   ├── notice_analyzer.py
│   ├── attendance_service.py
│   ├── marks_service.py
│   ├── vtu_grading_service.py
│   └── notification_service.py
├── ml_experiments/
│   ├── README.md
│   ├── inspect_dataset.py
│   ├── preprocess.py
│   ├── train_models.py
│   ├── evaluate_models.py
│   ├── test_cases.py
│   └── predictor.py
├── templates/
├── static/
└── tests/
    ├── conftest.py
    ├── test_admin_crud.py
    ├── test_assignments.py
    ├── test_attendance.py
    ├── test_auth.py
    ├── test_complaints.py
    ├── test_dashboards_and_edge_cases.py
    ├── test_marks_status_handling.py
    ├── test_notices.py
    ├── test_permissions.py
    ├── test_timetable_and_ml.py
    └── test_vtu_grading_and_sgpa.py
```

---

## Setup & Running Instructions

### 1. Create Virtual Environment & Install Dependencies
```powershell
cd smart-campus-management-system
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and set your environment values:
- Set a strong random `SECRET_KEY`.
- Configure `INITIAL_ADMIN_EMAIL`, `INITIAL_ADMIN_NAME`, and `INITIAL_ADMIN_PASSWORD` (minimum 8 characters) if seeding the initial admin from environment variables.

### 3. Database Setup (MySQL Primary / SQLite Fallback)

#### Option A: MySQL (Recommended for Deployment)
1. Ensure MySQL Server 8.0+ is running.
2. Import the relational schema:
   ```bash
   mysql -u root -p < database/schema.sql
   ```
3. In `.env`, configure:
   ```env
   DB_BACKEND=mysql
   MYSQL_HOST=localhost
   MYSQL_PORT=3306
   MYSQL_USER=root
   MYSQL_PASSWORD=your_mysql_password
   MYSQL_DATABASE=smart_campus_db
   ```

#### Option B: SQLite Fallback (Local Development)
In `.env`, set:
```env
DB_BACKEND=sqlite
```
*(Stores the database in `instance/smart_campus.db` using the same SQLAlchemy models.)*

### 4. Initialize Database & Create Initial Admin
```powershell
# Initialize schema, VTU columns, and reference data:
python -m database.init_db

# Initialize and create the initial Admin user (reads .env or prompts interactively):
python -m database.init_db --create-admin
```
*(This reads `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` from `.env` or prompts interactively if omitted.)*
The initial reference data includes CSE, ADE, EC, EEE, and CV departments for the User Management department filter.


### 5. Run the Application
```powershell
python app.py
```
Open `http://127.0.0.1:5000` in your browser (internet access is required for Bootstrap 5, Bootstrap Icons, and Chart.js CDN assets in `templates/base.html`) and sign in with your Admin credentials.

---

## Automated Testing & Dependency Verification

Run dependency verification and the complete automated test suite (runs on isolated in-memory SQLite `TestConfig` without touching live database files):

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -v
```
