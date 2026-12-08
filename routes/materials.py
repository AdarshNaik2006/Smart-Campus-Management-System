from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required

from database.db import db
from database.models import (
    FacultySubjectAssignment,
    Section,
    StudentProfile,
    StudyMaterial,
    Subject,
    User,
)
from services.notification_service import create_bulk_notifications
from services.security_utils import (
    faculty_required,
    is_safe_http_url,
    resolve_safe_upload_path,
    save_uploaded_file,
    student_required,
)

materials_bp = Blueprint("materials", __name__, url_prefix="/materials")


@materials_bp.route("/faculty", methods=["GET", "POST"])
@login_required
@faculty_required
def faculty_materials():
    fp = current_user.faculty_profile
    assigned = FacultySubjectAssignment.query.filter_by(faculty_id=fp.id, is_active=True).all()
    assigned_subject_ids = {a.subject_id for a in assigned}

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        subject_id = request.form.get("subject_id", type=int)
        section_id = request.form.get("section_id", type=int)
        material_type = request.form.get("material_type", "file")
        external_url = request.form.get("external_url", "").strip()

        if not title or not subject_id or subject_id not in assigned_subject_ids:
            flash("Please provide a title and select an assigned subject.", "danger")
            return redirect(url_for("materials.faculty_materials"))

        subject = db.session.get(Subject, subject_id)
        file_path = None
        original_filename = None
        file_ext = None

        if material_type == "link":
            if not is_safe_http_url(external_url):
                flash("Please enter a valid http:// or https:// URL.", "danger")
                return redirect(url_for("materials.faculty_materials"))
        else:
            material_type = "file"
            file_obj = request.files.get("material_file")
            if not file_obj or not file_obj.filename:
                flash("Please select a file (PDF, PPT, PPTX, DOC, DOCX) to upload.", "danger")
                return redirect(url_for("materials.faculty_materials"))
            try:
                file_path, original_filename, file_ext = save_uploaded_file(
                    file_obj, "materials", current_app.config["ALLOWED_MATERIAL_EXTENSIONS"]
                )
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("materials.faculty_materials"))

        mat = StudyMaterial(
            title=title,
            description=description or None,
            subject_id=subject.id,
            department_id=subject.department_id,
            semester_id=subject.semester_id,
            section_id=section_id or None,
            uploaded_by=fp.id,
            material_type=material_type,
            file_path=file_path,
            original_filename=original_filename,
            file_ext=file_ext,
            external_url=external_url if material_type == "link" else None,
        )
        db.session.add(mat)

        stud_q = StudentProfile.query.join(User).filter(
            User.is_active.is_(True),
            StudentProfile.department_id == subject.department_id,
            StudentProfile.semester_id == subject.semester_id,
        )
        if section_id:
            stud_q = stud_q.filter(StudentProfile.section_id == section_id)
        create_bulk_notifications(
            [s.user_id for s in stud_q.all()],
            title=f"New Study Material: {title}",
            message=f"Uploaded for {subject.code} - {subject.name}.",
            category="material",
            link_url="/materials/student",
        )
        db.session.commit()
        flash("Study material published successfully.", "success")
        return redirect(url_for("materials.faculty_materials"))

    materials = StudyMaterial.query.filter_by(uploaded_by=fp.id).order_by(StudyMaterial.created_at.desc()).all()
    subjects = [db.session.get(Subject, sid) for sid in sorted(assigned_subject_ids)]
    sections = Section.query.filter_by(is_active=True).order_by(Section.name).all()
    return render_template(
        "materials/faculty.html",
        materials=materials,
        subjects=[s for s in subjects if s],
        sections=sections,
    )


@materials_bp.route("/faculty/<int:material_id>/edit", methods=["POST"])
@login_required
@faculty_required
def edit_material(material_id):
    fp = current_user.faculty_profile
    mat = db.session.get(StudyMaterial, material_id)
    if not mat or mat.uploaded_by != fp.id:
        abort(403)
    mat.title = request.form.get("title", mat.title).strip() or mat.title
    mat.description = request.form.get("description", "").strip() or None
    if mat.material_type == "link":
        new_url = request.form.get("external_url", "").strip()
        if not is_safe_http_url(new_url):
            flash("Please provide a valid http:// or https:// URL.", "danger")
            return redirect(url_for("materials.faculty_materials"))
        mat.external_url = new_url
    db.session.commit()
    flash("Study material updated.", "success")
    return redirect(url_for("materials.faculty_materials"))


@materials_bp.route("/faculty/<int:material_id>/delete", methods=["POST"])
@login_required
@faculty_required
def delete_material(material_id):
    fp = current_user.faculty_profile
    mat = db.session.get(StudyMaterial, material_id)
    if not mat or mat.uploaded_by != fp.id:
        abort(403)
    db.session.delete(mat)
    db.session.commit()
    flash("Study material deleted.", "info")
    return redirect(url_for("materials.faculty_materials"))


@materials_bp.route("/student")
@login_required
@student_required
def student_materials():
    sp = current_user.student_profile
    subject_id_filter = request.args.get("subject_id", type=int)

    query = StudyMaterial.query.filter(
        StudyMaterial.department_id == sp.department_id,
        StudyMaterial.semester_id == sp.semester_id,
        (StudyMaterial.section_id.is_(None)) | (StudyMaterial.section_id == sp.section_id),
    )
    if subject_id_filter:
        query = query.filter(StudyMaterial.subject_id == subject_id_filter)
    materials = query.order_by(StudyMaterial.created_at.desc()).all()

    subjects = Subject.query.filter_by(
        department_id=sp.department_id, semester_id=sp.semester_id, is_active=True
    ).order_by(Subject.code).all()

    return render_template(
        "materials/student.html",
        materials=materials,
        subjects=subjects,
        subject_id_filter=subject_id_filter,
    )


@materials_bp.route("/download/<int:material_id>")
@login_required
def download_material(material_id):
    mat = db.session.get(StudyMaterial, material_id)
    if not mat or not mat.file_path:
        abort(404)

    if current_user.is_student:
        sp = current_user.student_profile
        if (
            not sp
            or mat.department_id != sp.department_id
            or mat.semester_id != sp.semester_id
            or (mat.section_id and mat.section_id != sp.section_id)
        ):
            abort(403)
    elif current_user.is_faculty:
        fp = current_user.faculty_profile
        if not fp:
            abort(403)
        # Faculty can download if they uploaded it or teach in that dept
        if mat.uploaded_by != fp.id and mat.department_id != fp.department_id:
            abort(403)
    elif not current_user.is_admin:
        abort(403)

    abs_path = resolve_safe_upload_path(mat.file_path)
    return send_file(abs_path, as_attachment=True, download_name=mat.original_filename or "material")
