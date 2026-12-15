
"""Database initialization and secure initial Admin setup script.

Usage:
    python -m database.init_db
    python -m database.init_db --create-admin
"""

import argparse
import getpass
import os
import sys
from datetime import date, datetime, timedelta

from flask import Flask
from sqlalchemy import inspect, text

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import Config
from database.db import db
from database.models import (
    AcademicCalendar,
    AcademicYear,
    Assessment,
    AssessmentType,
    Course,
    Department,
    FacultyProfile,
    FacultySubjectAssignment,
    InstitutionSettings,
    Role,
    Section,
    Semester,
    StudentEnrollment,
    StudentProfile,
    Subject,
    User,
)


def create_init_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    return app


def ensure_vtu_schema() -> None:
    """Safely add VTU 2022 grading columns to existing tables without data loss."""
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())

    alter_statements = []
    if "subjects" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("subjects")}
        if "evaluation_scheme" not in cols:
            alter_statements.append(
                "ALTER TABLE subjects ADD COLUMN evaluation_scheme VARCHAR(30) NOT NULL DEFAULT 'regular_theory'"
            )
        if "see_required" not in cols:
            alter_statements.append(
                "ALTER TABLE subjects ADD COLUMN see_required BOOLEAN NOT NULL DEFAULT 1"
            )

    if "student_enrollments" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("student_enrollments")}
        if "attendance_condoned" not in cols:
            alter_statements.append(
                "ALTER TABLE student_enrollments ADD COLUMN attendance_condoned BOOLEAN NOT NULL DEFAULT 0"
            )
        if "condonation_remarks" not in cols:
            alter_statements.append(
                "ALTER TABLE student_enrollments ADD COLUMN condonation_remarks VARCHAR(255) DEFAULT NULL"
            )
        if "activity_completed" not in cols:
            alter_statements.append(
                "ALTER TABLE student_enrollments ADD COLUMN activity_completed BOOLEAN DEFAULT NULL"
            )

    if "assessments" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("assessments")}
        if "vtu_component" not in cols:
            alter_statements.append(
                "ALTER TABLE assessments ADD COLUMN vtu_component VARCHAR(40) DEFAULT NULL"
            )

    if "student_marks" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("student_marks")}
        if "status_code" not in cols:
            alter_statements.append(
                "ALTER TABLE student_marks ADD COLUMN status_code VARCHAR(10) DEFAULT NULL"
            )

    for stmt in alter_statements:
        db.session.execute(text(stmt))
    if alter_statements:
        db.session.commit()


def seed_reference_data() -> None:
    """Create essential roles, default institution settings, and academic reference data."""
    roles = [
        ("admin", "System Administrator with full campus management privileges"),
        ("faculty", "Teaching staff managing classes, attendance, marks, materials, and assignments"),
        ("student", "Enrolled student accessing academics, attendance, marks, notices, and complaints"),
    ]
    for name, desc in roles:
        if not Role.query.filter_by(name=name).first():
            db.session.add(Role(name=name, description=desc))

    departments = [
        ("CSE", "Computer Science and Engineering"),
        ("ADE", "Artificial Intelligence and Data Engineering"),
        ("EC", "Electronics and Communication Engineering"),
        ("EEE", "Electrical and Electronics Engineering"),
        ("CV", "Civil Engineering"),
    ]
    for code, name in departments:
        if not Department.query.filter_by(code=code).first():
            db.session.add(Department(code=code, name=name))

    if not InstitutionSettings.query.first():
        db.session.add(
            InstitutionSettings(
                institution_name="Smart Campus Management System",
                institution_short_name="SCMS",
                institution_tagline="Unified Academic & Campus Operations Portal",
                attendance_threshold=75.0,
                low_marks_threshold=40.0,
                low_subjects_threshold=2,
            )
        )

    for num in range(1, 9):
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(num, "th")
        if not Semester.query.filter_by(number=num).first():
            db.session.add(Semester(number=num, name=f"{num}{suffix} Semester", is_active=True))

    for sec_name in ["A", "B", "C"]:
        if not Section.query.filter_by(name=sec_name).first():
            db.session.add(Section(name=sec_name, capacity=60, is_active=True))

    default_assessment_types = [
        ("Internal Assessment", "Periodic internal evaluation test", 30.0),
        ("Assignment", "Course assignment evaluation", 10.0),
        ("Practical Assessment", "Laboratory / practical evaluation", 25.0),
        ("Semester Examination", "End-semester examination", 100.0),
    ]
    for name, desc, max_m in default_assessment_types:
        if not AssessmentType.query.filter_by(name=name).first():
            db.session.add(AssessmentType(name=name, description=desc, default_max_marks=max_m))

    db.session.commit()


def create_initial_admin(email: str = None, full_name: str = None, password: str = None) -> User:
    """Create an initial Admin user from parameters, environment variables, or CLI prompt."""
    seed_reference_data()
    admin_role = Role.query.filter_by(name="admin").first()

    resolved_email = (email or os.getenv("INITIAL_ADMIN_EMAIL", "")).strip().lower()
    resolved_name = (full_name or os.getenv("INITIAL_ADMIN_NAME", "")).strip()
    resolved_password = password or os.getenv("INITIAL_ADMIN_PASSWORD", "")

    if not resolved_email:
        resolved_email = input("Enter initial Admin email: ").strip().lower()
    if not resolved_name:
        if resolved_password:
            resolved_name = "System Administrator"
        else:
            resolved_name = input("Enter initial Admin full name [System Administrator]: ").strip() or "System Administrator"
    if not resolved_password:
        resolved_password = getpass.getpass("Enter initial Admin password (min 8 chars): ")
        confirm = getpass.getpass("Confirm initial Admin password: ")
        if resolved_password != confirm:
            raise ValueError("Passwords do not match.")

    if len(resolved_password) < 8:
        raise ValueError("Admin password must be at least 8 characters long.")

    existing = User.query.filter_by(email=resolved_email).first()
    if existing:
        if existing.role_id != admin_role.id:
            raise ValueError(f"User {resolved_email} exists with a non-admin role.")
        print(f"Admin user '{resolved_email}' already exists.")
        return existing

    admin_user = User(
        email=resolved_email,
        full_name=resolved_name,
        role_id=admin_role.id,
        is_active=True,
    )
    admin_user.set_password(resolved_password)
    db.session.add(admin_user)
    db.session.commit()
    print(f"Created initial Admin user: {resolved_email}")
    return admin_user


def main():
    parser = argparse.ArgumentParser(description="Initialize Smart Campus database.")
    parser.add_argument("--create-admin", action="store_true", help="Create initial Admin account")
    parser.add_argument("--email", help="Admin email (optional, falls back to INITIAL_ADMIN_EMAIL)")
    parser.add_argument("--name", help="Admin full name")
    parser.add_argument("--password", help="Admin password (avoid passing on shared shell)")
    args = parser.parse_args()

    app = create_init_app()
    with app.app_context():
        db.create_all()
        ensure_vtu_schema()
        seed_reference_data()
        print("Database tables and reference data initialized.")
        if args.create_admin:
            create_initial_admin(email=args.email, full_name=args.name, password=args.password)


if __name__ == "__main__":
    main()
