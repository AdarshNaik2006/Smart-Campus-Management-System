from datetime import date, datetime, timezone
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required

from database.db import db
from database.models import (
    Announcement,
    Department,
    FacultyProfile,
    NoticeAnalysis,
    NoticeRecipient,
    Section,
    Semester,
    StudentProfile,
    User,
)
from services.notice_analyzer import analyze_notice_text, extract_text_from_file
from services.notification_service import create_bulk_notifications
from services.security_utils import admin_required, resolve_safe_upload_path, role_required, save_uploaded_file

notices_bp = Blueprint("notices", __name__, url_prefix="/notices")


def _compute_target_user_ids(ann: Announcement) -> list[int]:
    if ann.target_all:
        return [u.id for u in User.query.filter_by(is_active=True).all()]

    stud_q = StudentProfile.query.join(User).filter(User.is_active.is_(True))
    if ann.target_department_id:
        stud_q = stud_q.filter(StudentProfile.department_id == ann.target_department_id)
    if ann.target_semester_id:
        stud_q = stud_q.filter(StudentProfile.semester_id == ann.target_semester_id)
    if ann.target_section_id:
        stud_q = stud_q.filter(StudentProfile.section_id == ann.target_section_id)
    user_ids = [s.user_id for s in stud_q.all()]

    # Also include faculty of that department if notice targets a department without a specific student section
    if ann.target_department_id and not ann.target_semester_id and not ann.target_section_id:
        fac_q = FacultyProfile.query.join(User).filter(
            User.is_active.is_(True),
            FacultyProfile.department_id == ann.target_department_id,
        )
        user_ids.extend([f.user_id for f in fac_q.all()])

    return list(dict.fromkeys(user_ids))


@notices_bp.route("/manage", methods=["GET", "POST"])
@login_required
@role_required("admin", "faculty")
def manage_notices():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        pub_str = request.form.get("publish_date", date.today().isoformat())
        exp_str = request.form.get("expiry_date", "").strip()
        file_obj = request.files.get("attachment")

        attachment_path = None
        original_filename = None
        doc_text = ""

        if file_obj and file_obj.filename:
            try:
                attachment_path, original_filename, _ = save_uploaded_file(
                    file_obj, "notices", current_app.config["ALLOWED_NOTICE_EXTENSIONS"]
                )
                abs_path = resolve_safe_upload_path(attachment_path)
                doc_text = extract_text_from_file(abs_path)
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("notices.manage_notices"))

        if not title or (not content and not doc_text):
            flash("Please provide a notice title and content (or upload a TXT/PDF/DOCX notice).", "danger")
            return redirect(url_for("notices.manage_notices"))

        try:
            publish_date = datetime.strptime(pub_str, "%Y-%m-%d").date()
        except ValueError:
            publish_date = date.today()

        expiry_date = None
        if exp_str:
            try:
                expiry_date = datetime.strptime(exp_str, "%Y-%m-%d").date()
            except ValueError:
                pass

        # Run AI-Powered Smart Notice Analyzer (local NLP) -> always saves as DRAFT pending Admin review
        analysis_res = analyze_notice_text(title, content or doc_text, doc_text if content else "")

        ann = Announcement(
            title=title,
            content=content or doc_text,
            category=analysis_res["detected_category"],
            priority=analysis_res["detected_priority"],
            is_important=(analysis_res["detected_priority"] == "High Priority"),
            attachment_path=attachment_path,
            original_filename=original_filename,
            target_all=analysis_res["target_all"],
            target_department_id=analysis_res["department_id"],
            target_semester_id=analysis_res["semester_id"],
            target_section_id=analysis_res["section_id"],
            publish_date=publish_date,
            expiry_date=expiry_date,
            deadline_date=analysis_res["deadline_date"],
            action_required=analysis_res["detected_action"],
            status="draft",
            created_by=current_user.id,
        )
        db.session.add(ann)
        db.session.flush()

        na = NoticeAnalysis(
            announcement_id=ann.id,
            extracted_text=analysis_res["extracted_text"],
            detected_department=analysis_res["detected_department"],
            detected_semester=analysis_res["detected_semester"],
            detected_section=analysis_res["detected_section"],
            detected_category=analysis_res["detected_category"],
            detected_priority=analysis_res["detected_priority"],
            detected_dates_json=analysis_res["detected_dates_json"],
            detected_deadline=analysis_res["detected_deadline"],
            detected_action=analysis_res["detected_action"],
            target_audience_summary=analysis_res["target_audience_summary"],
            confidence_score=analysis_res["confidence_score"],
            confidence_notes=analysis_res["confidence_notes"],
            was_manually_corrected=False,
        )
        db.session.add(na)
        db.session.commit()

        if current_user.is_admin:
            flash("Notice analyzed and saved as draft. Please review extracted details and approve distribution.", "info")
            return redirect(url_for("notices.review_notice", notice_id=ann.id))
        else:
            flash("Notice analyzed and submitted as draft for Admin review and approval before distribution.", "success")
            return redirect(url_for("notices.manage_notices"))

    if current_user.is_admin:
        notices_list = Announcement.query.order_by(Announcement.created_at.desc()).all()
    else:
        notices_list = Announcement.query.filter_by(created_by=current_user.id).order_by(Announcement.created_at.desc()).all()

    return render_template(
        "notices/manage.html",
        notices=notices_list,
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        sections=Section.query.filter_by(is_active=True).order_by(Section.name).all(),
    )


@notices_bp.route("/<int:notice_id>/review", methods=["GET", "POST"])
@login_required
@admin_required
def review_notice(notice_id):
    ann = db.session.get(Announcement, notice_id)
    if not ann:
        abort(404)

    if request.method == "POST":
        action_mode = request.form.get("action_mode", "approve")

        new_title = request.form.get("title", ann.title).strip() or ann.title
        new_content = request.form.get("content", ann.content).strip() or ann.content
        new_category = request.form.get("category", ann.category)
        new_priority = request.form.get("priority", ann.priority)
        is_important = bool(request.form.get("is_important"))
        target_all = bool(request.form.get("target_all"))
        dept_id = None if target_all else request.form.get("target_department_id", type=int)
        sem_id = None if target_all else request.form.get("target_semester_id", type=int)
        sec_id = None if target_all else request.form.get("target_section_id", type=int)
        action_req = request.form.get("action_required", "").strip() or None

        pub_str = request.form.get("publish_date", "")
        exp_str = request.form.get("expiry_date", "").strip()
        ddl_str = request.form.get("deadline_date", "").strip()

        if pub_str:
            try:
                ann.publish_date = datetime.strptime(pub_str, "%Y-%m-%d").date()
            except ValueError:
                pass
        try:
            ann.expiry_date = datetime.strptime(exp_str, "%Y-%m-%d").date() if exp_str else None
            ann.deadline_date = datetime.strptime(ddl_str, "%Y-%m-%d").date() if ddl_str else None
        except ValueError:
            flash("Invalid expiry or deadline date format.", "danger")
            return redirect(url_for("notices.review_notice", notice_id=ann.id))

        # Detect manual correction relative to initial AI analysis
        if ann.analysis:
            changed = (
                new_category != ann.analysis.detected_category
                or new_priority != ann.analysis.detected_priority
                or (dept_id != ann.target_department_id)
                or (sem_id != ann.target_semester_id)
                or (sec_id != ann.target_section_id)
                or (action_req != ann.analysis.detected_action)
            )
            if changed:
                ann.analysis.was_manually_corrected = True

        if action_mode == "reanalyze":
            doc_text = ""
            if ann.attachment_path:
                try:
                    doc_text = extract_text_from_file(resolve_safe_upload_path(ann.attachment_path))
                except Exception:
                    doc_text = ""
            re_res = analyze_notice_text(new_title, new_content, doc_text)
            ann.title = new_title
            ann.content = new_content
            ann.category = re_res["detected_category"]
            ann.priority = re_res["detected_priority"]
            ann.is_important = (re_res["detected_priority"] == "High Priority")
            ann.target_all = re_res["target_all"]
            ann.target_department_id = re_res["department_id"]
            ann.target_semester_id = re_res["semester_id"]
            ann.target_section_id = re_res["section_id"]
            ann.deadline_date = re_res["deadline_date"]
            ann.action_required = re_res["detected_action"]
            if ann.analysis:
                ann.analysis.extracted_text = re_res["extracted_text"]
                ann.analysis.detected_department = re_res["detected_department"]
                ann.analysis.detected_semester = re_res["detected_semester"]
                ann.analysis.detected_section = re_res["detected_section"]
                ann.analysis.detected_category = re_res["detected_category"]
                ann.analysis.detected_priority = re_res["detected_priority"]
                ann.analysis.detected_dates_json = re_res["detected_dates_json"]
                ann.analysis.detected_deadline = re_res["detected_deadline"]
                ann.analysis.detected_action = re_res["detected_action"]
                ann.analysis.target_audience_summary = re_res["target_audience_summary"]
                ann.analysis.confidence_score = re_res["confidence_score"]
                ann.analysis.confidence_notes = re_res["confidence_notes"]
                ann.analysis.was_manually_corrected = False
            db.session.commit()
            flash("Notice re-analyzed from updated text. Review changes before approving.", "info")
            return redirect(url_for("notices.review_notice", notice_id=ann.id))

        ann.title = new_title
        ann.content = new_content
        ann.category = new_category
        ann.priority = new_priority
        ann.is_important = is_important or (new_priority == "High Priority")
        ann.target_all = target_all
        ann.target_department_id = dept_id
        ann.target_semester_id = sem_id
        ann.target_section_id = sec_id
        ann.action_required = action_req

        if action_mode == "save_draft":
            db.session.commit()
            flash("Draft changes saved. Notice has NOT been distributed yet.", "info")
            return redirect(url_for("notices.review_notice", notice_id=ann.id))

        # Explicit Admin Approval & Smart Distribution
        ann.status = "published"
        ann.approved_by = current_user.id
        ann.approved_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.flush()

        recipient_user_ids = _compute_target_user_ids(ann)
        existing_uids = {nr.user_id for nr in NoticeRecipient.query.filter_by(announcement_id=ann.id).all()}
        new_uids = [uid for uid in recipient_user_ids if uid not in existing_uids]

        for uid in new_uids:
            db.session.add(NoticeRecipient(announcement_id=ann.id, user_id=uid))

        create_bulk_notifications(
            new_uids,
            title=f"[{ann.priority}] {ann.title}",
            message=ann.action_required or ann.content[:140],
            category="notice",
            link_url="/notices/feed",
        )
        db.session.commit()
        flash(f"Notice approved and distributed to {len(new_uids)} recipient(s).", "success")
        return redirect(url_for("notices.manage_notices"))

    preview_recipients = _compute_target_user_ids(ann)
    return render_template(
        "notices/review.html",
        notice=ann,
        analysis=ann.analysis,
        preview_count=len(preview_recipients),
        departments=Department.query.filter_by(is_active=True).order_by(Department.code).all(),
        semesters=Semester.query.filter_by(is_active=True).order_by(Semester.number).all(),
        sections=Section.query.filter_by(is_active=True).order_by(Section.name).all(),
    )


@notices_bp.route("/<int:notice_id>/distribution")
@login_required
@admin_required
def distribution_details(notice_id):
    ann = db.session.get(Announcement, notice_id)
    if not ann:
        abort(404)
    recipients = NoticeRecipient.query.filter_by(announcement_id=ann.id).all()
    read_count = sum(1 for r in recipients if r.is_read)
    return render_template(
        "notices/distribution.html",
        notice=ann,
        recipients=recipients,
        read_count=read_count,
    )


@notices_bp.route("/<int:notice_id>/archive", methods=["POST"])
@login_required
@admin_required
def archive_notice(notice_id):
    ann = db.session.get(Announcement, notice_id)
    if not ann:
        abort(404)
    ann.status = "archived"
    db.session.commit()
    flash(f"Notice '{ann.title}' archived.", "info")
    return redirect(url_for("notices.manage_notices"))


@notices_bp.route("/<int:notice_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_notice(notice_id):
    ann = db.session.get(Announcement, notice_id)
    if not ann:
        abort(404)
    title = ann.title
    db.session.delete(ann)
    db.session.commit()
    flash(f"Notice '{title}' deleted.", "info")
    return redirect(url_for("notices.manage_notices"))


@notices_bp.route("/feed")
@login_required
def notice_feed():
    today = date.today()
    category_filter = request.args.get("category", "").strip()

    query = Announcement.query.filter(
        Announcement.status == "published",
        Announcement.publish_date <= today,
        (Announcement.expiry_date.is_(None)) | (Announcement.expiry_date >= today),
    )

    if current_user.is_student and current_user.student_profile:
        sp = current_user.student_profile
        query = query.filter(
            (Announcement.target_all.is_(True))
            | (
                ((Announcement.target_department_id.is_(None)) | (Announcement.target_department_id == sp.department_id))
                & ((Announcement.target_semester_id.is_(None)) | (Announcement.target_semester_id == sp.semester_id))
                & ((Announcement.target_section_id.is_(None)) | (Announcement.target_section_id == sp.section_id))
            )
        )
    elif current_user.is_faculty and current_user.faculty_profile:
        fp = current_user.faculty_profile
        query = query.filter(
            (Announcement.target_all.is_(True))
            | (Announcement.target_department_id == fp.department_id)
            | (Announcement.created_by == current_user.id)
        )

    if category_filter:
        query = query.filter(Announcement.category == category_filter)

    notices_list = query.order_by(Announcement.is_important.desc(), Announcement.publish_date.desc()).all()

    # Mark recipient entries as read when viewing feed
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    notice_ids = [n.id for n in notices_list]
    if notice_ids:
        NoticeRecipient.query.filter(
            NoticeRecipient.user_id == current_user.id,
            NoticeRecipient.announcement_id.in_(notice_ids),
            NoticeRecipient.is_read.is_(False),
        ).update({"is_read": True, "read_at": now}, synchronize_session=False)
        db.session.commit()

    upcoming_deadlines = [
        n for n in notices_list if n.deadline_date and n.deadline_date >= today
    ]
    upcoming_deadlines.sort(key=lambda n: n.deadline_date)

    return render_template(
        "notices/feed.html",
        notices=notices_list,
        upcoming_deadlines=upcoming_deadlines,
        category_filter=category_filter,
    )


@notices_bp.route("/download/<int:notice_id>")
@login_required
def download_attachment(notice_id):
    ann = db.session.get(Announcement, notice_id)
    if not ann or not ann.attachment_path:
        abort(404)
    if ann.status != "published" and not current_user.is_admin and ann.created_by != current_user.id:
        abort(403)
    abs_path = resolve_safe_upload_path(ann.attachment_path)
    return send_file(abs_path, as_attachment=True, download_name=ann.original_filename or "notice")
