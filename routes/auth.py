from datetime import datetime, timezone
from urllib.parse import urlparse
from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required, login_user, logout_user

from database.db import db
from database.models import User
from services.security_utils import resolve_safe_upload_path

auth_bp = Blueprint("auth", __name__)


def _dashboard_url_for_user(user: User) -> str:
    if user.is_admin:
        return url_for("admin.dashboard")
    if user.is_faculty:
        return url_for("faculty.dashboard")
    if user.is_student:
        return url_for("student.dashboard")
    return url_for("auth.login")


@auth_bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(_dashboard_url_for_user(current_user))
    return redirect(url_for("auth.login"))


@auth_bp.route("/admin/login", methods=["GET", "POST"], endpoint="admin_login")
@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    is_admin_login = request.endpoint == "auth.admin_login"

    if current_user.is_authenticated:
        if is_admin_login and not current_user.is_admin:
            logout_user()
            flash("You have been signed out. Sign in with an Administrator account.", "info")
        else:
            return redirect(_dashboard_url_for_user(current_user))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both email and password.", "danger")
            return render_template("auth/login.html"), 400

        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html"), 401

        if is_admin_login and not user.is_admin:
            flash("This sign-in is for Administrator accounts. Use campus sign-in for other roles.", "danger")
            return render_template("auth/login.html"), 403

        if not user.is_active:
            flash("Your account is deactivated. Please contact the Administrator.", "danger")
            return render_template("auth/login.html"), 403

        login_user(user, remember=False)
        user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.commit()

        next_page = request.args.get("next")
        if next_page:
            parsed_next = urlparse(next_page)
            if (
                next_page.startswith("/")
                and not next_page.startswith("//")
                and not next_page.startswith("/\\")
                and not parsed_next.netloc
                and not parsed_next.scheme
            ):
                return redirect(next_page)
        return redirect(_dashboard_url_for_user(user))

    return render_template("auth/login.html")


@auth_bp.route("/logout", methods=["GET", "POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        if not current_user.check_password(current_pw):
            flash("Current password is incorrect.", "danger")
            return render_template("auth/change_password.html"), 400

        if len(new_pw) < 8:
            flash("New password must be at least 8 characters long.", "danger")
            return render_template("auth/change_password.html"), 400

        if new_pw != confirm_pw:
            flash("New password and confirmation do not match.", "danger")
            return render_template("auth/change_password.html"), 400

        current_user.set_password(new_pw)
        db.session.commit()
        flash("Password updated successfully.", "success")
        return redirect(_dashboard_url_for_user(current_user))

    return render_template("auth/change_password.html")


@auth_bp.route("/branding/logo/<path:filename>")
def serve_logo(filename):
    path = resolve_safe_upload_path(f"logos/{filename}", expected_subfolder="logos")
    return send_file(path)
