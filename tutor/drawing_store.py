"""Local PostgreSQL lesson cache and anonymous progress; no transcript storage."""
from contextlib import contextmanager
from uuid import uuid4
from .drawing_vision import plan_hash


class StorageUnavailable(RuntimeError):
    pass


class DrawingStore:
    def save_reference_links(self, references):
        """Store discovered titles/URLs separately from reviewed lesson plans."""
        with self.connection() as conn:
            for reference in references[:40]:
                conn.execute('INSERT INTO drawings.reference_pages(url,title,discovered_from) '
                    'VALUES (%s,%s,%s) ON CONFLICT(url) DO UPDATE SET '
                    'title=excluded.title, discovered_from=excluded.discovered_from, discovered_at=now()',
                    (reference['url'], reference['title'], reference['discovered_from']))

    def find_references(self, key, limit=3):
        with self.connection() as conn:
            rows = conn.execute("SELECT url,title,discovered_from FROM drawings.reference_pages "
                "WHERE to_tsvector('simple',title || ' ' || url) @@ plainto_tsquery('simple',%s) "
                "ORDER BY discovered_at DESC LIMIT %s", (key, min(5, max(1, limit)))).fetchall()
            return [dict(zip(('url', 'title', 'discovered_from'), row)) for row in rows]

    @contextmanager
    def connection(self):
        # Lazy import: standby, offline mode and ordinary conversation need no DB.
        try:
            import psycopg
        except ImportError:
            raise StorageUnavailable('Drawing storage is unavailable') from None
        try:
            # Peer authentication: the systemd orangepi user maps to tutor_app.
            # No password, dotenv loading, remote host, or child-supplied SQL.
            with psycopg.connect(host='/var/run/postgresql', port=5432,
                                 dbname='drawing_guide', user='tutor_app',
                                 connect_timeout=3,
                                 options='-c statement_timeout=3000 -c lock_timeout=2000') as conn:
                yield conn
        except psycopg.Error:
            raise StorageUnavailable('Drawing storage is unavailable') from None

    def lookup(self, key):
        with self.connection() as conn:
            row = conn.execute('SELECT plan FROM drawings.lessons WHERE object_key=%s AND reusable', (key,)).fetchone()
            return row[0] if row else None

    def reviewed(self, key, plan, reviewer):
        with self.connection() as conn:
            row = conn.execute('SELECT result FROM drawings.visual_reviews '
                'WHERE object_key=%s AND plan_hash=%s AND reviewer=%s',
                (key, plan_hash(plan), reviewer)).fetchone()
            return bool(row and row[0].get('approved') is True)

    def save_review(self, key, plan, result):
        from psycopg.types.json import Jsonb
        with self.connection() as conn:
            conn.execute('INSERT INTO drawings.visual_reviews(object_key,plan_hash,reviewer,result) '
                'VALUES (%s,%s,%s,%s) ON CONFLICT(object_key,plan_hash,reviewer) '
                'DO UPDATE SET result=excluded.result, created_at=now()',
                (key, plan_hash(plan), result['reviewer'], Jsonb(result)))

    def invalidate(self, key, plan):
        """Keep historical attempts attached to the exact plan they used."""
        from psycopg.types.json import Jsonb
        with self.connection() as conn:
            row = conn.execute('SELECT plan FROM drawings.lessons WHERE object_key=%s FOR UPDATE', (key,)).fetchone()
            if row and row[0] == plan:
                conn.execute('UPDATE drawings.attempts SET plan_snapshot=%s '
                             'WHERE object_key=%s AND plan_snapshot IS NULL', (Jsonb(plan), key))
                conn.execute('UPDATE drawings.lessons SET reusable=false WHERE object_key=%s', (key,))

    def begin(self, key, plan=None, resume=False, reviewer=None):
        """Cache once and start/resume atomically; concurrent writers reuse the winner."""
        from psycopg.types.json import Jsonb
        with self.connection() as conn:
            if plan is not None:
                conn.execute('INSERT INTO drawings.lessons(object_key, plan) VALUES (%s,%s) '
                             'ON CONFLICT (object_key) DO UPDATE SET plan=excluded.plan, reusable=true '
                             'WHERE NOT drawings.lessons.reusable', (key, Jsonb(plan)))
            row = conn.execute('SELECT plan FROM drawings.lessons WHERE object_key=%s FOR UPDATE', (key,)).fetchone()
            if not row:
                raise StorageUnavailable('Drawing lesson is unavailable')
            saved = row[0]
            if reviewer:
                reviewed = conn.execute('SELECT result FROM drawings.visual_reviews '
                    'WHERE object_key=%s AND plan_hash=%s AND reviewer=%s',
                    (key, plan_hash(saved), reviewer)).fetchone()
                if not reviewed or reviewed[0].get('approved') is not True:
                    raise StorageUnavailable('Drawing lesson has not passed visual review')
            attempt = None
            if resume:
                attempt = conn.execute("SELECT id, completed_steps FROM drawings.attempts "
                    "WHERE object_key=%s AND plan_snapshot IS NULL AND status IN ('active','paused') "
                    "ORDER BY updated_at DESC LIMIT 1 FOR UPDATE", (key,)).fetchone()
            if attempt:
                identifier, completed = attempt
                conn.execute("UPDATE drawings.attempts SET status='active', updated_at=now() WHERE id=%s", (identifier,))
            else:
                identifier, completed = uuid4(), 0
                conn.execute("INSERT INTO drawings.attempts(id, object_key, total_steps, status) "
                             "VALUES (%s,%s,%s,'active')", (identifier, key, len(saved['steps'])))
            return saved, str(identifier), completed

    def advance(self, identifier, expected):
        with self.connection() as conn:
            row = conn.execute("UPDATE drawings.attempts SET completed_steps=completed_steps+1, "
                "status=CASE WHEN completed_steps+1=total_steps THEN 'completed' ELSE 'active' END, "
                "updated_at=now() WHERE id=%s AND completed_steps=%s AND status='active' "
                "RETURNING completed_steps", (identifier, expected)).fetchone()
            if not row:
                raise StorageUnavailable('Drawing progress changed; resume the lesson')
            return row[0]

    def pause(self, identifier):
        with self.connection() as conn:
            conn.execute("UPDATE drawings.attempts SET status='paused', updated_at=now() "
                         "WHERE id=%s AND status='active'", (identifier,))
