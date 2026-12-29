import tempfile, pathlib, sqlite3, shutil
from awm_reliability import version_info, sqlite_backup, migrate, project_identity
assert version_info()["version"]
with tempfile.TemporaryDirectory() as td:
    td=pathlib.Path(td); db=td/"a.db"
    con=sqlite3.connect(db); con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t(x)"); con.execute("INSERT INTO t VALUES(1)"); con.commit()
    r=sqlite_backup(db, td/"bak.db"); assert r["ok"] and r["integrity"]=="ok", r
    con.close()
    m1=migrate(db); assert m1["ok"] and m1["applied"]==[1], m1
    m2=migrate(db); assert m2["ok"] and m2["applied"]==[], m2
    bad=migrate(db, [(2,"CREATE TABLEx broken")]); assert not bad["ok"]
    con=sqlite3.connect(db); assert con.execute("SELECT x FROM t").fetchone()[0]==1; con.close()
    proj=td/"proj"; a=project_identity(proj); b=project_identity(proj)
    assert a["project_id"]==b["project_id"] and not b["created"]
    moved=td/"proj2"; shutil.move(proj,moved)
    assert project_identity(moved)["project_id"]==a["project_id"]
    assert project_identity(moved, copy=True)["project_id"]!=a["project_id"]
print("reliability ok")
