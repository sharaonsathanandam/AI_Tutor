# PostgreSQL on the Orange Pi

Install or reapply the device configuration with:

```sh
sudo sh deploy/install-postgres.sh
```

The installer targets Debian 13 and PostgreSQL 17 from Debian's existing package
repositories. It preserves its generated password on reinstall and backs up
existing cluster configuration under `/var/backups/orangepi-tutor-postgresql/`.

| Setting | Value |
| --- | --- |
| Databases | `ai_tutor`, `drawing_guide` |
| Application role | `tutor_app` |
| `ai_tutor` schema / search path | `app` / `app, public` |
| `drawing_guide` schema / search path | `drawings` / `drawings, public` |
| TCP endpoints | `127.0.0.1:5432`, `[::1]:5432` on the Pi |
| Unix socket directory | `/var/run/postgresql` |
| Password file | `/etc/orangepi-tutor/database.env`, root-only `0600` |
| Drawing DB connection file | `/etc/orangepi-tutor/drawing-guide-database.env`, root-only `0600` |
| Cluster configuration | `/etc/postgresql/17/main/` |
| Data directory | `/var/lib/postgresql/17/main/` |
| Service | `postgresql@17-main` |

The application role is not a superuser and cannot create databases or roles.
Only the `orangepi` operating-system account maps to it through local peer
authentication; loopback TCP connections require its generated SCRAM password.
The role is restricted to these two databases by authentication rules. PostgreSQL is
enabled at boot and does not listen on the device's LAN or setup-hotspot address.

On the Pi, logged in as `orangepi`, connect without handling a password:

```sh
psql -h /var/run/postgresql -U tutor_app -d ai_tutor
psql -h /var/run/postgresql -U tutor_app -d drawing_guide
```

To add or reapply just the drawing database on an existing installation, run
`sudo sh deploy/create-drawing-database.sh`. The main installer also runs this
step. The drawing database and `drawings` schema are owned by `tutor_app`. Both databases use the same existing role and
password. Drawing application connections default to the `drawings` schema.

For administration:

```sh
sudo -u postgres psql -d ai_tutor
sudo systemctl status postgresql@17-main
sudo journalctl -u postgresql@17-main -n 50
sudo pg_lsclusters
```

For a desktop database client, use an SSH tunnel to the Pi and the **remote**
database endpoint `127.0.0.1:5432`, with database `ai_tutor` and user `tutor_app`.
The password is in the protected file above; do not commit it or put it in command
arguments. The existing workspace `.env` is not copied to the database server.

The Live drawing guide uses the peer-authenticated Unix socket as `orangepi`;
it does not read a password file. Install `requirements-live.txt` into the Live
venv, then apply the additive table migration as `orangepi`:

```sh
psql -X -v ON_ERROR_STOP=1 -h /var/run/postgresql -U tutor_app -d drawing_guide -f deploy/drawing-guide.sql
```

`drawings.lessons` caches canonical object names and validated incremental steps
(spoken instructions and vector additions) as JSONB. `drawings.attempts` stores
anonymous attempt IDs, confirmed step counts, totals, status and timestamps.
The application stores no child names, recordings or conversation transcripts.
It saves the lesson before showing step one and commits progress before displaying
each next step. Shutdown marks unfinished attempts paused; interrupted power can
leave an active attempt, which is also resumable. "Continue drawing a house"
resumes the latest unfinished house attempt on this shared device; "help me draw
a house" starts a fresh attempt with the same saved instructions. Object names are
normalized for case/spacing; Gemini supplies singular English keys across English
and Tamil. There is no fuzzy semantic database matching or per-child identity.

Each step remains visible while the child talks or asks for help. The next image
adds only new outlines and requires a fresh confirmation plus the current step
token. Ordinary silence does not advance it. Drawing allows five minutes of quiet
per step; the existing one-hour overall Live session limit remains. "Stop drawing"
saves and pauses, and "go to sleep" still closes the cloud session. On database
failure the guide reports the problem and does not pretend progress was saved.

The opt-in `deploy/check-drawing-live.py` checks generation, speech, waiting,
completion and cache reuse with synthetic text requests, without opening a mic or
speaker. It requires `--allow-billable-api`, `--model`, and `--env-file`; its real
database writes are rolled back. `TUTOR_TEST_POSTGRES=1` enables the rollback-only
database integration test in `tests/test_drawing_guide.py` on the Pi.

The install checks both connection paths and verifies transactional create,
insert and read operations, then rolls the test table back. It does not install
an automatic backup schedule. Before retaining application data, create and test
a backup/restore policy; configuration backups are not database backups.

References: [Debian installation](https://www.postgresql.org/download/linux/debian/),
[peer authentication](https://www.postgresql.org/docs/17/auth-peer.html),
[connection settings](https://www.postgresql.org/docs/17/runtime-config-connection.html).

New drawing lessons use AI-generated plans for every object. The AI must preview
a candidate, inspect the returned rendered bounds and endpoint gaps, and create
using that preview's token. Up to three previews are allowed; changed plans need
a new token. This feedback checks geometry, not whether an image is recognizable.
There are no object-specific lesson templates. Cached lessons still follow the
specification's reuse rule. Invalidated cache entries have `reusable=false`;
archived attempts retain their original `plan_snapshot` and are not resumed with
a replacement plan.
