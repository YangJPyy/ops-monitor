import sqlite3
from contextlib import closing


class History:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS samples (
                    id TEXT, ts INTEGER, ok INTEGER);
                CREATE INDEX IF NOT EXISTS by_check ON samples(id,ts);
                CREATE INDEX IF NOT EXISTS by_time ON samples(ts);
                CREATE TABLE IF NOT EXISTS streaks (
                    id TEXT PRIMARY KEY, failures INTEGER);
                CREATE TABLE IF NOT EXISTS incidents (
                    n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT,
                    device TEXT, name TEXT, detail TEXT, started INTEGER,
                    recovered INTEGER, seen INTEGER DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS active ON incidents(id)
                    WHERE recovered IS NULL;
            """)

    def record(self, checks, results, threshold, now):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM samples WHERE ts < ?", (now - 86400,))
            db.execute("DELETE FROM incidents WHERE recovered < ?", (now - 30 * 86400,))
            ids = [c["id"] for c in checks]
            marks = ",".join("?" for _ in ids)
            db.execute(f"DELETE FROM streaks WHERE id NOT IN ({marks})", ids)
            db.execute(f"""UPDATE incidents SET recovered=?,seen=1,detail=detail || '（已移除）'
                           WHERE recovered IS NULL AND id NOT IN ({marks})""", [now, *ids])
            rows = []
            for c, result in zip(checks, results, strict=True):
                key, state = c["id"], result["state"]
                db.execute("INSERT INTO samples VALUES (?,?,?)", (key, now, state != "down"))
                prev = db.execute("SELECT failures FROM streaks WHERE id=?", (key,)).fetchone()
                streak = (prev[0] if prev else 0) + 1 if state != "ok" else 0
                db.execute("INSERT OR REPLACE INTO streaks VALUES (?,?)", (key, streak))
                if state == "ok":
                    db.execute("UPDATE incidents SET recovered=?,seen=1 WHERE id=? AND recovered IS NULL",
                               (now, key))
                elif streak >= threshold:
                    db.execute("""INSERT OR IGNORE INTO incidents(id,device,name,detail,started)
                                  VALUES(?,?,?,?,?)""", (key, c["device"], c["name"], result["detail"], now))
                    db.execute("UPDATE incidents SET detail=? WHERE id=? AND recovered IS NULL",
                               (result["detail"], key))
                ratio, count = db.execute("SELECT AVG(ok),COUNT(*) FROM samples WHERE id=?", (key,)).fetchone()
                public = {k: c[k] for k in ("device", "group", "local", "name", "kind", "target", "link")}
                rows.append(dict(public, **result, uptime=round(ratio * 100, 2), samples=count))
            return rows

    def alerts(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("""
                SELECT n,device,name,detail,started,recovered,seen FROM incidents
                ORDER BY recovered IS NULL DESC, n DESC LIMIT 300
            """)]

    def acknowledge(self, n):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE incidents SET seen=1 WHERE n=?", (n,))
