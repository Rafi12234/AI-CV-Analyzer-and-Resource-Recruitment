"""Import original DDL into a disposable test DB; no destructive statements."""
import os
import re
from pathlib import Path
import pymysql
from pymysql.constants import CLIENT

database=os.environ.get("DB_NAME","")
if not re.fullmatch(r"cv_mapping_test_[a-zA-Z0-9_]+",database):
    raise SystemExit("Refusing to install schema outside a cv_mapping_test_* database.")
sql=(Path(__file__).resolve().parents[2]/"database"/"CV_Mapping_Database_Setup.sql").read_text(encoding="utf-8")
sql += "\n" + (Path(__file__).resolve().parents[2]/"database"/"CV_Mapping_Examination_Setup.sql").read_text(encoding="utf-8")
sql=sql.replace("cv_mapping_db",database)
with pymysql.connect(host=os.environ.get("DB_HOST","127.0.0.1"),port=int(os.environ.get("DB_PORT","3306")),
     user=os.environ.get("DB_USER","root"),password=os.environ.get("DB_PASSWORD",""),client_flag=CLIENT.MULTI_STATEMENTS,autocommit=True) as c:
    with c.cursor() as cursor:
        for _ in range(2):
            cursor.execute(sql)
            while cursor.nextset():pass
        cursor.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE'",(database,))
        assert cursor.fetchone()[0]==31
print("MySQL schema creation and safe rerun passed.")
