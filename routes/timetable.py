import csv
import io
import re
from datetime import datetime, time as dt_time, timezone
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
import openpyxl

from database.db import db
from database.models import (
    AcademicCalendar,
    Department,
    FacultyProfile,
    FacultySubjectAssignment,
    Section,
    Semester,
    StudentProfile,
    Subject,
    Timetable,
    TimetableChangeRequest,
    User,
)
from services.notification_service import create_bulk_notifications, create_notification
from services.security_utils import admin_required, faculty_required, role_required

timetable_bp = Blueprint("timetable", __name__, url_prefix="/timetable")

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def _time_to_minutes(t_str: str) -> int:
    h, m = map(int, t_str.split(":"))
    return h * 60 + m


def _validate_time_slot(start_t: str, end_t: str) -> bool:
    if not TIME_RE.match(start_t) or not TIME_RE.match(end_t):
        return False
    return _time_to_minutes(start_t) < _time_to_minutes(end_t)


def _find_schedule_conflict(
    existing_slots,
    dept_id: int,
    sem_id: int,
    sec_id: int,
    fac_id: int,
    day_of_week: str,
    start_time: str,
    end_time: str,
    classroom: str,
    ignore_entry_id: int = None,
    subject_codes_by_id: dict[int, str] = None,
) -> str | None:
    """Return a conflict message if the proposed slot overlaps an existing slot, else None."""
    new_s = _time_to_minutes(start_time)
    new_e = _time_to_minutes(end_time)
    room_norm = classroom.strip().lower()

    for slot in existing_slots:
        if ignore_entry_id and getattr(slot, "id", None) == ignore_entry_id:
            continue
        if slot.day_of_week != day_of_week:
            continue
        ex_s = _time_to_minutes(slot.start_time)
        ex_e = _time_to_minutes(slot.end_time)
        if not (new_s < ex_e and ex_s < new_e):
            continue

        subj_code = (
            slot.subject.code
            if getattr(slot, "subject", None)
            else (subject_codes_by_id or {}).get(slot.subject_id, f"Subject ID {slot.subject_id}")
        )
        if slot.department_id == dept_id and slot.semester_id == sem_id and slot.section_id == sec_id:
            return f"Schedule conflict: This class already has {subj_code} at {slot.start_time}-{slot.end_time} on {day_of_week}."
        if slot.faculty_id == fac_id:
            return f"Schedule conflict: Selected faculty is already scheduled for {subj_code} at {slot.start_time}-{slot.end_time} on {day_of_week}."
        if slot.classroom.strip().lower() == room_norm:
            return f"Schedule conflict: Classroom '{classroom}' is already booked at {slot.start_time}-{slot.end_time} on {day_of_week}."

    return None


@timetable_bp.route("/", methods=["GET"])
@login_required
def view_timetable():
    dept_id = request.args.get("department_id", type=int)
    sem_id = request.args.get("semester_id", type=int)
    sec_id = request.args.get("section_id", type=int)

    query = Timetable.query
    if current_user.is_student and current_user.student_profile:
        sp = current_user.student_profile
        dept_id = sp.department_id
        sem_id = sp.semester_id
        sec_id = sp.section_id
        query = query.filter_by(department_id=dept_id, semester_id=sem_id, section_id=sec_id)
    elif current_user.is_faculty and current_user.faculty_profile and not any([dept_id, sem_id, sec_id]):
        query = query.filter_by(faculty_id=current_user.faculty_profile.id)
    else:
        if dept_id:
            query = query.filter_by(department_id=dept_id)
        if sem_id:
            query = query.filter_by(semester_id=sem_id)
        if sec_id:
            query = query.filter_by(section_id=sec_id)

    entries = query.order_by(Timetable.start_time.asc()).all()
    by_day = {day: [] for day in WEEKDAYS}
    for e in entries:
        if e.day_of_week in by_day:
            by_day[e.day_of_week].append(e)

    # Academic Calendar events
    cal_query = AcademicCalendar.query
    if current_user.is_student and current_user.student_profile:
        cal_query = cal_query.filter(
            (AcademicCalendar.department_id.is_(None))
            | (AcademicCalendar.department_id == current_user.student_profile.department_id)
        )
    calendar_events = cal_query.order_by(AcademicCalendar.start_date.asc()).all()

    change_requests = []
    faculty_slots = []
    if current_user.is_admin:
        change_requests = TimetableChangeRequest.query.order_by(TimetableChangeRequest.created_at.desc()).all()
    elif current_user.is_faculty and current_user.faculty_profile:
        change_requests = (
            TimetableChangeRequest.query.filter_by(faculty_id=current_user.faculty_profile.id)
            .order_by(TimetableChangeRequest.created_at.desc())
            .all()
        )
        faculty_slots = Timetable.query.filter_by(faculty_id=current_user.faculty_profile.id).order_by(Timetable.day_of_week, Timetable.start_time).all()

    return render_template(
        "timetable/index.html",
        weekdays=WEEKDAYS,
        by_day=by_day,
        entries=entries,
        faculty_slots=faculty_slots,
        calendar_events=calendar_events,
        change_requests=change_requests,
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        sections=Section.query.filter_by(is_active=True).order_by(Section.name).all(),
        subjects=Subject.query.filter_by(is_active=True).order_by(Subject.code).all(),
        faculty_list=FacultyProfile.query.join(User).filter(User.is_active.is_(True)).order_by(User.full_name).all(),
        filters={"department_id": dept_id, "semester_id": sem_id, "section_id": sec_id},
    )


@timetable_bp.route("/admin/save", methods=["POST"])
@login_required
@admin_required
def save_entry():
    entry_id = request.form.get("entry_id", type=int)
    dept_id = request.form.get("department_id", type=int)
    sem_id = request.form.get("semester_id", type=int)
    sec_id = request.form.get("section_id", type=int)
    subj_id = request.form.get("subject_id", type=int)
    fac_id = request.form.get("faculty_id", type=int)
    day_of_week = request.form.get("day_of_week", "").strip()
    start_time = request.form.get("start_time", "").strip()
    end_time = request.form.get("end_time", "").strip()
    classroom = request.form.get("classroom", "").strip()

    if not all([dept_id, sem_id, sec_id, subj_id, fac_id, day_of_week, start_time, end_time, classroom]):
        flash("All timetable fields are required.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    if day_of_week not in WEEKDAYS:
        flash("Invalid weekday selected.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    if not _validate_time_slot(start_time, end_time):
        flash("Invalid time slot. Use HH:MM (24-hour) and ensure end time is after start time.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    same_day_slots = Timetable.query.filter_by(day_of_week=day_of_week).all()
    conflict_msg = _find_schedule_conflict(
        same_day_slots,
        dept_id=dept_id,
        sem_id=sem_id,
        sec_id=sec_id,
        fac_id=fac_id,
        day_of_week=day_of_week,
        start_time=start_time,
        end_time=end_time,
        classroom=classroom,
        ignore_entry_id=entry_id,
    )
    if conflict_msg:
        flash(conflict_msg, "danger")
        return redirect(url_for("timetable.view_timetable"))

    if entry_id:
        entry = db.session.get(Timetable, entry_id)
        if not entry:
            flash("Timetable entry not found.", "danger")
            return redirect(url_for("timetable.view_timetable"))
    else:
        entry = Timetable()
        db.session.add(entry)

    entry.department_id = dept_id
    entry.semester_id = sem_id
    entry.section_id = sec_id
    entry.subject_id = subj_id
    entry.faculty_id = fac_id
    entry.day_of_week = day_of_week
    entry.start_time = start_time
    entry.end_time = end_time
    entry.classroom = classroom
    db.session.commit()
    flash("Timetable entry saved successfully.", "success")
    return redirect(url_for("timetable.view_timetable", department_id=dept_id, semester_id=sem_id, section_id=sec_id))


@timetable_bp.route("/admin/<int:entry_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_entry(entry_id):
    entry = db.session.get(Timetable, entry_id)
    if entry:
        db.session.delete(entry)
        db.session.commit()
        flash("Timetable entry deleted.", "info")
    return redirect(url_for("timetable.view_timetable"))


@timetable_bp.route("/admin/template-csv")
@login_required
@admin_required
def download_template_csv():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["department_code", "semester", "section", "subject_code", "faculty_employee_id", "day_of_week", "start_time", "end_time", "classroom"])
    writer.writerow(["CSE", "5", "A", "CS501", "FAC001", "Monday", "09:00", "10:00", "Room 301"])
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=timetable_import_template.csv"},
    )


@timetable_bp.route("/admin/import", methods=["POST"])
@login_required
@admin_required
def import_timetable():
    file_obj = request.files.get("timetable_file")
    if not file_obj or not file_obj.filename:
        flash("Please choose a CSV or Excel (.xlsx) file to import.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    filename = file_obj.filename.lower()
    raw_rows = []
    required_cols = [
        "department_code",
        "semester",
        "section",
        "subject_code",
        "faculty_employee_id",
        "day_of_week",
        "start_time",
        "end_time",
        "classroom",
    ]

    try:
        if filename.endswith(".csv"):
            text = file_obj.read().decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(text))
            if not reader.fieldnames or not all(col in reader.fieldnames for col in required_cols):
                flash(f"CSV must contain headers: {', '.join(required_cols)}", "danger")
                return redirect(url_for("timetable.view_timetable"))
            for idx, r in enumerate(reader, start=2):
                raw_rows.append((idx, r))
        elif filename.endswith(".xlsx"):
            wb = openpyxl.load_workbook(file_obj, data_only=True)
            ws = wb.active
            rows_iter = list(ws.iter_rows(values_only=True))
            if not rows_iter:
                flash("Uploaded Excel sheet is empty.", "danger")
                return redirect(url_for("timetable.view_timetable"))
            headers = [str(c).strip() if c is not None else "" for c in rows_iter[0]]
            if not all(col in headers for col in required_cols):
                flash(f"Excel sheet must contain headers: {', '.join(required_cols)}", "danger")
                return redirect(url_for("timetable.view_timetable"))
            for idx, vals in enumerate(rows_iter[1:], start=2):
                if all(v is None for v in vals):
                    continue
                row_dict = {}
                for i in range(len(headers)):
                    val = vals[i] if i < len(vals) else None
                    if val is None:
                        row_dict[headers[i]] = ""
                    elif isinstance(val, (dt_time, datetime)):
                        row_dict[headers[i]] = val.strftime("%H:%M")
                    elif isinstance(val, float) and val.is_integer():
                        row_dict[headers[i]] = str(int(val))
                    else:
                        row_dict[headers[i]] = str(val).strip()
                raw_rows.append((idx, row_dict))
        else:
            flash("Unsupported file type. Please upload .csv or .xlsx.", "danger")
            return redirect(url_for("timetable.view_timetable"))
    except Exception as exc:
        flash(f"Failed to read file: {exc}", "danger")
        return redirect(url_for("timetable.view_timetable"))

    depts = {d.code.upper(): d for d in Department.query.all()}
    sems = {str(s.number): s for s in Semester.query.all()}
    secs = {s.name.upper(): s for s in Section.query.all()}
    subjs = {s.code.upper(): s for s in Subject.query.all()}
    facs = {f.employee_id.upper(): f for f in FacultyProfile.query.all()}
    subj_codes_by_id = {s.id: s.code for s in subjs.values()}
    existing_slots = Timetable.query.all()

    errors = []
    valid_entries = []

    for row_num, r in raw_rows:
        dept_code = (r.get("department_code") or "").strip().upper()
        sem_str = (r.get("semester") or "").strip()
        sec_name = (r.get("section") or "").strip().upper()
        subj_code = (r.get("subject_code") or "").strip().upper()
        fac_emp = (r.get("faculty_employee_id") or "").strip().upper()
        day = (r.get("day_of_week") or "").strip().title()
        start_t = (r.get("start_time") or "").strip()
        end_t = (r.get("end_time") or "").strip()
        classroom = (r.get("classroom") or "").strip()

        row_errs = []
        if dept_code not in depts:
            row_errs.append(f"Unknown department_code '{dept_code}'")
        if sem_str not in sems:
            row_errs.append(f"Invalid semester '{sem_str}'")
        if sec_name not in secs:
            row_errs.append(f"Unknown section '{sec_name}'")
        if subj_code not in subjs:
            row_errs.append(f"Unknown subject_code '{subj_code}'")
        if fac_emp not in facs:
            row_errs.append(f"Unknown faculty_employee_id '{fac_emp}'")
        if day not in WEEKDAYS:
            row_errs.append(f"Invalid day_of_week '{day}' (expected Monday..Saturday)")
        if not _validate_time_slot(start_t, end_t):
            row_errs.append(f"Invalid time slot '{start_t}-{end_t}' (expected HH:MM with start < end)")
        if not classroom:
            row_errs.append("Missing classroom")

        if not row_errs:
            conflict_msg = _find_schedule_conflict(
                existing_slots + valid_entries,
                dept_id=depts[dept_code].id,
                sem_id=sems[sem_str].id,
                sec_id=secs[sec_name].id,
                fac_id=facs[fac_emp].id,
                day_of_week=day,
                start_time=start_t,
                end_time=end_t,
                classroom=classroom,
                subject_codes_by_id=subj_codes_by_id,
            )
            if conflict_msg:
                row_errs.append(conflict_msg)

        if row_errs:
            errors.append(f"Row {row_num}: {'; '.join(row_errs)}")
        else:
            valid_entries.append(
                Timetable(
                    department_id=depts[dept_code].id,
                    semester_id=sems[sem_str].id,
                    section_id=secs[sec_name].id,
                    subject_id=subjs[subj_code].id,
                    faculty_id=facs[fac_emp].id,
                    day_of_week=day,
                    start_time=start_t,
                    end_time=end_t,
                    classroom=classroom,
                )
            )

    if valid_entries:
        for entry in valid_entries:
            db.session.add(entry)
        db.session.commit()
        flash(f"Imported {len(valid_entries)} valid timetable row(s).", "success")

    if errors:
        for err in errors[:10]:
            flash(err, "warning")
        if len(errors) > 10:
            flash(f"...and {len(errors) - 10} more invalid row(s).", "warning")

    return redirect(url_for("timetable.view_timetable"))


@timetable_bp.route("/faculty/suggest-change", methods=["POST"])
@login_required
@faculty_required
def suggest_change():
    fp = current_user.faculty_profile
    timetable_id = request.form.get("timetable_id", type=int)
    dept_id = request.form.get("department_id", type=int)
    sem_id = request.form.get("semester_id", type=int)
    sec_id = request.form.get("section_id", type=int)
    subj_id = request.form.get("subject_id", type=int)
    day = request.form.get("proposed_day", "").strip()
    start_t = request.form.get("proposed_start_time", "").strip()
    end_t = request.form.get("proposed_end_time", "").strip()
    classroom = request.form.get("proposed_classroom", "").strip()
    reason = request.form.get("reason", "").strip()

    if timetable_id:
        tt = db.session.get(Timetable, timetable_id)
        if not tt or tt.faculty_id != fp.id:
            abort(403)
        dept_id = dept_id or tt.department_id
        sem_id = sem_id or tt.semester_id
        sec_id = sec_id or tt.section_id
        subj_id = subj_id or tt.subject_id

    if not all([dept_id, sem_id, sec_id, subj_id, day, start_t, end_t, classroom, reason]):
        flash("All fields are required to submit a timetable change suggestion.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    # Verify faculty owns the slot or is assigned to this class/subject
    if not timetable_id:
        is_assigned = FacultySubjectAssignment.query.filter_by(
            faculty_id=fp.id,
            subject_id=subj_id,
            department_id=dept_id,
            semester_id=sem_id,
            section_id=sec_id,
            is_active=True,
        ).first()
        if not is_assigned:
            flash("You can only suggest timetable changes for classes and subjects assigned to you.", "danger")
            return redirect(url_for("timetable.view_timetable"))

    if day not in WEEKDAYS or not _validate_time_slot(start_t, end_t):
        flash("Invalid weekday or time slot in change request.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    req = TimetableChangeRequest(
        timetable_id=timetable_id,
        faculty_id=fp.id,
        department_id=dept_id,
        semester_id=sem_id,
        section_id=sec_id,
        subject_id=subj_id,
        proposed_day=day,
        proposed_start_time=start_t,
        proposed_end_time=end_t,
        proposed_classroom=classroom,
        reason=reason,
        status="pending",
    )
    db.session.add(req)
    db.session.commit()
    flash("Timetable change suggestion submitted to Admin for review.", "success")
    return redirect(url_for("timetable.view_timetable"))


@timetable_bp.route("/admin/change-request/<int:req_id>/<decision>", methods=["POST"])
@login_required
@admin_required
def review_change_request(req_id, decision):
    req = db.session.get(TimetableChangeRequest, req_id)
    if not req or decision not in ("approve", "reject"):
        flash("Invalid change request.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    remarks = request.form.get("admin_remarks", "").strip()

    if decision == "approve":
        same_day_slots = Timetable.query.filter_by(day_of_week=req.proposed_day).all()
        conflict_msg = _find_schedule_conflict(
            same_day_slots,
            dept_id=req.department_id,
            sem_id=req.semester_id,
            sec_id=req.section_id,
            fac_id=req.faculty_id,
            day_of_week=req.proposed_day,
            start_time=req.proposed_start_time,
            end_time=req.proposed_end_time,
            classroom=req.proposed_classroom,
            ignore_entry_id=req.timetable_id,
        )
        if conflict_msg:
            flash(conflict_msg, "danger")
            return redirect(url_for("timetable.view_timetable"))

        req.reviewed_by = current_user.id
        req.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        req.admin_remarks = remarks or None
        req.status = "approved"
        if req.timetable_id and req.timetable:
            tt = req.timetable
        else:
            tt = Timetable(
                department_id=req.department_id,
                semester_id=req.semester_id,
                section_id=req.section_id,
                subject_id=req.subject_id,
                faculty_id=req.faculty_id,
            )
            db.session.add(tt)
        tt.day_of_week = req.proposed_day
        tt.start_time = req.proposed_start_time
        tt.end_time = req.proposed_end_time
        tt.classroom = req.proposed_classroom

        create_notification(
            user_id=req.faculty.user_id,
            title="Timetable Change Approved",
            message=f"Your change request for {req.subject.code} ({req.proposed_day} {req.proposed_start_time}) was approved.",
            category="timetable",
            link_url="/timetable/",
        )
        # Notify affected students
        studs = StudentProfile.query.filter_by(
            department_id=req.department_id, semester_id=req.semester_id, section_id=req.section_id
        ).all()
        create_bulk_notifications(
            [s.user_id for s in studs],
            title="Timetable Updated",
            message=f"{req.subject.name} scheduled on {req.proposed_day} {req.proposed_start_time}-{req.proposed_end_time} ({req.proposed_classroom}).",
            category="timetable",
            link_url="/timetable/",
        )
        flash("Timetable change request approved and timetable updated.", "success")
    else:
        req.reviewed_by = current_user.id
        req.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        req.admin_remarks = remarks or None
        req.status = "rejected"
        create_notification(
            user_id=req.faculty.user_id,
            title="Timetable Change Rejected",
            message=remarks or "Your timetable change request was rejected by Admin.",
            category="timetable",
            link_url="/timetable/",
        )
        flash("Timetable change request rejected.", "info")

    db.session.commit()
    return redirect(url_for("timetable.view_timetable"))


@timetable_bp.route("/calendar/add", methods=["POST"])
@login_required
@admin_required
def add_calendar_event():
    title = request.form.get("title", "").strip()
    event_type = request.form.get("event_type", "event").strip()
    start_str = request.form.get("start_date", "").strip()
    end_str = request.form.get("end_date", "").strip()
    dept_id = request.form.get("department_id", type=int)
    description = request.form.get("description", "").strip()

    if not title or not start_str:
        flash("Event title and start date are required.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    try:
        start_d = datetime.strptime(start_str, "%Y-%m-%d").date()
        end_d = datetime.strptime(end_str, "%Y-%m-%d").date() if end_str else None
    except ValueError:
        flash("Invalid calendar date.", "danger")
        return redirect(url_for("timetable.view_timetable"))

    db.session.add(
        AcademicCalendar(
            title=title,
            event_type=event_type,
            start_date=start_d,
            end_date=end_d,
            description=description or None,
            department_id=dept_id or None,
            created_by=current_user.id,
        )
    )
    db.session.commit()
    flash(f"Academic calendar event '{title}' added.", "success")
    return redirect(url_for("timetable.view_timetable"))


@timetable_bp.route("/calendar/<int:event_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_calendar_event(event_id):
    ev = db.session.get(AcademicCalendar, event_id)
    if ev:
        db.session.delete(ev)
        db.session.commit()
        flash("Calendar event deleted.", "info")
    return redirect(url_for("timetable.view_timetable"))
