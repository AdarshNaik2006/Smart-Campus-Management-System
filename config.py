import os
from datetime import timedelta
from urllib.parse import quote_plus
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _build_database_uri() -> str:
    """Resolve database URI from environment variables.

    Supports MySQL (via mysqlconnector or pymysql) as primary RDBMS, and SQLite
    as a local fallback when MySQL is unavailable in the local environment.
    """
    explicit_url = os.getenv("DATABASE_URL", "").strip()
    if explicit_url:
        return explicit_url

    backend = os.getenv("DB_BACKEND", "mysql").strip().lower()
    if backend == "sqlite":
        instance_dir = os.path.join(BASE_DIR, "instance")
        os.makedirs(instance_dir, exist_ok=True)
        db_path = os.path.join(instance_dir, "smart_campus.db")
        return f"sqlite:///{db_path}"

    host = os.getenv("MYSQL_HOST", "localhost")
    port = os.getenv("MYSQL_PORT", "3306")
    user = os.getenv("MYSQL_USER", "root")
    password = quote_plus(os.getenv("MYSQL_PASSWORD", ""))
    database = os.getenv("MYSQL_DATABASE", "smart_campus_db")
    driver = os.getenv("MYSQL_DRIVER", "mysqlconnector")
    return f"mysql+{driver}://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"

def _build_database_engine_options() -> dict:
    options = {"pool_pre_ping": True}

    ssl_ca = os.getenv("MYSQL_SSL_CA", "").strip()
    if ssl_ca:
        options["connect_args"] = {
            "ssl_ca": ssl_ca,
            "ssl_verify_cert": True,
            "ssl_verify_identity": True,
        }

    return options


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY") or os.urandom(32).hex()
    SQLALCHEMY_DATABASE_URI = _build_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = _build_database_engine_options()

    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH_MB", "10")) * 1024 * 1024

    ALLOWED_ASSIGNMENT_EXTENSIONS = {"pdf", "doc", "docx"}
    ALLOWED_MATERIAL_EXTENSIONS = {"pdf", "ppt", "pptx", "doc", "docx"}
    ALLOWED_NOTICE_EXTENSIONS = {"pdf", "docx", "txt"}
    ALLOWED_COMPLAINT_EXTENSIONS = {"pdf", "doc", "docx", "png", "jpg", "jpeg"}
    ALLOWED_LOGO_EXTENSIONS = {"png", "jpg", "jpeg", "svg", "webp"}

    DEFAULT_ATTENDANCE_THRESHOLD = 75.0
    DEFAULT_LOW_MARKS_THRESHOLD = 40.0
    DEFAULT_LOW_SUBJECTS_COUNT_THRESHOLD = 2

    PREDICTION_MODEL_PATH = (
        os.path.normpath(os.getenv("PREDICTION_MODEL_PATH", "").strip())
        if os.getenv("PREDICTION_MODEL_PATH", "").strip()
        and os.path.isabs(os.getenv("PREDICTION_MODEL_PATH", "").strip())
        else os.path.normpath(
            os.path.join(
                BASE_DIR,
                os.getenv("PREDICTION_MODEL_PATH", "").strip()
                or os.path.join("ml_experiments", "outputs", "train_val_test", "best_model_overall.joblib"),
            )
        )
    )


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}
