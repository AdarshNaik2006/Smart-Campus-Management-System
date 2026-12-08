from datetime import datetime, timezone
from database.db import db
from database.models import Notification


def create_notification(user_id: int, title: str, message: str, category: str = "system", link_url: str = None, commit: bool = False) -> Notification:
    notif = Notification(
        user_id=user_id,
        title=title[:200],
        message=message,
        category=category,
        link_url=link_url,
        is_read=False,
    )
    db.session.add(notif)
    if commit:
        db.session.commit()
    return notif


def create_bulk_notifications(user_ids: list[int], title: str, message: str, category: str = "system", link_url: str = None, commit: bool = False) -> int:
    unique_ids = list(dict.fromkeys(uid for uid in user_ids if uid))
    for uid in unique_ids:
        db.session.add(
            Notification(
                user_id=uid,
                title=title[:200],
                message=message,
                category=category,
                link_url=link_url,
                is_read=False,
            )
        )
    if commit:
        db.session.commit()
    return len(unique_ids)


def mark_notification_read(notification_id: int, user_id: int) -> bool:
    notif = Notification.query.filter_by(id=notification_id, user_id=user_id).first()
    if not notif:
        return False
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.commit()
    return True


def mark_all_notifications_read(user_id: int) -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    count = (
        Notification.query.filter_by(user_id=user_id, is_read=False)
        .update({"is_read": True, "read_at": now})
    )
    db.session.commit()
    return count
