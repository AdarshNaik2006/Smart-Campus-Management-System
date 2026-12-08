from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from database.models import Notification
from services.notification_service import mark_all_notifications_read, mark_notification_read

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notifications_bp.route("/")
@login_required
def list_notifications():
    filter_state = request.args.get("state", "all")
    query = Notification.query.filter_by(user_id=current_user.id)
    if filter_state == "unread":
        query = query.filter_by(is_read=False)
    items = query.order_by(Notification.created_at.desc()).limit(100).all()
    unread_count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
    return render_template(
        "notifications/index.html",
        notifications=items,
        unread_count=unread_count,
        filter_state=filter_state,
    )


@notifications_bp.route("/<int:notif_id>/read", methods=["POST"])
@login_required
def read_one(notif_id):
    mark_notification_read(notif_id, current_user.id)
    next_url = request.form.get("next") or url_for("notifications.list_notifications")
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.route("/read-all", methods=["POST"])
@login_required
def read_all():
    count = mark_all_notifications_read(current_user.id)
    flash(f"Marked {count} notification(s) as read.", "success")
    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.route("/api/unread-count")
@login_required
def unread_count_api():
    count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
    return jsonify({"unread_count": count})
