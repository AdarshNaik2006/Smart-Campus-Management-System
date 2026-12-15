import csv
import io
from datetime import date, datetime
from flask import Blueprint, Response, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError
import openpyxl

from database.db import db
from database.models import (
    AcademicYear,
    Announcement,
    Assessment,
    AssessmentType,
    AttendanceRecord,
    AttendanceSession,
    Complaint,
    Course,
    Department,
    FacultyProfile,
    FacultySubjectAssignment,
    InstitutionSettings,
    Role,
    Section,
    Semester,
    StudentEnrollment,
    StudentMark,
    StudentProfile,
    Subject,
    User,
)
from services.attendance_service import get_attendance_threshold, get_student_attendance_summary
from services.marks_service import evaluate_rule_based_student_support, get_student_marks_summary
from services.security_utils import admin_required, save_uploaded_file
from services.vtu_grading_service import EVALUATION_SCHEMES

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@login_required
@admin_required
def dashboard():
    today = date.today()
    total_students = StudentProfile.query.count()
    total_faculty = FacultyProfile.query.count()
    total_departments = Department.query.filter_by(is_active=True).count()
    total_subjects = Subject.query.filter_by(is_active=True).count()
    total_courses = Course.query.filter_by(is_active=True).count()

    # Attendance overview across non-cancelled sessions
    conducted_sessions = AttendanceSession.query.filter_by(is_cancelled=False).count()
    total_att_records = (
        AttendanceRecord.query.join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .filter(AttendanceSession.is_cancelled.is_(False))
        .count()
    )
    present_att_records = (
        AttendanceRecord.query.join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .filter(AttendanceSession.is_cancelled.is_(False), AttendanceRecord.status == "Present")
        .count()
    )
    overall_attendance_pct = round((present_att_records / total_att_records) * 100.0, 1) if total_att_records else 0.0

    pending_complaints = Complaint.query.filter(
        Complaint.status.in_(["Submitted", "Under Review", "Assigned", "In Progress"])
    ).count()

    important_notices = (
        Announcement.query.filter(
            Announcement.status == "published",
            (Announcement.is_important.is_(True)) | (Announcement.priority == "High Priority"),
        )
        .order_by(Announcement.publish_date.desc())
        .limit(5)
        .all()
    )

    upcoming_deadlines = (
        Announcement.query.filter(
            Announcement.status == "published",
            Announcement.deadline_date.isnot(None),
            Announcement.deadline_date >= today,
        )
        .order_by(Announcement.deadline_date.asc())
        .limit(5)
        .all()
    )

    draft_notices_count = Announcement.query.filter_by(status="draft").count()

    # Department breakdown for Chart.js
    depts = Department.query.filter_by(is_active=True).order_by(Department.code).all()
    dept_labels = [d.code for d in depts]
    dept_student_counts = [StudentProfile.query.filter_by(department_id=d.id).count() for d in depts]

    return render_template(
        "admin/dashboard.html",
        total_students=total_students,
        total_faculty=total_faculty,
        total_departments=total_departments,
        total_subjects=total_subjects,
        total_courses=total_courses,
        conducted_sessions=conducted_sessions,
        overall_attendance_pct=overall_attendance_pct,
        pending_complaints=pending_complaints,
        important_notices=important_notices,
        upcoming_deadlines=upcoming_deadlines,
        draft_notices_count=draft_notices_count,
        dept_labels=dept_labels,
        dept_student_counts=dept_student_counts,
    )


@admin_bp.route("/settings", methods=["GET", "POST"])
@login_required
@admin_required
def settings():
    inst = InstitutionSettings.query.first()
    if not inst:
        inst = InstitutionSettings()
        db.session.add(inst)
        db.session.commit()

    if request.method == "POST":
        inst.institution_name = request.form.get("institution_name", "").strip() or "Smart Campus Management System"
        inst.institution_short_name = request.form.get("institution_short_name", "").strip() or "SCMS"
        inst.institution_tagline = request.form.get("institution_tagline", "").strip()
        try:
            att_t = float(request.form.get("attendance_threshold", 75.0))
            marks_t = float(request.form.get("low_marks_threshold", 40.0))
            subj_t = int(request.form.get("low_subjects_threshold", 2))
        except ValueError:
            flash("Numeric thresholds must be valid numbers.", "danger")
            return redirect(url_for("admin.settings"))

        if not (0 <= att_t <= 100) or not (0 <= marks_t <= 100) or subj_t < 1:
            flash("Percentages must be between 0 and 100, and low subjects threshold must be at least 1.", "danger")
            return redirect(url_for("admin.settings"))

        inst.attendance_threshold = att_t
        inst.low_marks_threshold = marks_t
        inst.low_subjects_threshold = subj_t

        logo_file = request.files.get("logo")
        if logo_file and logo_file.filename:
            try:
                rel_path, _, _ = save_uploaded_file(
                    logo_file, "logos", current_app.config["ALLOWED_LOGO_EXTENSIONS"]
                )
                if rel_path:
                    inst.logo_path = rel_path.replace("logos/", "")
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("admin.settings"))

        db.session.commit()
        flash("Institution settings updated successfully.", "success")
        return redirect(url_for("admin.settings"))

    return render_template("admin/settings.html", inst=inst)


@admin_bp.route("/users", methods=["GET"])
@login_required
@admin_required
def users():
    q = request.args.get("q", "").strip()
    role_filter = request.args.get("role", "").strip()
    dept_filter = request.args.get("department_id", type=int)
    sem_filter = request.args.get("semester_id", type=int)
    sec_filter = request.args.get("section_id", type=int)
    status_filter = request.args.get("status", "").strip()

    query = User.query.join(Role, User.role_id == Role.id)
    if q:
        like_q = f"%{q}%"
        query = query.filter((User.full_name.ilike(like_q)) | (User.email.ilike(like_q)))
    if role_filter:
        query = query.filter(Role.name == role_filter)
    if status_filter == "active":
        query = query.filter(User.is_active.is_(True))
    elif status_filter == "inactive":
        query = query.filter(User.is_active.is_(False))

    users_list = query.order_by(User.created_at.desc()).all()

    # Apply academic profile filters when specified
    filtered_users = []
    for u in users_list:
        if dept_filter:
            u_dept = u.student_profile.department_id if u.student_profile else (u.faculty_profile.department_id if u.faculty_profile else None)
            if u_dept != dept_filter:
                continue
        if sem_filter:
            if not u.student_profile or u.student_profile.semester_id != sem_filter:
                continue
        if sec_filter:
            if not u.student_profile or u.student_profile.section_id != sec_filter:
                continue
        filtered_users.append(u)

    return render_template(
        "admin/users.html",
        users=filtered_users,
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        sections=Section.query.filter_by(is_active=True).order_by(Section.name).all(),
        courses=Course.query.filter_by(is_active=True).order_by(Course.code).all(),
        academic_years=AcademicYear.query.order_by(AcademicYear.name.desc()).all(),
        filters={
            "q": q,
            "role": role_filter,
            "department_id": dept_filter,
            "semester_id": sem_filter,
            "section_id": sec_filter,
            "status": status_filter,
        },
    )


@admin_bp.route("/users/create-student", methods=["POST"])
@login_required
@admin_required
def create_student():
    email = request.form.get("email", "").strip().lower()
    full_name = request.form.get("full_name", "").strip()
    phone = request.form.get("phone", "").strip()
    password = request.form.get("password", "")
    roll_number = request.form.get("roll_number", "").strip().upper()
    department_id = request.form.get("department_id", type=int)
    course_id = request.form.get("course_id", type=int)
    semester_id = request.form.get("semester_id", type=int)
    section_id = request.form.get("section_id", type=int)
    academic_year_id = request.form.get("academic_year_id", type=int)
    admission_year = request.form.get("admission_year", type=int)

    if not all([email, full_name, password, roll_number, department_id, semester_id, section_id]):
        flash("All required student fields must be provided.", "danger")
        return redirect(url_for("admin.users"))

    if len(password) < 8:
        flash("Password must be at least 8 characters long.", "danger")
        return redirect(url_for("admin.users"))

    if User.query.filter_by(email=email).first():
        flash(f"A user with email '{email}' already exists.", "danger")
        return redirect(url_for("admin.users"))

    if StudentProfile.query.filter_by(roll_number=roll_number).first():
        flash(f"Roll number '{roll_number}' is already registered.", "danger")
        return redirect(url_for("admin.users"))

    student_role = Role.query.filter_by(name="student").first()
    user = User(email=email, full_name=full_name, phone=phone or None, role_id=student_role.id, is_active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    profile = StudentProfile(
        user_id=user.id,
        roll_number=roll_number,
        department_id=department_id,
        course_id=course_id,
        semester_id=semester_id,
        section_id=section_id,
        academic_year_id=academic_year_id,
        admission_year=admission_year,
    )
    db.session.add(profile)
    db.session.commit()
    flash(f"Student account '{full_name}' ({roll_number}) created successfully.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/create-faculty", methods=["POST"])
@login_required
@admin_required
def create_faculty():
    email = request.form.get("email", "").strip().lower()
    full_name = request.form.get("full_name", "").strip()
    phone = request.form.get("phone", "").strip()
    password = request.form.get("password", "")
    employee_id = request.form.get("employee_id", "").strip().upper()
    department_id = request.form.get("department_id", type=int)
    designation = request.form.get("designation", "").strip() or "Assistant Professor"
    qualification = request.form.get("qualification", "").strip()
    specialization = request.form.get("specialization", "").strip()

    if not all([email, full_name, password, employee_id, department_id]):
        flash("All required faculty fields must be provided.", "danger")
        return redirect(url_for("admin.users"))

    if len(password) < 8:
        flash("Password must be at least 8 characters long.", "danger")
        return redirect(url_for("admin.users"))

    if User.query.filter_by(email=email).first():
        flash(f"A user with email '{email}' already exists.", "danger")
        return redirect(url_for("admin.users"))

    if FacultyProfile.query.filter_by(employee_id=employee_id).first():
        flash(f"Employee ID '{employee_id}' is already registered.", "danger")
        return redirect(url_for("admin.users"))

    faculty_role = Role.query.filter_by(name="faculty").first()
    user = User(email=email, full_name=full_name, phone=phone or None, role_id=faculty_role.id, is_active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    profile = FacultyProfile(
        user_id=user.id,
        employee_id=employee_id,
        department_id=department_id,
        designation=designation,
        qualification=qualification or None,
        specialization=specialization or None,
    )
    db.session.add(profile)
    db.session.commit()
    flash(f"Faculty account '{full_name}' ({employee_id}) created successfully.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
@admin_required
def edit_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))

    if request.method == "POST":
        user.full_name = request.form.get("full_name", "").strip() or user.full_name
        user.phone = request.form.get("phone", "").strip() or None
        new_email = request.form.get("email", "").strip().lower()
        if new_email and new_email != user.email:
            if User.query.filter(User.email == new_email, User.id != user.id).first():
                flash("Email is already in use by another account.", "danger")
                return redirect(url_for("admin.edit_user", user_id=user.id))
            user.email = new_email

        new_pw = request.form.get("new_password", "").strip()
        if new_pw:
            if len(new_pw) < 8:
                flash("Reset password must be at least 8 characters.", "danger")
                return redirect(url_for("admin.edit_user", user_id=user.id))
            user.set_password(new_pw)

        if user.student_profile:
            sp = user.student_profile
            new_roll = request.form.get("roll_number", sp.roll_number).strip().upper()
            if new_roll != sp.roll_number and StudentProfile.query.filter(StudentProfile.roll_number == new_roll, StudentProfile.id != sp.id).first():
                flash(f"Roll number '{new_roll}' is already assigned to another student.", "danger")
                return redirect(url_for("admin.edit_user", user_id=user.id))
            sp.roll_number = new_roll
            sp.department_id = request.form.get("department_id", type=int) or sp.department_id
            sp.course_id = request.form.get("course_id", type=int)
            sp.semester_id = request.form.get("semester_id", type=int) or sp.semester_id
            sp.section_id = request.form.get("section_id", type=int) or sp.section_id
            sp.academic_year_id = request.form.get("academic_year_id", type=int)
            sp.guardian_name = request.form.get("guardian_name", "").strip() or None
            sp.guardian_phone = request.form.get("guardian_phone", "").strip() or None
            sp.address = request.form.get("address", "").strip() or None

        if user.faculty_profile:
            fp = user.faculty_profile
            new_emp = request.form.get("employee_id", fp.employee_id).strip().upper()
            if new_emp != fp.employee_id and FacultyProfile.query.filter(FacultyProfile.employee_id == new_emp, FacultyProfile.id != fp.id).first():
                flash(f"Employee ID '{new_emp}' is already assigned to another faculty member.", "danger")
                return redirect(url_for("admin.edit_user", user_id=user.id))
            fp.employee_id = new_emp
            fp.department_id = request.form.get("department_id", type=int) or fp.department_id
            fp.designation = request.form.get("designation", "").strip() or fp.designation
            fp.qualification = request.form.get("qualification", "").strip() or None
            fp.specialization = request.form.get("specialization", "").strip() or None
            fp.office_room = request.form.get("office_room", "").strip() or None

        db.session.commit()
        flash("User details updated successfully.", "success")
        return redirect(url_for("admin.users"))

    return render_template(
        "admin/edit_user.html",
        target_user=user,
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        sections=Section.query.filter_by(is_active=True).order_by(Section.name).all(),
        courses=Course.query.filter_by(is_active=True).order_by(Course.code).all(),
        academic_years=AcademicYear.query.order_by(AcademicYear.name.desc()).all(),
    )


@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
@login_required
@admin_required
def toggle_user_status(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))
    if user.id == current_user.id:
        flash("You cannot deactivate your own active Admin account.", "warning")
        return redirect(url_for("admin.users"))
    user.is_active = not user.is_active
    db.session.commit()
    state = "activated" if user.is_active else "deactivated"
    flash(f"User '{user.full_name}' has been {state}.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))
    if user.id == current_user.id:
        flash("You cannot delete your own Admin account.", "warning")
        return redirect(url_for("admin.users"))
    name = user.full_name
    try:
        db.session.delete(user)
        db.session.commit()
        flash(f"User '{name}' deleted.", "info")
    except IntegrityError:
        db.session.rollback()
        flash(
            f"Cannot delete '{name}' because historical academic records (notices, assessments, attendance, or complaint logs) reference this account. Please deactivate the account instead.",
            "warning",
        )
    return redirect(url_for("admin.users"))


@admin_bp.route("/academics")
@login_required
@admin_required
def academics():
    return render_template(
        "admin/academics.html",
        departments=Department.query.order_by(Department.code).all(),
        academic_years=AcademicYear.query.order_by(AcademicYear.start_date.desc()).all(),
        semesters=Semester.query.order_by(Semester.number).all(),
        sections=Section.query.order_by(Section.name).all(),
        courses=Course.query.order_by(Course.code).all(),
        subjects=Subject.query.order_by(Subject.code).all(),
        faculty_list=FacultyProfile.query.join(User).filter(User.is_active.is_(True)).order_by(User.full_name).all(),
        students=StudentProfile.query.join(User).filter(User.is_active.is_(True)).order_by(StudentProfile.roll_number).all(),
        assignments=FacultySubjectAssignment.query.order_by(FacultySubjectAssignment.assigned_at.desc()).all(),
        enrollments=StudentEnrollment.query.order_by(StudentEnrollment.enrolled_at.desc()).limit(100).all(),
        evaluation_schemes=EVALUATION_SCHEMES,
    )


@admin_bp.route("/academics/departments", methods=["POST"])
@login_required
@admin_required
def add_department():
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    desc = request.form.get("description", "").strip()
    if not code or not name:
        flash("Department code and name are required.", "danger")
        return redirect(url_for("admin.academics"))
    if Department.query.filter((Department.code == code) | (Department.name == name)).first():
        flash("Department code or name already exists.", "danger")
        return redirect(url_for("admin.academics"))
    db.session.add(Department(code=code, name=name, description=desc or None))
    db.session.commit()
    flash(f"Department '{code} - {name}' added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/academic-years", methods=["POST"])
@login_required
@admin_required
def add_academic_year():
    name = request.form.get("name", "").strip()
    start_str = request.form.get("start_date", "")
    end_str = request.form.get("end_date", "")
    is_current = bool(request.form.get("is_current"))
    try:
        start_d = datetime.strptime(start_str, "%Y-%m-%d").date()
        end_d = datetime.strptime(end_str, "%Y-%m-%d").date()
    except ValueError:
        flash("Invalid academic year dates.", "danger")
        return redirect(url_for("admin.academics"))
    if AcademicYear.query.filter_by(name=name).first():
        flash("Academic year already exists.", "danger")
        return redirect(url_for("admin.academics"))
    if is_current:
        AcademicYear.query.update({"is_current": False})
    db.session.add(AcademicYear(name=name, start_date=start_d, end_date=end_d, is_current=is_current))
    db.session.commit()
    flash(f"Academic year '{name}' added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/semesters", methods=["POST"])
@login_required
@admin_required
def add_semester():
    num = request.form.get("number", type=int)
    name = request.form.get("name", "").strip()
    if not num or not name:
        flash("Semester number and name are required.", "danger")
        return redirect(url_for("admin.academics"))
    if Semester.query.filter_by(number=num).first():
        flash("Semester number already exists.", "danger")
        return redirect(url_for("admin.academics"))
    db.session.add(Semester(number=num, name=name, is_active=True))
    db.session.commit()
    flash(f"Semester '{name}' added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/sections", methods=["POST"])
@login_required
@admin_required
def add_section():
    name = request.form.get("name", "").strip().upper()
    capacity = request.form.get("capacity", type=int) or 60
    if not name:
        flash("Section name is required.", "danger")
        return redirect(url_for("admin.academics"))
    if Section.query.filter_by(name=name).first():
        flash("Section already exists.", "danger")
        return redirect(url_for("admin.academics"))
    db.session.add(Section(name=name, capacity=capacity, is_active=True))
    db.session.commit()
    flash(f"Section '{name}' added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/courses", methods=["POST"])
@login_required
@admin_required
def add_course():
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    dept_id = request.form.get("department_id", type=int)
    duration_years = request.form.get("duration_years", type=int) or 4
    total_semesters = request.form.get("total_semesters", type=int) or 8
    if not code or not name:
        flash("Course code and name are required.", "danger")
        return redirect(url_for("admin.academics"))
    if Course.query.filter_by(code=code).first():
        flash("Course code already exists.", "danger")
        return redirect(url_for("admin.academics"))
    db.session.add(
        Course(
            code=code,
            name=name,
            department_id=dept_id,
            duration_years=duration_years,
            total_semesters=total_semesters,
        )
    )
    db.session.commit()
    flash(f"Course '{code} - {name}' added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/subjects", methods=["POST"])
@login_required
@admin_required
def add_subject():
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    dept_id = request.form.get("department_id", type=int)
    course_id = request.form.get("course_id", type=int)
    sem_id = request.form.get("semester_id", type=int)
    credits_raw = request.form.get("credits", type=int)
    credits = 4 if credits_raw is None else credits_raw
    subject_type = request.form.get("subject_type", "Theory").strip()
    evaluation_scheme = request.form.get("evaluation_scheme", "regular_theory").strip()
    see_required = request.form.get("see_required", "1") != "0"

    if evaluation_scheme not in EVALUATION_SCHEMES:
        evaluation_scheme = "regular_theory"
    if evaluation_scheme == "non_credit":
        credits = 0
        see_required = False
    elif credits < 0 or credits > 10:
        flash("Subject credits must be between 0 and 10.", "danger")
        return redirect(url_for("admin.academics"))

    if not all([code, name, dept_id, sem_id]):
        flash("Subject code, name, department, and semester are required.", "danger")
        return redirect(url_for("admin.academics"))
    if Subject.query.filter_by(code=code).first():
        flash(f"Subject code '{code}' already exists.", "danger")
        return redirect(url_for("admin.academics"))

    db.session.add(
        Subject(
            code=code,
            name=name,
            department_id=dept_id,
            course_id=course_id,
            semester_id=sem_id,
            credits=credits,
            subject_type=subject_type,
            evaluation_scheme=evaluation_scheme,
            see_required=see_required,
        )
    )
    db.session.commit()
    flash(f"Subject '{code} - {name}' added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/assign-faculty", methods=["POST"])
@login_required
@admin_required
def assign_faculty():
    faculty_id = request.form.get("faculty_id", type=int)
    subject_id = request.form.get("subject_id", type=int)
    section_id = request.form.get("section_id", type=int)
    academic_year_id = request.form.get("academic_year_id", type=int)

    subject = db.session.get(Subject, subject_id) if subject_id else None
    if not all([faculty_id, subject, section_id]):
        flash("Faculty, subject, and section are required.", "danger")
        return redirect(url_for("admin.academics"))

    existing = FacultySubjectAssignment.query.filter_by(
        faculty_id=faculty_id,
        subject_id=subject.id,
        section_id=section_id,
        semester_id=subject.semester_id,
    ).first()
    if existing:
        flash("This faculty assignment already exists.", "warning")
        return redirect(url_for("admin.academics"))

    db.session.add(
        FacultySubjectAssignment(
            faculty_id=faculty_id,
            subject_id=subject.id,
            department_id=subject.department_id,
            semester_id=subject.semester_id,
            section_id=section_id,
            academic_year_id=academic_year_id,
            is_active=True,
        )
    )
    db.session.commit()
    flash("Faculty assigned to subject and section.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/enroll-student", methods=["POST"])
@login_required
@admin_required
def enroll_student():
    student_id = request.form.get("student_id", type=int)
    subject_id = request.form.get("subject_id", type=int)
    academic_year_id = request.form.get("academic_year_id", type=int)

    student = db.session.get(StudentProfile, student_id) if student_id else None
    subject = db.session.get(Subject, subject_id) if subject_id else None
    if not academic_year_id:
        current_ay = AcademicYear.query.filter_by(is_current=True).first() or AcademicYear.query.first()
        academic_year_id = current_ay.id if current_ay else None

    if not all([student, subject, academic_year_id]):
        flash("Student, subject, and academic year are required.", "danger")
        return redirect(url_for("admin.academics"))

    existing = StudentEnrollment.query.filter_by(
        student_id=student.id,
        subject_id=subject.id,
        academic_year_id=academic_year_id,
    ).first()
    if existing:
        flash("Student is already enrolled in this subject.", "warning")
        return redirect(url_for("admin.academics"))

    db.session.add(
        StudentEnrollment(
            student_id=student.id,
            subject_id=subject.id,
            academic_year_id=academic_year_id,
            semester_id=subject.semester_id,
            status="enrolled",
        )
    )
    db.session.commit()
    flash("Student enrolled in subject successfully.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/academic-years/<int:ay_id>/set-current", methods=["POST"])
@login_required
@admin_required
def set_current_academic_year(ay_id):
    ay = db.session.get(AcademicYear, ay_id)
    if not ay:
        flash("Academic year not found.", "danger")
        return redirect(url_for("admin.academics"))
    AcademicYear.query.update({"is_current": False})
    ay.is_current = True
    db.session.commit()
    flash(f"Academic year '{ay.name}' is now marked as current.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/assign-faculty/<int:assignment_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_faculty_assignment(assignment_id):
    assign = db.session.get(FacultySubjectAssignment, assignment_id)
    if assign:
        db.session.delete(assign)
        db.session.commit()
        flash("Faculty subject assignment removed.", "info")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/enroll-student/<int:enrollment_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_student_enrollment(enrollment_id):
    enroll = db.session.get(StudentEnrollment, enrollment_id)
    if enroll:
        db.session.delete(enroll)
        db.session.commit()
        flash("Student enrollment removed.", "info")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/academics/student-course-status", methods=["POST"])
@login_required
@admin_required
def update_student_course_status():
    student_id = request.form.get("student_id", type=int)
    subject_id = request.form.get("subject_id", type=int)
    academic_year_id = request.form.get("academic_year_id", type=int)

    student = db.session.get(StudentProfile, student_id) if student_id else None
    subject = db.session.get(Subject, subject_id) if subject_id else None
    if not academic_year_id:
        current_ay = AcademicYear.query.filter_by(is_current=True).first() or AcademicYear.query.first()
        academic_year_id = current_ay.id if current_ay else None

    if not all([student, subject, academic_year_id]):
        flash("Student, subject, and academic year are required.", "danger")
        return redirect(url_for("admin.academics"))

    attendance_condoned = request.form.get("attendance_condoned") in {"1", "true", "on", "yes"}
    condonation_remarks = request.form.get("condonation_remarks", "").strip() or None
    activity_raw = request.form.get("activity_completed", "").strip()
    if activity_raw == "1":
        activity_completed = True
    elif activity_raw == "0":
        activity_completed = False
    else:
        activity_completed = None

    enroll = StudentEnrollment.query.filter_by(
        student_id=student.id,
        subject_id=subject.id,
        academic_year_id=academic_year_id,
    ).first()
    if not enroll:
        enroll = StudentEnrollment(
            student_id=student.id,
            subject_id=subject.id,
            academic_year_id=academic_year_id,
            semester_id=subject.semester_id,
            status="enrolled",
        )
        db.session.add(enroll)

    enroll.attendance_condoned = attendance_condoned
    enroll.condonation_remarks = condonation_remarks
    enroll.activity_completed = activity_completed
    db.session.commit()
    flash(f"Updated VTU eligibility status for {student.roll_number} in {subject.code}.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/reports")
@login_required
@admin_required
def reports():
    return render_template(
        "admin/reports.html",
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
    )


def _export_rows(headers: list[str], rows: list[list], filename_base: str, fmt: str):
    if fmt == "xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Report"
        ws.append(headers)
        for row in rows:
            ws.append(row)
        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        return Response(
            out.getvalue(),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.xlsx"},
        )

    out_str = io.StringIO()
    writer = csv.writer(out_str)
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(
        out_str.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename_base}.csv"},
    )


@admin_bp.route("/reports/export/<report_type>")
@login_required
@admin_required
def export_report(report_type):
    fmt = request.args.get("format", "csv").lower()
    dept_id = request.args.get("department_id", type=int)

    if report_type == "attendance":
        headers = ["Roll Number", "Student Name", "Department", "Semester", "Section", "Conducted", "Present", "Absent", "Attendance %", "Shortage"]
        query = StudentProfile.query
        if dept_id:
            query = query.filter_by(department_id=dept_id)
        rows = []
        for s in query.order_by(StudentProfile.roll_number).all():
            summary = get_student_attendance_summary(s.id)
            ov = summary["overall"]
            rows.append([
                s.roll_number,
                s.user.full_name,
                s.department.code,
                s.semester.number,
                s.section.name,
                ov["conducted"],
                ov["present"],
                ov["absent"],
                ov["percentage"],
                "Yes" if ov["is_shortage"] else "No",
            ])
        return _export_rows(headers, rows, "student_attendance_report", fmt)

    if report_type == "marks":
        headers = ["Roll Number", "Student Name", "Department", "Semester", "Total Obtained", "Total Max", "Overall %", "Low Subjects Count"]
        query = StudentProfile.query
        if dept_id:
            query = query.filter_by(department_id=dept_id)
        rows = []
        for s in query.order_by(StudentProfile.roll_number).all():
            ms = get_student_marks_summary(s.id)
            rows.append([
                s.roll_number,
                s.user.full_name,
                s.department.code,
                s.semester.number,
                ms["total_obtained"],
                ms["total_max"],
                ms["overall_percentage"],
                ms["low_subject_count"],
            ])
        return _export_rows(headers, rows, "student_marks_report", fmt)

    if report_type == "department_performance":
        headers = ["Department Code", "Department Name", "Total Students", "Total Faculty", "Total Subjects", "Avg Attendance %", "Avg Marks %"]
        rows = []
        for d in Department.query.filter_by(is_active=True).order_by(Department.code).all():
            studs = StudentProfile.query.filter_by(department_id=d.id).all()
            fac_cnt = FacultyProfile.query.filter_by(department_id=d.id).count()
            subj_cnt = Subject.query.filter_by(department_id=d.id).count()
            att_vals = [get_student_attendance_summary(s.id)["overall"]["percentage"] for s in studs if get_student_attendance_summary(s.id)["overall"]["conducted"] > 0]
            mark_vals = [get_student_marks_summary(s.id)["overall_percentage"] for s in studs if get_student_marks_summary(s.id)["total_max"] > 0]
            avg_att = round(sum(att_vals) / len(att_vals), 2) if att_vals else 0.0
            avg_marks = round(sum(mark_vals) / len(mark_vals), 2) if mark_vals else 0.0
            rows.append([d.code, d.name, len(studs), fac_cnt, subj_cnt, avg_att, avg_marks])
        return _export_rows(headers, rows, "department_performance_report", fmt)

    if report_type == "faculty_assignments":
        headers = ["Employee ID", "Faculty Name", "Department", "Subject Code", "Subject Name", "Semester", "Section"]
        rows = []
        for a in FacultySubjectAssignment.query.filter_by(is_active=True).all():
            rows.append([
                a.faculty.employee_id,
                a.faculty.user.full_name,
                a.department.code,
                a.subject.code,
                a.subject.name,
                a.semester.number,
                a.section.name,
            ])
        return _export_rows(headers, rows, "faculty_assignments_report", fmt)

    if report_type == "complaints":
        headers = ["Complaint Code", "Student Roll No", "Student Name", "Category", "Title", "Status", "Assigned To", "Created At", "Due Date"]
        rows = []
        for c in Complaint.query.order_by(Complaint.created_at.desc()).all():
            rows.append([
                c.complaint_code,
                c.student.roll_number,
                c.student.user.full_name,
                c.category,
                c.subject_title,
                c.status,
                c.assigned_to.full_name if c.assigned_to else "Unassigned",
                c.created_at.strftime("%Y-%m-%d %H:%M"),
                c.due_date.isoformat() if c.due_date else "",
            ])
        return _export_rows(headers, rows, "complaints_status_report", fmt)

    if report_type == "academic_progress":
        headers = ["Roll Number", "Student Name", "Department", "Semester", "Attendance %", "Marks %", "Needs Academic Support (Rule-Based)", "Reasons"]
        query = StudentProfile.query
        if dept_id:
            query = query.filter_by(department_id=dept_id)
        rows = []
        for s in query.order_by(StudentProfile.roll_number).all():
            sup = evaluate_rule_based_student_support(s.id)
            rows.append([
                s.roll_number,
                s.user.full_name,
                s.department.code,
                s.semester.number,
                sup["attendance_percentage"],
                sup["marks_percentage"],
                "Yes" if sup["needs_support"] else "No",
                "; ".join(sup["reasons"]),
            ])
        return _export_rows(headers, rows, "academic_progress_report", fmt)

    flash("Unknown report type requested.", "danger")
    return redirect(url_for("admin.reports"))
