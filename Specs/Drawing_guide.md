# Drawing guide

## Current image-based design

Gemini Live (`gemini-3.8-live`) handles conversation and speaks the current step.
Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`) generates the drawing image.
Separate Gemini 3.8 Flash calls review the pixels and research references.
There are no runtime object templates, generated vector coordinates, local LLMs,
or Live preview/create/review-token exchanges in this drawing flow.

1. Look up a reviewed image lesson in PostgreSQL first.
2. On a cache miss, generate one simple image with six color-coded stroke groups.
   The AI chooses every shape and its position. Colors only encode drawing order.
3. The Pi reveals these groups cumulatively and converts them to the existing warm
   display palette. Earlier pixels remain fixed. Each step is a full 640x480 PNG.
4. Flash first identifies the final image without the object label. A separate
   request reviews the six displayed steps and supplies matching spoken instructions.
   Require high-confidence recognition, simple shapes, small additions, cumulative
   progress, intact layout and no printed text. All checks must pass.
5. If rejected, search the broad web (blogs, education sites and public social/video
   sources). Retrieve up to three candidate pages. Only successfully retrieved
   instructional content may be used; page access does not mean a video was watched.
6. Flash reviews the reference method, then Lite generates one replacement image.
   Review its displayed steps again. Never show an unchecked result.
7. Save accepted images, instructions, exact-content digest, model/policy version
   and review together. Reuse unchanged approved lessons without new generation.

Generation is not guaranteed: two candidates can both fail. In that case explain
that the drawing is not ready; do not automatically redirect the child to a story.
The pipeline has a 240-second total budget and no SDK transport retries.

## Teaching and progress

Show one cumulative image at a time. Speak only that step, translating into the
child's language as needed. Wait for explicit completion of the current step.
“Not yet,” silence, questions and repeated confirmations do not advance it.
“I'm done” advances one step, not the whole lesson. Keep the image visible through
speech and interruptions. Pause only when requested. Save progress after every
confirmation and permit resuming a paused lesson. After all six steps, acknowledge
the shapes and effort without claiming to see the child's paper; invite another
attempt only if wanted.

The display reports preparing, creating, checking or finding a simpler method.
Normal silence timers are suspended during bounded preparation. Explicit stop,
cancellation and the overall session limit still apply. Cancelled jobs cannot
publish late images or cache a lesson.

## Storage and background discovery

Database `drawing_guide`, schema `drawings`, accessed locally as `tutor_app` through
peer authentication. No new database password is needed.

- `image_lessons`: reviewed image lessons, unique by canonical object and policy/model version.
- `image_attempts`: six-step progress linked to the exact saved lesson.
- `reference_pages`: unreviewed linked tutorial titles, URLs and referring page.

When a reference page is retrieved, a bounded background worker scans that public
HTML page for related drawing links and stores up to 40. It does not crawl
recursively, log in to websites or mark discovered links as approved lessons.
Future research checks these saved leads. Discovery failures do not fail teaching.
Old vector tables remain as historical records and cannot supply image lessons.

## Evaluation and deployment

2026-11-07 image tests: butterfly approved in 17.207 seconds; bunny approved in
14.756 seconds. A subsequent fresh bunny failed both direct and grounded review,
so these timings are examples rather than a success-rate claim. Earlier six-panel
image generation changed previous strokes; the current single-image reveal avoids
that drift structurally. Reviewed test lessons are ordinary AI-generated cache
entries, not source-code templates.

Evidence and complete results: `design-previews/image-rebuild/`.
Paid test entry points: `deploy/check-image-lessons.py` and
`deploy/check-image-live.py`. They require explicit billable permission. The Live
check uses rollback-only test transactions. Unit tests use synthetic images and
fake model results; they do not demonstrate recognition quality.

Configuration: `TUTOR_DRAWING_IMAGE_MODEL=gemini-3.1-flash-lite-image` and
`TUTOR_DRAWING_REVIEW_MODEL=gemini-3.8-flash`. Client creation remains behind the
existing billing/credential gate. Images are generated artwork, not photographs
of the child. The earlier vector planner/reviewer tools remain historical test
utilities; production imports `image_guide`, `image_lessons` and `image_store`.

## Conversational alternatives and beginner simplicity

Requests such as “another way,” “different steps,” “make it easier,” or a changed
pose/style call `lookup` with `new_variant=true` and a short `preferences` summary.
They bypass the cache and generate a newly reviewed lesson for the same object.
Each accepted version gets a separate database row; existing attempts retain their
original images and progress. Ordinary repeat requests reuse the selected lesson.

The v3 review policy favors separate basic circles/ovals and short C/U curves.
Long winding anatomical contours count as difficult even if technically one stroke.
Flash first proposes a simple six-addition construction; Lite renders it. The
reviewer checks requested preferences and compares a new version against the prior
image for a meaningful change, not merely recoloring or resizing. Older lessons
remain stored but do not satisfy the new policy for ordinary cache reuse.

Live may rephrase instructions, answer questions and explain a shape naturally.
These conversations do not advance a step; explicit completion still does. The
app must not claim it has only one drawing method. Generation/review can still
fail; explain the actual inability to prepare an acceptable version at that time.

## Daily drawing allowance

Permit two new drawing lesson starts per device per calendar day, resetting at
midnight in America/Chicago time. A fresh start counts whether generated or
cached; another version or starting the same drawing again counts too. Repeating,
helping with, confirming steps, and resuming an unfinished lesson do not consume
another allowance. Failed/cancelled preparation before a lesson starts does not
count. The allowance persists across app restarts and device reboots in PostgreSQL.
Check it before paid generation and enforce it atomically when creating the lesson
attempt. At the limit, explain gently that new drawings are available tomorrow;
allow continuing an existing lesson and leave the child's choice of another
activity open. Do not bypass the limit through other visual tools or spoken steps.
Accounting starts when this feature is enabled; older attempts have no reliable
start timestamp and are retained without retroactive counting.
