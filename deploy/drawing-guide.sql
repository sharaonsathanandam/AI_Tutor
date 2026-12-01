-- Run as tutor_app in drawing_guide. Additive and safe to reapply.
BEGIN;
CREATE TABLE IF NOT EXISTS drawings.reference_pages (
    url text PRIMARY KEY CHECK (length(url) BETWEEN 1 AND 2048),
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 240),
    discovered_from text NOT NULL,
    discovered_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS drawings.image_lessons (
    id uuid PRIMARY KEY,
    object_key text NOT NULL CHECK (length(object_key) BETWEEN 1 AND 80),
    version text NOT NULL,
    lesson jsonb NOT NULL CHECK (jsonb_typeof(lesson) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(object_key,version)
);
CREATE TABLE IF NOT EXISTS drawings.image_attempts (
    id uuid PRIMARY KEY,
    lesson_id uuid NOT NULL REFERENCES drawings.image_lessons(id),
    completed_steps integer NOT NULL DEFAULT 0 CHECK (completed_steps BETWEEN 0 AND 6),
    status text NOT NULL CHECK (status IN ('active','paused','completed')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status='completed') = (completed_steps=6))
);
CREATE INDEX IF NOT EXISTS image_attempts_resume ON drawings.image_attempts(lesson_id,updated_at DESC)
    WHERE status IN ('active','paused');
-- Historical attempts have unknown start times; apply accounting from activation.
ALTER TABLE drawings.image_attempts ADD COLUMN IF NOT EXISTS started_at timestamptz;
ALTER TABLE drawings.image_attempts ALTER COLUMN started_at SET DEFAULT clock_timestamp();
ALTER TABLE drawings.image_lessons ADD COLUMN IF NOT EXISTS variant text NOT NULL DEFAULT '';
ALTER TABLE drawings.image_lessons DROP CONSTRAINT IF EXISTS image_lessons_object_key_version_key;
CREATE UNIQUE INDEX IF NOT EXISTS image_lessons_variant ON drawings.image_lessons(object_key,version,variant);
CREATE TABLE IF NOT EXISTS drawings.lessons (
    object_key text PRIMARY KEY CHECK (length(object_key) BETWEEN 1 AND 80),
    plan jsonb NOT NULL CHECK (jsonb_typeof(plan) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS drawings.attempts (
    id uuid PRIMARY KEY,
    object_key text NOT NULL REFERENCES drawings.lessons(object_key),
    completed_steps integer NOT NULL DEFAULT 0,
    total_steps integer NOT NULL CHECK (total_steps BETWEEN 2 AND 12),
    status text NOT NULL CHECK (status IN ('active', 'paused', 'completed')),
    started_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (completed_steps BETWEEN 0 AND total_steps),
    CHECK ((status = 'completed') = (completed_steps = total_steps))
);
CREATE INDEX IF NOT EXISTS attempts_resume ON drawings.attempts(object_key, updated_at DESC)
    WHERE status IN ('active', 'paused');
ALTER TABLE drawings.lessons ADD COLUMN IF NOT EXISTS reusable boolean NOT NULL DEFAULT true;
ALTER TABLE drawings.attempts ADD COLUMN IF NOT EXISTS plan_snapshot jsonb;
CREATE TABLE IF NOT EXISTS drawings.visual_reviews (
    object_key text NOT NULL,
    plan_hash text NOT NULL,
    reviewer text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(object_key, plan_hash, reviewer)
);
COMMIT;
