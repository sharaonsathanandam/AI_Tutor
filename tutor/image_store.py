"""Reviewed raster lessons and progress, isolated from legacy vector caches."""
from uuid import uuid4
from .drawing_store import DrawingStore, StorageUnavailable
from .image_lessons import validate_lesson


class DailyDrawingLimit(RuntimeError):
    pass


class ImageLessonStore(DrawingStore):
    daily_limit = 2
    day_timezone = 'America/Chicago'

    def _check_daily_count(self, conn):
        count = conn.execute("SELECT count(*) FROM drawings.image_attempts "
            "WHERE (started_at AT TIME ZONE %s)::date = "
            "(clock_timestamp() AT TIME ZONE %s)::date",
            (self.day_timezone, self.day_timezone)).fetchone()[0]
        if count >= self.daily_limit:
            raise DailyDrawingLimit('Two drawing lessons have already been started today')

    def check_daily_limit(self, key, version, resume=False):
        """Reject before generation; begin_image repeats this check atomically."""
        with self.connection() as conn:
            if resume:
                row = conn.execute("SELECT 1 FROM drawings.image_attempts WHERE status IN ('active','paused') "
                    "AND lesson_id=(SELECT id FROM drawings.image_lessons WHERE object_key=%s AND version=%s "
                    "ORDER BY created_at DESC,id DESC LIMIT 1) LIMIT 1", (key, version)).fetchone()
                if row:
                    return
            self._check_daily_count(conn)

    def previous_image(self, key):
        with self.connection() as conn:
            row = conn.execute('SELECT lesson,version FROM drawings.image_lessons WHERE object_key=%s '
                               'ORDER BY created_at DESC,id DESC LIMIT 1', (key,)).fetchone()
            return validate_lesson(row[0], row[1]) if row else None

    def lookup_image(self, key, version):
        with self.connection() as conn:
            row = conn.execute('SELECT lesson FROM drawings.image_lessons WHERE object_key=%s AND version=%s ORDER BY created_at DESC,id DESC LIMIT 1',
                               (key, version)).fetchone()
            return validate_lesson(row[0], version) if row else None

    def begin_image(self, key, version, lesson=None, resume=False, new_variant=False):
        from psycopg.types.json import Jsonb
        if lesson is not None:
            validate_lesson(lesson, version)
        with self.connection() as conn:
            # All starts share a transaction lock, including starts for different objects.
            conn.execute('SELECT pg_advisory_xact_lock(74201982)')
            inserted_id = uuid4()
            if lesson is not None:
                conn.execute('INSERT INTO drawings.image_lessons(id,object_key,version,variant,lesson) '
                    'VALUES (%s,%s,%s,%s,%s) ON CONFLICT(object_key,version,variant) DO NOTHING',
                    (inserted_id, key, version, str(inserted_id) if new_variant else lesson['review']['digest'], Jsonb(lesson)))
            if new_variant:
                row = conn.execute('SELECT id,lesson FROM drawings.image_lessons WHERE id=%s FOR UPDATE', (inserted_id,)).fetchone()
            elif lesson is not None:
                row = conn.execute('SELECT id,lesson FROM drawings.image_lessons '
                    'WHERE object_key=%s AND version=%s AND lesson->\'review\'->>\'digest\'=%s '
                    'ORDER BY created_at DESC LIMIT 1 FOR UPDATE',
                    (key, version, lesson['review']['digest'])).fetchone()
            else:
                row = conn.execute('SELECT id,lesson FROM drawings.image_lessons WHERE object_key=%s AND version=%s '
                                   'ORDER BY created_at DESC,id DESC LIMIT 1 FOR UPDATE', (key,version)).fetchone()
            if not row:
                raise StorageUnavailable('The approved image lesson is missing')
            lesson_id, saved = row
            validate_lesson(saved, version)
            attempt = None
            if resume:
                attempt = conn.execute("SELECT id,completed_steps FROM drawings.image_attempts "
                    "WHERE lesson_id=%s AND status IN ('active','paused') ORDER BY updated_at DESC LIMIT 1 FOR UPDATE",
                    (lesson_id,)).fetchone()
            if attempt:
                identifier, completed = attempt
                conn.execute("UPDATE drawings.image_attempts SET status='active',updated_at=now() WHERE id=%s", (identifier,))
            else:
                self._check_daily_count(conn)
                identifier, completed = uuid4(), 0
                conn.execute("INSERT INTO drawings.image_attempts(id,lesson_id,status) VALUES (%s,%s,'active')",
                             (identifier, lesson_id))
            return saved, str(identifier), completed

    def advance_image(self, identifier, expected):
        with self.connection() as conn:
            row = conn.execute("UPDATE drawings.image_attempts SET completed_steps=completed_steps+1, "
                "status=CASE WHEN completed_steps+1=6 THEN 'completed' ELSE 'active' END, updated_at=now() "
                "WHERE id=%s AND completed_steps=%s AND status='active' RETURNING completed_steps",
                (identifier, expected)).fetchone()
            if not row:
                raise StorageUnavailable('Drawing progress changed; resume the lesson')
            return row[0]

    def pause_image(self, identifier):
        with self.connection() as conn:
            conn.execute("UPDATE drawings.image_attempts SET status='paused',updated_at=now() "
                         "WHERE id=%s AND status='active'", (identifier,))
