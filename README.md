# Smart Campus Management System

A complete, modular, role-based web application for managing academic and campus operations across **Admin**, **Faculty**, and **Student** roles, built with Python, Flask, MySQL (with SQLAlchemy ORM and local SQLite fallback), Bootstrap 5, and Chart.js.

## Features Implemented

### 1. Security & Authentication
- Admin-controlled user provisioning (no self-registration for students or faculty).
- Secure password hashing via Werkzeug (`generate_password_hash` / `check_password_hash`).
- Role-based access control (`@admin_required`, `@faculty_required`, `@student_required`) verified strictly server-side.
- CSRF protection via `Flask-WTF`, secure session cookies, password change, account activation/deactivation, and authorized file downloads.
- Generic, institution-agnostic branding configurable by Admin (Institution Name, Short Name, Tagline, Logo, Academic Thresholds).

### 2. Admin Module
- **Dashboard**: Total students, faculty, departments, active courses, subjects, attendance overview, pending complaints, important notices, upcoming deadlines, and department chart.
- **User Management**: Add, edit, search/filter, activate/deactivate, and delete Student and Faculty accounts.
- **Academic Management**: Configure Departments, Academic Years, Semesters, Sections, Courses, Subjects, Faculty Subject Assignments, and Student Enrollments.
- **Timetable & Calendar**: Create/edit/delete timetables, filter by department/semester/section, bulk import via CSV/Excel with per-row validation, review faculty timetable change requests, and manage Academic Calendar events.
- **Reports & Export**: Downloadable CSV and Excel (`.xlsx`) reports for Student Attendance, Student Marks, Department Performance, Faculty Assignments, Complaint Status, and Academic Progress.

### 3. Faculty Module
- **Dashboard**: Assigned subjects & classes, today's timetable, pending assignment evaluations, recent sessions, rule-based low-attendance/marks alert counts.
- **Attendance Management**:
  - Method 1: Individual Present/Absent selection.
  - Method 2: "Mark All Present" bulk action + quick absentee toggling.
  - Supports marking classes as **Cancelled** (excluded from conducted counts), duplicate prevention, authorized editing, history, and automatic shortage notifications.
- **Marks Management**: Enter and edit marks for Admin-configured assessments (before locking), automatic validation against maximum marks.
- **Assignments & Study Materials**: Create assignments, evaluate submissions (marks + feedback), track late submissions, upload PDF/PPT/PPTX/DOC/DOCX materials or external URLs.
- **Student Performance**: Subject-wise charts and deterministic **Rule-Based Academic Support** alerts.

### 4. Student Module
- **Dashboard**: Attendance percentage, overall marks, today's classes, pending assignments, relevant notices, upcoming deadlines, and rule-based alerts.
- **Attendance & Marks**: Overall & subject-wise attendance, attendance history, shortage alerts, subject-wise marks comparison chart, and detailed assessment breakdown.
- **Assignments & Materials**: Submit text and/or PDF/DOC/DOCX answers (with deadline validation), view marks/feedback, download study materials.
- **Notices & Complaints**: Filterable notice feed, submit complaints with attachments, track complaint status timeline & staff responses.

### 5. AI-Powered Smart Notice Analyzer (Local NLP)
- Extracts text from plain text, `.pdf`, and `.docx` files using local processing (`pypdf`, `python-docx`, `python-dateutil`, regex) with zero paid API dependencies.
- Detects Department (matched dynamically from DB), Semester, Section, Category, Priority (`High Priority` / `Medium Priority` / `General`), Dates/Deadlines, and Action Required with transparent confidence scores & notes.
- **Safety Rule**: Never auto-publishes without Admin review, manual correction support, and explicit approval.

### 6. Machine Learning Experiments (`ml_experiments/`)
- Kept strictly separate from the live application until validated on engineering-college data.
- Compares 5 regression models (`LinearRegression`, `DecisionTreeRegressor`, `RandomForestRegressor`, `SVR`, `KNeighborsRegressor`) on the UCI Student Performance Dataset (`G3`) across two transparent experiments: **with G1/G2** and **without G1/G2**.
- See [`ml_experiments/README.md`](ml_experiments/README.md) for dataset placement and execution steps.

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
```

---

## Setup & Running Instructions

### 1. Create Virtual Environment & Install Dependencies
```bash
cd smart-campus-management-system
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and update values:
```bash
cp .env.example .env
```
- Set a strong `SECRET_KEY`.
- Set `INITIAL_ADMIN_EMAIL`, `INITIAL_ADMIN_NAME`, and `INITIAL_ADMIN_PASSWORD` (min 8 characters).

### 3. Database Setup (MySQL Primary / SQLite Local Fallback)

#### Option A: MySQL (Recommended for Deployment)
1. Ensure MySQL Server 8.0+ is running locally or remotely.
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

#### Option B: SQLite Fallback (When MySQL Server Is Unavailable)
In `.env`, set:
```env
DB_BACKEND=sqlite
```
*(This stores the relational database in `instance/smart_campus.db` using the exact same SQLAlchemy models.)*

### 4. Initialize Database & Create Initial Admin
```bash
python -m database.init_db --create-admin
```
*(This reads `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` from `.env` or prompts interactively if omitted.)*
The initial reference data includes CSE, ADE, EC, EEE, and CV departments for the User Management department filter.

### 5. Run the Application
```bash
python app.py
```
Open `http://127.0.0.1:5000` in your browser and sign in with the Admin credentials you created.

---

## Running Automated Tests
```bash
.\.venv\Scripts\python.exe -m pytest -v
```
