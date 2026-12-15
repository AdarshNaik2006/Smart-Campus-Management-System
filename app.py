import os
from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import current_user, logout_user

from config import Config
from database.db import csrf, db, login_manager
from database.models import InstitutionSettings, Notification, User


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @app.before_request
    def enforce_active_session():
        if current_user.is_authenticated and not current_user.is_active:
            if request.endpoint not in {"auth.login", "auth.logout", "auth.serve_logo", "static"}:
                logout_user()
                flash("Your account has been deactivated. Please contact the Administrator.", "danger")
                return redirect(url_for("auth.login"))

    # Register Modular Blueprints
    from routes.auth import auth_bp
    from routes.admin import admin_bp
    from routes.student import student_bp
    from routes.faculty import faculty_bp
    from routes.attendance import attendance_bp
    from routes.marks import marks_bp
    from routes.assignments import assignments_bp
    from routes.materials import materials_bp
    from routes.notices import notices_bp
    from routes.complaints import complaints_bp
    from routes.timetable import timetable_bp
    from routes.analytics import analytics_bp
    from routes.notifications import notifications_bp
    from routes.prediction import prediction_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(faculty_bp)
    app.register_blueprint(attendance_bp)
    app.register_blueprint(marks_bp)
    app.register_blueprint(assignments_bp)
    app.register_blueprint(materials_bp)
    app.register_blueprint(notices_bp)
    app.register_blueprint(complaints_bp)
    app.register_blueprint(timetable_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(prediction_bp)

    @app.context_processor
    def inject_global_context():
        try:
            settings = InstitutionSettings.query.first()
        except Exception:
            settings = None

        unread_count = 0
        if current_user.is_authenticated:
            try:
                unread_count = Notification.query.filter_by(
                    user_id=current_user.id, is_read=False
                ).count()
            except Exception:
                unread_count = 0

        return {
            "institution": settings,
            "unread_notifications_count": unread_count,
        }

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def file_too_large(error):
        return render_template("errors/413.html"), 413

    return app


app = create_app()

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        from database.init_db import ensure_vtu_schema, seed_reference_data
        ensure_vtu_schema()
        seed_reference_data()

    port = int(os.getenv("APP_PORT", "5000"))
    debug = os.getenv("FLASK_ENV", "development") == "development"
    app.run(host="127.0.0.1", port=port, debug=debug)
