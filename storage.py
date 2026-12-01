"""사용자별 설정과 수집 결과 저장. 배포 환경에서는 PostgreSQL만 허용한다."""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS accounts (
        id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL, failed_attempts INTEGER NOT NULL DEFAULT 0,
        locked_until TEXT, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS preferences (
        user_id TEXT PRIMARY KEY, description TEXT NOT NULL,
        include_terms TEXT NOT NULL, exclude_terms TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS sources (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, url TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT '대기', last_success TEXT, error TEXT,
        UNIQUE(user_id, url))""",
    """CREATE TABLE IF NOT EXISTS source_rules (
        source_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
        include_terms TEXT NOT NULL, exclude_terms TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS posts (
        user_id TEXT NOT NULL, url TEXT NOT NULL, source_id TEXT NOT NULL,
        title TEXT NOT NULL, body TEXT NOT NULL, body_ok INTEGER NOT NULL,
        deadline TEXT, eligibility TEXT, relevance TEXT,
        matched_terms TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
        is_new INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id, url))""",
)

class Database:
    def __init__(self, database_url="", local_demo=False, local_path="local_demo.sqlite3"):
        self.local_demo = local_demo
        self.database_url = database_url
        self.local_path = local_path
        if not local_demo and not database_url.startswith(("postgresql://", "postgres://")):
            raise ValueError("배포 환경에는 외부 PostgreSQL DATABASE_URL이 필요합니다.")
        self._init_schema()

    @contextmanager
    def connection(self):
        if self.local_demo:
            conn = sqlite3.connect(self.local_path)
            conn.row_factory = sqlite3.Row
        else:
            import psycopg
            conn = psycopg.connect(self.database_url)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _sql(self, statement):
        return statement if self.local_demo else statement.replace("?", "%s")

    def _init_schema(self):
        with self.connection() as conn:
            for statement in SCHEMA:
                conn.execute(statement)

    def _rows(self, statement, params=()):
        with self.connection() as conn:
            cursor = conn.execute(self._sql(statement), params)
            rows = cursor.fetchall()
            return [dict(row) if self.local_demo else dict(zip([x.name for x in cursor.description], row)) for row in rows]

    def preferences(self, user_id):
        rows = self._rows("SELECT * FROM preferences WHERE user_id=?", (user_id,))
        if not rows:
            return {"description": "", "include_terms": [], "exclude_terms": []}
        row = rows[0]
        row["include_terms"] = json.loads(row["include_terms"])
        row["exclude_terms"] = json.loads(row["exclude_terms"])
        return row

    def save_preferences(self, user_id, description, include, exclude):
        with self.connection() as conn:
            conn.execute(self._sql("""INSERT INTO preferences VALUES (?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET description=excluded.description,
            include_terms=excluded.include_terms, exclude_terms=excluded.exclude_terms"""),
            (user_id, description, json.dumps(include, ensure_ascii=False), json.dumps(exclude, ensure_ascii=False)))

    def sources(self, user_id):
        rows = self._rows("""SELECT s.*, r.include_terms AS rule_include,
            r.exclude_terms AS rule_exclude FROM sources s
            LEFT JOIN source_rules r ON s.id=r.source_id AND s.user_id=r.user_id
            WHERE s.user_id=? ORDER BY s.url""", (user_id,))
        for row in rows:
            row["custom_rules"] = row["rule_include"] is not None
            row["rule_include"] = json.loads(row["rule_include"]) if row["custom_rules"] else []
            row["rule_exclude"] = json.loads(row["rule_exclude"]) if row["custom_rules"] else []
        return rows

    def effective_terms(self, source, preferences):
        if source["custom_rules"]:
            return source["rule_include"], source["rule_exclude"]
        return preferences["include_terms"], preferences["exclude_terms"]

    def save_source_rules(self, user_id, source_id, include, exclude):
        with self.connection() as conn:
            conn.execute(self._sql("""INSERT INTO source_rules VALUES (?,?,?,?)
                ON CONFLICT(source_id) DO UPDATE SET include_terms=excluded.include_terms,
                exclude_terms=excluded.exclude_terms"""),
                (source_id, user_id, json.dumps(include, ensure_ascii=False),
                 json.dumps(exclude, ensure_ascii=False)))

    def clear_source_rules(self, user_id, source_id):
        with self.connection() as conn:
            conn.execute(self._sql("DELETE FROM source_rules WHERE user_id=? AND source_id=?"),
                         (user_id, source_id))

    def add_source(self, user_id, url):
        with self.connection() as conn:
            conn.execute(self._sql("""INSERT INTO sources(id,user_id,url) VALUES (?,?,?)
            ON CONFLICT(user_id,url) DO NOTHING"""), (str(uuid.uuid4()), user_id, url))

    def delete_source(self, user_id, source_id):
        with self.connection() as conn:
            conn.execute(self._sql("DELETE FROM posts WHERE user_id=? AND source_id=?"), (user_id, source_id))
            conn.execute(self._sql("DELETE FROM source_rules WHERE user_id=? AND source_id=?"), (user_id, source_id))
            conn.execute(self._sql("DELETE FROM sources WHERE user_id=? AND id=?"), (user_id, source_id))

    def source_status(self, user_id, source_id, status, error=""):
        now = datetime.now(timezone.utc).isoformat() if status == "성공" else None
        with self.connection() as conn:
            conn.execute(self._sql("""UPDATE sources SET status=?, error=?,
            last_success=COALESCE(?,last_success) WHERE user_id=? AND id=?"""),
            (status, error[:240], now, user_id, source_id))

    def posts(self, user_id):
        rows = self._rows("""SELECT p.* FROM posts p
            JOIN sources s ON s.id=p.source_id AND s.user_id=p.user_id
            WHERE p.user_id=? AND s.status='성공'
              AND p.last_seen=(SELECT MAX(p2.last_seen) FROM posts p2
                               WHERE p2.user_id=p.user_id AND p2.source_id=p.source_id)
            ORDER BY p.first_seen DESC""", (user_id,))
        for row in rows:
            row["matched_terms"] = json.loads(row["matched_terms"] or "[]")
        return rows

    def save_posts(self, user_id, source_id, items, include, exclude):
        from classifier import classify, deadline_from_text, eligibility_from_text
        initial = not bool(self._rows("SELECT url FROM posts WHERE user_id=? AND source_id=? LIMIT 1", (user_id, source_id)))
        now = datetime.now(timezone.utc).isoformat()
        with self.connection() as conn:
            for item in items:
                body = item.get("body", "")
                body_ok = bool(item.get("body_ok"))
                relevance, matched = classify(item["title"], body, body_ok, include, exclude, item["url"])
                deadline = deadline_from_text(body or item["title"])
                values = (user_id, item["url"], source_id, item["title"], body[:12000],
                    int(body_ok), deadline.isoformat() if deadline else None,
                    item.get("eligibility") or eligibility_from_text(body), relevance,
                    json.dumps(matched, ensure_ascii=False), now, now, int(not initial))
                conn.execute(self._sql("""INSERT INTO posts
                (user_id,url,source_id,title,body,body_ok,deadline,eligibility,relevance,
                 matched_terms,first_seen,last_seen,is_new)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(user_id,url) DO UPDATE SET title=excluded.title, body=excluded.body,
                body_ok=excluded.body_ok, deadline=excluded.deadline,
                eligibility=excluded.eligibility,
                relevance=excluded.relevance, matched_terms=excluded.matched_terms,
                last_seen=excluded.last_seen"""), values)

    def clear_new_flags(self, user_id):
        with self.connection() as conn:
            conn.execute(self._sql("UPDATE posts SET is_new=0 WHERE user_id=?"), (user_id,))

    def reclassify(self, user_id, include, exclude):
        from classifier import classify
        preferences = {"include_terms": include, "exclude_terms": exclude}
        rules = {source["id"]: self.effective_terms(source, preferences)
                 for source in self.sources(user_id)}
        with self.connection() as conn:
            for post in self.posts(user_id):
                source_include, source_exclude = rules.get(post["source_id"], (include, exclude))
                relevance, matched = classify(post["title"], post["body"], bool(post["body_ok"]), source_include, source_exclude, post["url"])
                conn.execute(self._sql("UPDATE posts SET relevance=?, matched_terms=? WHERE user_id=? AND url=?"),
                    (relevance, json.dumps(matched, ensure_ascii=False), user_id, post["url"]))


