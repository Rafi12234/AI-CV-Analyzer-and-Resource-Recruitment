"""Interactive local setup. Run from backend with python -m app.setup_local."""
import getpass
import secrets
from pathlib import Path
from dotenv import dotenv_values, set_key
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from .config import ROOT

def main():
    env = ROOT / ".env"
    if not env.exists():
        env.write_text((ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    cfg = dotenv_values(env)
    host = input(f"MySQL host [{cfg.get('DB_HOST') or '127.0.0.1'}]: ").strip() or cfg.get("DB_HOST") or "127.0.0.1"
    user = input(f"MySQL user [{cfg.get('DB_USER') or 'root'}]: ").strip() or cfg.get("DB_USER") or "root"
    port = int(input(f"MySQL port [{cfg.get('DB_PORT') or 3306}]: ").strip() or cfg.get("DB_PORT") or 3306)
    password = getpass.getpass("MySQL password (Enter to keep existing): ") or cfg.get("DB_PASSWORD") or ""
    name = cfg.get("DB_NAME") or "cv_mapping_db"
    e = create_engine(URL.create("mysql+pymysql", username=user, password=password, host=host, port=port, database=name))
    from .auth import hash_password
    with e.begin() as c:
        c.execute(text("SELECT version_number FROM schema_migrations WHERE version_number='1.0.0'")).one()
        exists = c.execute(text("SELECT COUNT(*) FROM app_users WHERE role='owner'")).scalar_one()
        if not exists:
            full_name = input("Owner name: ").strip()
            email = input("Owner email: ").strip().lower()
            if not full_name or len(full_name) > 200 or "@" not in email or len(email) > 254:
                raise SystemExit("Enter a valid name and email.")
            pw = getpass.getpass("Owner password (12+ characters): ")
            if pw != getpass.getpass("Confirm owner password: "):
                raise SystemExit("Passwords do not match.")
            c.execute(text("INSERT INTO app_users(full_name,email,password_hash,role) VALUES(:n,:e,:p,'owner')"),
                      {"n": full_name, "e": email, "p": hash_password(pw)})
        else:
            print("An owner already exists; existing account preserved.")
    for k,v in {"DB_HOST":host,"DB_PORT":str(port),"DB_USER":user,"DB_PASSWORD":password,"DB_NAME":name,
                "APP_SECRET":cfg.get("APP_SECRET") or secrets.token_urlsafe(48)}.items():
        set_key(str(env),k,v)
    print("Database verified. Edit backend/.env and add GEMINI_API_KEY.")

if __name__ == "__main__":
    main()
