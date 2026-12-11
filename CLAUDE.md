# CLAUDE.md

MySpeedPuzzling AI: models we train on our own data, nightly scoring jobs, and the live query encoder.
**Public repository** - we build in public. Read `docs/architecture.md` and `docs/decisions.md` before changing
how this repo talks to MySpeedPuzzling (MSP).

## The rules every session keeps

1. **MSP's data reaches us only through its internal API** (`/internal-api/ai/exports/*` to read,
   `/internal-api/ai/results/*` to write). Never a database connection, never SQL against MSP (D2).
2. **MSP never waits on us.** MSP stores our results in its own tables and reads them itself. The only live call
   is the query encoder, and MSP calls it with a ~1 s timeout and a fallback to name search (D4).
3. **Nothing derived from players' data is committed** (D3): no exports, no evaluation sets with real rows, no
   trained weights, no taste vectors. They live under `MSP_AI_HOME` (Mac: `~/.local/share/msp-ai`, lily: a
   private volume). Tests use small synthetic fixtures in `tests/fixtures/`. `test_repository_hygiene.py` guards
   it. Aggregate results (metrics, plots of aggregates) may go into the journal.
4. **Privacy rules stay in MSP.** Exports already leave out what must not leave (e-mails, chats, custom field
   values, private players' data where MSP's rules say so). A job never asks for more; a new export is
   designed in MSP with its canary tests.
5. **lily: at most half the server, always** (D5). Every container of this repo runs in the `msp-ai` systemd slice
   (`CPUQuota=800%` of 16 threads, memory cap, low CPU and I/O weight) defined in `~/www/lily.srv`. Heavy batch
   work stays out of 00:00-04:00 UTC (backups). Never raise a limit without Jan.
6. **A model ships only after it beats a simple baseline offline** on held-out data (popularity, last week's
   value, the current rule). Every job states its baseline and metric in the journal.
7. **A language model never computes facts.** Code computes; a model may only word what code gave it.
8. **Never exposed to the internet** (D7): no router, no published port, no public hostname. On lily only the
   private Docker network shared with MSP's web containers (runtime network `internal: true`); jobs call MSP there,
   MSP calls the encoder there. Models are baked into images - no internet at runtime. The Mac only calls out.

## Secrets
- The internal API token is never printed, echoed, logged, written or put on a command line.
  Mac: Keychain item `msp-internal-api` (Jan pastes it himself). lily: from Infisical (project of this repo) into
  the container environment as `MSP_INTERNAL_API_TOKEN`.
- Production = `https://myspeedpuzzling.com`, sandbox = `https://sandbox.myspeedpuzzling.com`. Never mix hosts and
  tokens: a non-production `MSP_BASE_URL` takes the token from the environment only.

## Commands
- `uv sync` - install (Python 3.12; extras per job: `uv sync --extra train`)
- `uv run pytest` - tests; `uv run ruff check . && uv run ruff format --check .` - lint (CI runs all three)
- `uv run msp-ai check` - settings + whether a token is available (never its value)

## Where things live
| Repo | Holds |
|---|---|
| this one | jobs that train and score, evaluation code, the query encoder service, its image |
| `~/www/speedpuzzling.cz` (MSP) | export + intake endpoints, the tables that store results, every UI, canary tests; the idea tracker `docs/features/insights/ai-opportunities/README.md` |
| `~/www/lily.srv` | the `msp-ai` slice, compose, timers, monitoring, Infisical wiring, deploy |
| `~/www/speedpuzzling-docker` | shared base images (a Python base only once a second app needs it) |

## Documentation
- `docs/journal.md` - dated entries: what ran, what was measured, what was decided. Append, never rewrite.
- `docs/decisions.md` - numbered decisions (D1…), with the reason. A change of a decision is a new entry.
- `docs/roadmap.md` - the preparations and jobs in order, linked to the MSP tracker ids (AI-xx).
- Commit messages and docs in English.
