"""Quota behavior and opt-in PostgreSQL tests using isolated temporary tables."""
from contextlib import contextmanager
import os
import unittest
from unittest.mock import Mock

from tutor.image_store import ImageLessonStore, DailyDrawingLimit
from tutor.image_guide import ImageDrawingGuide
from test_image_lessons import Store, lesson


class QuotaGuideTests(unittest.TestCase):
    def test_denial_preserves_active_lesson_and_avoids_generation_and_display_changes(self):
        store, pipeline, emit = Store(), Mock(version='test', budget=240), Mock()
        pipeline.prepare.return_value = lesson()
        guide = ImageDrawingGuide(store, pipeline)
        guide.handle({'action':'lookup','object':'bunny'}, emit, 1)
        attempt, plan = guide.attempt, guide.plan
        emit.reset_mock()
        pipeline.prepare.reset_mock()
        store.check_daily_limit = Mock(side_effect=DailyDrawingLimit())
        result = guide.handle({'action':'lookup','object':'butterfly','new_variant':True}, emit, 2)
        self.assertEqual(result['status'], 'daily_limit_reached')
        pipeline.prepare.assert_not_called()
        emit.assert_not_called()
        self.assertEqual(guide.attempt, attempt)
        self.assertIs(guide.plan, plan)
        self.assertEqual(guide.handle({'action':'repeat'}, emit, 2)['step'], 1)


@unittest.skipUnless(os.environ.get('LIBBY_TEST_POSTGRES') == '1', 'Pi PostgreSQL integration only')
class QuotaPostgresTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.conn = psycopg.connect(host='/var/run/postgresql', dbname='drawing_guide', user='tutor_app')
        self.conn.execute('CREATE TEMP TABLE image_lessons (LIKE drawings.image_lessons INCLUDING ALL)')
        self.conn.execute('CREATE TEMP TABLE image_attempts (LIKE drawings.image_attempts INCLUDING ALL)')
        self.conn.commit()
        conn = self.conn
        class TempStore(ImageLessonStore):
            @contextmanager
            def connection(self):
                class Adapter:
                    def execute(self, sql, params=None):
                        return conn.execute(sql.replace('drawings.', 'pg_temp.'), params)
                with conn.transaction():
                    yield Adapter()
        self.store = TempStore()
        self.plan = lesson()

    def tearDown(self):
        self.conn.close()  # TEMP tables disappear; production records are untouched.

    def test_two_starts_then_cached_new_and_variant_denied_resume_allowed(self):
        self.store.check_daily_limit('bunny', 'test')
        first = self.store.begin_image('bunny', 'test', self.plan)
        self.store.begin_image('cat', 'test', self.plan)
        for key in ('bunny', 'cat', 'butterfly'):
            with self.assertRaises(DailyDrawingLimit):
                self.store.check_daily_limit(key, 'test')
            with self.assertRaises(DailyDrawingLimit):
                self.store.begin_image(key, 'test', self.plan)
        with self.assertRaises(DailyDrawingLimit):
            self.store.begin_image('bunny', 'test', self.plan, new_variant=True)
        self.store.pause_image(first[1])
        self.store.check_daily_limit('bunny', 'test', resume=True)
        resumed = self.store.begin_image('bunny', 'test', self.plan, resume=True)
        self.assertEqual(resumed[1], first[1])
        self.assertEqual(self.store.advance_image(first[1], 0), 1)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM pg_temp.image_attempts').fetchone()[0], 2)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM pg_temp.image_lessons').fetchone()[0], 2)

    def test_previous_day_does_not_block_new_day_and_new_store_preserves_count(self):
        self.store.begin_image('bunny', 'test', self.plan)
        self.store.begin_image('cat', 'test', self.plan)
        another_store = type(self.store)()
        with self.assertRaises(DailyDrawingLimit):
            another_store.check_daily_limit('fish', 'test')
        self.conn.execute("UPDATE pg_temp.image_attempts SET started_at=clock_timestamp()-interval '2 days'")
        self.conn.commit()
        another_store.check_daily_limit('fish', 'test')
        another_store.begin_image('fish', 'test', self.plan)
