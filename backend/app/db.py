import json
from sqlalchemy import create_engine, text, event
from sqlalchemy.engine import URL
from .config import settings as s

engine = create_engine(
    URL.create("mysql+pymysql", username=s.db_user, password=s.db_password,
               host=s.db_host, port=s.db_port, database=s.db_name,
               query={"charset": "utf8mb4"}),
    pool_pre_ping=True, pool_recycle=1800, pool_size=5, max_overflow=5,
    connect_args={"connect_timeout": 8, "read_timeout": 30, "write_timeout": 30},
    hide_parameters=True,
)

@event.listens_for(engine, "connect")
def set_utc(dbapi_conn, _):
    with dbapi_conn.cursor() as cur:
        cur.execute("SET time_zone = '+00:00'")

def run(c, sql, /, **params):
    return c.execute(text(sql), params)

def rows(c, sql, /, **p):
    return [dict(r) for r in run(c, sql, **p).mappings().all()]

def one(c, sql, /, **p):
    r = run(c, sql, **p).mappings().first()
    return dict(r) if r else None

def insert(c, sql, /, **p):
    return int(run(c, sql, **p).lastrowid)

def dump(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False) if v is not None else None

def load(v):
    if isinstance(v, (str, bytes)):
        try:
            return json.loads(v)
        except (TypeError, ValueError):
            return v
    return v

def verify_schema():
    with engine.connect() as c:
        result = one(c, "SELECT version_number FROM schema_migrations WHERE version_number='1.0.0'")
        if not result:
            raise RuntimeError("Import database/CV_Mapping_Database_Setup.sql first.")
