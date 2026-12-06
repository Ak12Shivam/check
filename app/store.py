import os, json, time, sqlite3, datetime

DB = os.getenv("DB_PATH", "/data/jobs.db")


def _conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init():
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
    with _conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, created REAL, idea TEXT, status TEXT,
            stage TEXT, progress INT, result TEXT, error TEXT)""")
        c.execute("UPDATE jobs SET status='failed', error='The server restarted while this check was running.' "
                  "WHERE status='running'")


def create(job_id, idea):
    with _conn() as c:
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)",
                  (job_id, time.time(), json.dumps(idea), "running", "Queued", 0, None, None))


def update(job_id, **kw):
    cols = ", ".join(f"{k}=?" for k in kw)
    with _conn() as c:
        c.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), job_id))


def get(job_id):
    with _conn() as c:
        r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(r) if r else None


def list_jobs(limit=100):
    with _conn() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        idea = json.loads(r["idea"])
        res = json.loads(r["result"]) if r["result"] else {}
        out.append({
            "id": r["id"], "created": r["created"],
            "title": idea.get("idea", "")[:100], "location": idea.get("location", ""),
            "status": r["status"], "stage": r["stage"], "progress": r["progress"],
            "score": res.get("score"), "verdict": res.get("verdict"), "error": r["error"],
        })
    return out


def stats():
    jobs = list_jobs(100000)
    month_start = time.mktime(datetime.date.today().replace(day=1).timetuple())
    done = [j for j in jobs if j["status"] == "done" and j["score"] is not None]
    return {
        "checks_this_month": sum(1 for j in jobs if j["created"] >= month_start),
        "total_checks": len(jobs),
        "avg_score": round(sum(j["score"] for j in done) / len(done)) if done else None,
        "best_score": max((j["score"] for j in done), default=None),
        "running": sum(1 for j in jobs if j["status"] == "running"),
    }
