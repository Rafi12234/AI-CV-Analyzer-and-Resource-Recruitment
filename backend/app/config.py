from pathlib import Path
from dataclasses import dataclass
import os
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

def flag(name, default=False):
    return os.getenv(name, str(default)).lower() in {"true", "1", "yes"}

def integer(name, default, lo=1, hi=10000000):
    n = int(os.getenv(name, str(default)))
    if not lo <= n <= hi:
        raise ValueError(f"Invalid {name}")
    return n

@dataclass(frozen=True)
class Settings:
    db_host: str = os.getenv("DB_HOST", "127.0.0.1")
    db_port: int = integer("DB_PORT", 3306, 1, 65535)
    db_name: str = os.getenv("DB_NAME", "cv_mapping_db")
    db_user: str = os.getenv("DB_USER", "root")
    db_password: str = os.getenv("DB_PASSWORD", "")
    secret: str = os.getenv("APP_SECRET", "")
    cookie_secure: bool = flag("COOKIE_SECURE")
    origins: tuple = tuple(x.strip() for x in os.getenv("APP_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000").split(",") if x.strip())
    keys: tuple = tuple(dict.fromkeys(x.strip() for x in os.getenv("GEMINI_API_KEY", "").split(",") if x.strip()))
    model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    project: str = os.getenv("GEMINI_PROJECT_ID", "local-gemini-project")
    tier: str = os.getenv("GEMINI_SERVICE_TIER", "free_test")
    approved: bool = flag("REAL_CV_PROCESSING_APPROVED")
    rpm: int = integer("GEMINI_RPM", 5)
    tpm: int = integer("GEMINI_TPM", 60000)
    rpd: int = integer("GEMINI_RPD", 50)
    timeout: int = integer("GEMINI_TIMEOUT_SECONDS", 90, 10, 300)
    worker: bool = flag("WORKER_ENABLED", True)
    poll: int = integer("WORKER_POLL_SECONDS", 2, 1, 60)
    attempts: int = integer("MAX_ATTEMPTS", 5, 1, 20)
    max_files: int = integer("MAX_FILES", 500, 1, 500)
    max_mb: int = integer("MAX_FILE_MB", 20, 1, 100)
    max_chars: int = integer("MAX_CV_CHARS", 90000, 1000, 200000)
    max_pages: int = integer("MAX_PAGES", 50, 1, 200)
    storage: Path = Path(os.getenv("STORAGE_DIR", str(ROOT / "storage"))).resolve()

    smtp_host: str = os.getenv("EXAM_SMTP_HOST", "smtp.gmail.com")
    smtp_port: int = integer("EXAM_SMTP_PORT", 465, 1, 65535)
    smtp_user: str = os.getenv("EXAM_SMTP_USER", "")
    smtp_password: str = os.getenv("EXAM_SMTP_APP_PASSWORD", "").replace(" ", "")
    exam_public_url: str = os.getenv("EXAM_PUBLIC_URL", "").rstrip("/")
    exam_worker: bool = flag("EXAM_WORKER_ENABLED", True)

    @property
    def real_allowed(self):
        return self.tier == "paid_approved" and self.approved

settings = Settings()
