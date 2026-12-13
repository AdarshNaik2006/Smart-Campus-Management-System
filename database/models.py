from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from database.db import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class InstitutionSettings(db.Model):
    __tablename__ = "institution_settings"

    id = db.Column(db.Integer, primary_key=True)
    institution_name = db.Column(
        db.String(200), nullable=False, default="Smart Campus Management System"
    )
    institution_short_name = db.Column(db.String(50), nullable=False, default="SCMS")
    institution_tagline = db.Column(
        db.String(255), default="Unified Academic & Campus Operations Portal"
    )
    logo_path = db.Column(db.String(255), nullable=True)
    attendance_threshold = db.Column(db.Float, nullable=False, default=75.0)
    low_marks_threshold = db.Column(db.Float, nullable=False, default=40.0)
    low_subjects_threshold = db.Column(db.Integer, nullable=False, default=2)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


class Role(db.Model):
    __tablename__ = "roles"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(30), nullable=False, unique=True)
    description = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    users = db.relationship("User", back_populates="role", lazy="dynamic")


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(150), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(30), nullable=True)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    last_login_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    role = db.relationship("Role", back_populates="users")
    student_profile = db.relationship(
        "StudentProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    faculty_profile = db.relationship(
        "FacultyProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    @property
    def role_name(self) -> str:
        return self.role.name if self.role else ""

    @property
    def is_admin(self) -> bool:
        return self.role_name == "admin"

    @property
    def is_faculty(self) -> bool:
        return self.role_name == "faculty"

    @property
    def is_student(self) -> bool:
        return self.role_name == "student"


class Department(db.Model):
    __tablename__ = "departments"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), nullable=False, unique=True)
    name = db.Column(db.String(150), nullable=False, unique=True)
    description = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)


class AcademicYear(db.Model):
    __tablename__ = "academic_years"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(30), nullable=False, unique=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    is_current = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class Semester(db.Model):
    __tablename__ = "semesters"

    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.Integer, nullable=False, unique=True)
    name = db.Column(db.String(50), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Section(db.Model):
    __tablename__ = "sections"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(20), nullable=False, unique=True)
    capacity = db.Column(db.Integer, default=60)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Course(db.Model):
    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), nullable=False, unique=True)
    name = db.Column(db.String(150), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=True)
    duration_years = db.Column(db.Integer, nullable=False, default=4)
    total_semesters = db.Column(db.Integer, nullable=False, default=8)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    department = db.relationship("Department")


class Subject(db.Model):
    __tablename__ = "subjects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), nullable=False, unique=True)
    name = db.Column(db.String(180), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    credits = db.Column(db.Integer, nullable=False, default=4)
    subject_type = db.Column(db.String(30), nullable=False, default="Theory")
    evaluation_scheme = db.Column(db.String(30), nullable=False, default="regular_theory")
    see_required = db.Column(db.Boolean, nullable=False, default=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    department = db.relationship("Department")
    course = db.relationship("Course")
    semester = db.relationship("Semester")


class StudentProfile(db.Model):
    __tablename__ = "student_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    roll_number = db.Column(db.String(50), nullable=False, unique=True)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey("academic_years.id"), nullable=True)
    admission_year = db.Column(db.Integer, nullable=True)
    guardian_name = db.Column(db.String(150), nullable=True)
    guardian_phone = db.Column(db.String(30), nullable=True)
    address = db.Column(db.Text, nullable=True)
    date_of_birth = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="student_profile")
    department = db.relationship("Department")
    course = db.relationship("Course")
    semester = db.relationship("Semester")
    section = db.relationship("Section")
    academic_year = db.relationship("AcademicYear")


class FacultyProfile(db.Model):
    __tablename__ = "faculty_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    employee_id = db.Column(db.String(50), nullable=False, unique=True)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    designation = db.Column(db.String(100), default="Assistant Professor")
    qualification = db.Column(db.String(150), nullable=True)
    specialization = db.Column(db.String(150), nullable=True)
    joining_date = db.Column(db.Date, nullable=True)
    office_room = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="faculty_profile")
    department = db.relationship("Department")


class StudentEnrollment(db.Model):
    __tablename__ = "student_enrollments"
    __table_args__ = (
        db.UniqueConstraint("student_id", "subject_id", "academic_year_id", name="uq_student_subject_ay"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey("academic_years.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="enrolled")
    attendance_condoned = db.Column(db.Boolean, nullable=False, default=False)
    condonation_remarks = db.Column(db.String(255), nullable=True)
    activity_completed = db.Column(db.Boolean, nullable=True)
    enrolled_at = db.Column(db.DateTime, default=utcnow)

    student = db.relationship("StudentProfile")
    subject = db.relationship("Subject")
    academic_year = db.relationship("AcademicYear")
    semester = db.relationship("Semester")


class FacultySubjectAssignment(db.Model):
    __tablename__ = "faculty_subject_assignments"
    __table_args__ = (
        db.UniqueConstraint(
            "faculty_id", "subject_id", "section_id", "semester_id", name="uq_faculty_subject_section"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    faculty_id = db.Column(db.Integer, db.ForeignKey("faculty_profiles.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey("academic_years.id"), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    assigned_at = db.Column(db.DateTime, default=utcnow)

    faculty = db.relationship("FacultyProfile")
    subject = db.relationship("Subject")
    department = db.relationship("Department")
    semester = db.relationship("Semester")
    section = db.relationship("Section")
    academic_year = db.relationship("AcademicYear")


class Timetable(db.Model):
    __tablename__ = "timetables"

    id = db.Column(db.Integer, primary_key=True)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey("academic_years.id"), nullable=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    faculty_id = db.Column(db.Integer, db.ForeignKey("faculty_profiles.id"), nullable=False)
    day_of_week = db.Column(db.String(15), nullable=False)
    start_time = db.Column(db.String(10), nullable=False)
    end_time = db.Column(db.String(10), nullable=False)
    classroom = db.Column(db.String(50), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    department = db.relationship("Department")
    semester = db.relationship("Semester")
    section = db.relationship("Section")
    subject = db.relationship("Subject")
    faculty = db.relationship("FacultyProfile")


class TimetableChangeRequest(db.Model):
    __tablename__ = "timetable_change_requests"

    id = db.Column(db.Integer, primary_key=True)
    timetable_id = db.Column(db.Integer, db.ForeignKey("timetables.id"), nullable=True)
    faculty_id = db.Column(db.Integer, db.ForeignKey("faculty_profiles.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    proposed_day = db.Column(db.String(15), nullable=False)
    proposed_start_time = db.Column(db.String(10), nullable=False)
    proposed_end_time = db.Column(db.String(10), nullable=False)
    proposed_classroom = db.Column(db.String(50), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    admin_remarks = db.Column(db.Text, nullable=True)
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    timetable = db.relationship("Timetable")
    faculty = db.relationship("FacultyProfile")
    department = db.relationship("Department")
    semester = db.relationship("Semester")
    section = db.relationship("Section")
    subject = db.relationship("Subject")
    reviewer = db.relationship("User", foreign_keys=[reviewed_by])


class AttendanceSession(db.Model):
    __tablename__ = "attendance_sessions"
    __table_args__ = (
        db.UniqueConstraint(
            "subject_id", "department_id", "semester_id", "section_id", "session_date",
            name="uq_attendance_session",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    faculty_id = db.Column(db.Integer, db.ForeignKey("faculty_profiles.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False)
    session_date = db.Column(db.Date, nullable=False)
    topic = db.Column(db.String(255), nullable=True)
    is_cancelled = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    subject = db.relationship("Subject")
    faculty = db.relationship("FacultyProfile")
    department = db.relationship("Department")
    semester = db.relationship("Semester")
    section = db.relationship("Section")
    records = db.relationship("AttendanceRecord", back_populates="session", cascade="all, delete-orphan")


class AttendanceRecord(db.Model):
    __tablename__ = "attendance_records"
    __table_args__ = (
        db.UniqueConstraint("student_id", "subject_id", "attendance_date", name="uq_student_subject_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("attendance_sessions.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    attendance_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(15), nullable=False)  # Present / Absent
    marked_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    remarks = db.Column(db.String(255), nullable=True)
    marked_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    session = db.relationship("AttendanceSession", back_populates="records")
    student = db.relationship("StudentProfile")
    subject = db.relationship("Subject")
    marker = db.relationship("User", foreign_keys=[marked_by])


class AssessmentType(db.Model):
    __tablename__ = "assessment_types"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(255), nullable=True)
    default_max_marks = db.Column(db.Float, nullable=False, default=100.0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Assessment(db.Model):
    __tablename__ = "assessments"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    assessment_type_id = db.Column(db.Integer, db.ForeignKey("assessment_types.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey("academic_years.id"), nullable=True)
    max_marks = db.Column(db.Float, nullable=False)
    passing_marks = db.Column(db.Float, nullable=False, default=0.0)
    vtu_component = db.Column(db.String(40), nullable=True)
    assessment_date = db.Column(db.Date, nullable=True)
    is_locked = db.Column(db.Boolean, nullable=False, default=False)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    assessment_type = db.relationship("AssessmentType")
    subject = db.relationship("Subject")
    semester = db.relationship("Semester")
    academic_year = db.relationship("AcademicYear")
    creator = db.relationship("User", foreign_keys=[created_by])


class StudentMark(db.Model):
    __tablename__ = "student_marks"
    __table_args__ = (
        db.UniqueConstraint("assessment_id", "student_id", name="uq_assessment_student"),
    )

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey("assessments.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    marks_obtained = db.Column(db.Float, nullable=False)
    status_code = db.Column(db.String(10), nullable=True)
    remarks = db.Column(db.String(255), nullable=True)
    entered_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    assessment = db.relationship("Assessment")
    student = db.relationship("StudentProfile")
    enterer = db.relationship("User", foreign_keys=[entered_by])


class Assignment(db.Model):
    __tablename__ = "assignments"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=True)
    faculty_id = db.Column(db.Integer, db.ForeignKey("faculty_profiles.id"), nullable=False)
    max_marks = db.Column(db.Float, nullable=False, default=10.0)
    due_date = db.Column(db.DateTime, nullable=False)
    allow_late = db.Column(db.Boolean, nullable=False, default=False)
    attachment_path = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    subject = db.relationship("Subject")
    department = db.relationship("Department")
    semester = db.relationship("Semester")
    section = db.relationship("Section")
    faculty = db.relationship("FacultyProfile")
    submissions = db.relationship("AssignmentSubmission", back_populates="assignment", cascade="all, delete-orphan")


class AssignmentSubmission(db.Model):
    __tablename__ = "assignment_submissions"
    __table_args__ = (
        db.UniqueConstraint("assignment_id", "student_id", name="uq_assignment_student"),
    )

    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey("assignments.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    submission_text = db.Column(db.Text, nullable=True)
    file_path = db.Column(db.String(255), nullable=True)
    original_filename = db.Column(db.String(255), nullable=True)
    submitted_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    is_late = db.Column(db.Boolean, nullable=False, default=False)
    marks_awarded = db.Column(db.Float, nullable=True)
    feedback = db.Column(db.Text, nullable=True)
    evaluated_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    evaluated_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="submitted")

    assignment = db.relationship("Assignment", back_populates="submissions")
    student = db.relationship("StudentProfile")
    evaluator = db.relationship("User", foreign_keys=[evaluated_by])


class StudyMaterial(db.Model):
    __tablename__ = "study_materials"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=True)
    uploaded_by = db.Column(db.Integer, db.ForeignKey("faculty_profiles.id"), nullable=False)
    material_type = db.Column(db.String(20), nullable=False, default="file")
    file_path = db.Column(db.String(255), nullable=True)
    original_filename = db.Column(db.String(255), nullable=True)
    file_ext = db.Column(db.String(20), nullable=True)
    external_url = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    subject = db.relationship("Subject")
    department = db.relationship("Department")
    semester = db.relationship("Semester")
    section = db.relationship("Section")
    faculty = db.relationship("FacultyProfile")


class Announcement(db.Model):
    __tablename__ = "announcements"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    content = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(50), nullable=False, default="General")
    priority = db.Column(db.String(30), nullable=False, default="General")
    is_important = db.Column(db.Boolean, nullable=False, default=False)
    attachment_path = db.Column(db.String(255), nullable=True)
    original_filename = db.Column(db.String(255), nullable=True)
    target_all = db.Column(db.Boolean, nullable=False, default=True)
    target_department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=True)
    target_semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=True)
    target_section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=True)
    publish_date = db.Column(db.Date, nullable=False)
    expiry_date = db.Column(db.Date, nullable=True)
    deadline_date = db.Column(db.Date, nullable=True)
    action_required = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="draft")  # draft, published, archived
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    approved_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    target_department = db.relationship("Department")
    target_semester = db.relationship("Semester")
    target_section = db.relationship("Section")
    creator = db.relationship("User", foreign_keys=[created_by])
    approver = db.relationship("User", foreign_keys=[approved_by])
    analysis = db.relationship("NoticeAnalysis", back_populates="announcement", uselist=False, cascade="all, delete-orphan")
    recipients = db.relationship("NoticeRecipient", back_populates="announcement", cascade="all, delete-orphan")


class NoticeAnalysis(db.Model):
    __tablename__ = "notice_analysis"

    id = db.Column(db.Integer, primary_key=True)
    announcement_id = db.Column(db.Integer, db.ForeignKey("announcements.id"), nullable=False, unique=True)
    extracted_text = db.Column(db.Text, nullable=True)
    detected_department = db.Column(db.String(50), nullable=True)
    detected_semester = db.Column(db.Integer, nullable=True)
    detected_section = db.Column(db.String(20), nullable=True)
    detected_category = db.Column(db.String(50), nullable=True)
    detected_priority = db.Column(db.String(30), nullable=True)
    detected_dates_json = db.Column(db.Text, nullable=True)
    detected_deadline = db.Column(db.String(100), nullable=True)
    detected_action = db.Column(db.Text, nullable=True)
    target_audience_summary = db.Column(db.String(255), nullable=True)
    confidence_score = db.Column(db.Float, nullable=False, default=0.0)
    confidence_notes = db.Column(db.Text, nullable=True)
    was_manually_corrected = db.Column(db.Boolean, nullable=False, default=False)
    analyzed_at = db.Column(db.DateTime, default=utcnow)

    announcement = db.relationship("Announcement", back_populates="analysis")


class NoticeRecipient(db.Model):
    __tablename__ = "notice_recipients"
    __table_args__ = (
        db.UniqueConstraint("announcement_id", "user_id", name="uq_notice_user"),
    )

    id = db.Column(db.Integer, primary_key=True)
    announcement_id = db.Column(db.Integer, db.ForeignKey("announcements.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    read_at = db.Column(db.DateTime, nullable=True)
    delivered_at = db.Column(db.DateTime, default=utcnow)

    announcement = db.relationship("Announcement", back_populates="recipients")
    user = db.relationship("User")


class Complaint(db.Model):
    __tablename__ = "complaints"

    id = db.Column(db.Integer, primary_key=True)
    complaint_code = db.Column(db.String(30), nullable=False, unique=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    category = db.Column(db.String(60), nullable=False)
    subject_title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    attachment_path = db.Column(db.String(255), nullable=True)
    original_filename = db.Column(db.String(255), nullable=True)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=True)
    assigned_to_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="Submitted", index=True)
    resolution_notes = db.Column(db.Text, nullable=True)
    due_date = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    student = db.relationship("StudentProfile")
    department = db.relationship("Department")
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_user_id])
    history = db.relationship("ComplaintHistory", back_populates="complaint", cascade="all, delete-orphan", order_by="ComplaintHistory.created_at.desc()")


class ComplaintHistory(db.Model):
    __tablename__ = "complaint_history"

    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey("complaints.id"), nullable=False)
    status = db.Column(db.String(30), nullable=False)
    comment = db.Column(db.Text, nullable=False)
    updated_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    complaint = db.relationship("Complaint", back_populates="history")
    updater = db.relationship("User", foreign_keys=[updated_by])


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(30), nullable=False, default="system")
    link_url = db.Column(db.String(255), nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    read_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    user = db.relationship("User")


class AcademicCalendar(db.Model):
    __tablename__ = "academic_calendar"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    event_type = db.Column(db.String(40), nullable=False, default="event")
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=True)
    description = db.Column(db.Text, nullable=True)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    department = db.relationship("Department")
    creator = db.relationship("User", foreign_keys=[created_by])
