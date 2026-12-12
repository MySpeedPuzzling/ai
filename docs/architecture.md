# Architecture

```
          MySpeedPuzzling (PHP, Postgres + pgvector)                        this repository (Python)
 ┌──────────────────────────────────────────────┐                 ┌─────────────────────────────────┐
 │ export endpoints   /internal-api/ai/exports/* │ ── NDJSON ───▶ │ nightly jobs (lily slice / Mac) │
 │                                              │                 │   pull → train / score          │
 │ intake endpoints   /internal-api/ai/results/* │ ◀── batches ── │   → push results                │
 │   → Messenger handlers → own tables          │                 │                                 │
 │                                              │                 │ query encoder (always on, lily) │
 │ pages read their own tables (SQL, pgvector)  │ ── text, 1 s ─▶ │   text → vector                 │
 │   search falls back to name search           │ ◀── vector ──── │                                 │
 └──────────────────────────────────────────────┘                 └─────────────────────────────────┘
```

## Two patterns

**1. Push results (the default).** A job pulls an export, computes, and sends its results through an intake
endpoint. MSP stores them through Messenger handlers in its own tables (taste vectors next to the picture vectors in
pgvector, match scores, swap pairs, notification ranks, triage scores) and reads them like any other data: privacy,
blocklists and canary tests apply in MSP as everywhere. If this repository is down, MSP shows the last results.

**2. A live call (only where unavoidable).** Word search must turn a typed sentence into a vector while the player
waits. MSP calls the query encoder on lily's private Docker network with a ~1 s timeout, caches repeated queries, and falls
back to name search on any error. Nothing else is live for now.

## Exports (MSP → here)

- `GET /internal-api/ai/exports/{name}` streams NDJSON, one record per line, camelCase fields, ids as UUID strings.
- An export is designed in MSP: it carries only what training needs, already filtered by MSP's rules (no e-mails,
  chats, custom field values; private players and hidden or secret puzzles as MSP's rules say). Its fields are
  listed in MSP's `docs/features/internal-api.md`.
- An export is read whole each run. Measured on the dev database (MSP PR #756): `solves` 701k records ≈ 190 MB of
  NDJSON in ~6 s of database reads, `shelf` 117k, `wishes` 11k, `lends` 8k. On the private network that is cheaper
  than incremental sync; gzip or a `since` cursor can come later. Exports take no query parameters (400).
- All or nothing: a failure mid-stream ends with the line `#export-failed` (the client raises `ExportFailed`); a PHP
  fatal error can end the stream without it, so a job also checks its record count against the previous run.
- First exports (P1, MSP PR #756): `solves`, `shelf`, `wishes`, `lends` - fields in MSP's `docs/features/internal-api.md`
  "AI exports". `market` later.

## Snapshots (A5) and data checks (A6)

- `msp-ai snapshot` (nightly on lily, replaces `export-check`) writes every export to
  `<home>/snapshots/<date>/<name>.ndjson.gz` plus `manifest.json` (records, seconds, bytes, sha256, per-field presence
  and null rate, newest timestamps). Models train on a snapshot, never on a live stream.
- All or nothing: written into `<date>.partial/`, renamed only when every export arrived whole and passed the checks.
- Checks against the previous manifest: a count drop over 20 % fails; a field that was in every record and now is not
  fails; `solves` whose newest `solvedAt` is older than 2 days fails; a null rate rising by over 20 points and new
  fields are logged as warnings. Refuses to start with less than 5 GB free.
- Retention: 14 newest + the first of each of the last 12 months. Measured size per snapshot in the journal.
- The data stays on the `msp-ai_artifacts` volume: never in git, never printed (the job logs counts only).

## Results (here → MSP)

- `POST /internal-api/ai/results/{name}` with `{"records": [...]}`, in batches; every record names the model
  version that produced it. MSP replaces a model's previous results only after a run's last batch arrived.

## Network and service-to-service practice (D7, D8)

**Routing - direct on a private network, never through Traefik.** lily's precedent: MSP's web calls its `online-cv`
worker directly (`http://online-cv:8000`). Traefik has one global access log and CrowdSec reads it, so internal
traffic stays out of it.
- MSP → the encoder: direct, ~1 s timeout, cached, fallback to name search.
- Jobs → MSP: direct to MSP's web service. Web runs blue-green (2 replicas), so a call may hit a container that is
  stopping: the client retries transport errors and 5xx, an export is all-or-nothing and restarts, and intake is
  idempotent (run id + batch number; MSP switches to a run's results only after its last batch).
- `maintenance.sh quiesce` pauses this repository's timers like MSP's cron and consumers.

**Isolation.** A dedicated `msp-ai` Docker network with `internal: true` (no internet, no host port); only this
repository's containers and MSP's web containers join it. Not on the `traefik` network, not on MSP's `internal`
bridge (that one routes to the internet). Prometheus reaches the containers over the existing `monitoring` network.
Models and dependencies are baked into the images in CI - nothing is downloaded at runtime. The Mac listens on
nothing and only calls out to `https://myspeedpuzzling.com/internal-api/…`, as the image pipeline does.

**Least privilege.** This repository has its own internal API token, valid only for `/internal-api/ai/*`, kept in
Infisical and rotatable alone; the Mac pipeline keeps its own. (MSP gets per-client tokens with scopes in P1.) Intake
has a maximum batch and request size and validates every record, so a bad model can only write wrong scores.

**Observability without access logs.** Calls on the private network appear in no Traefik log or metric. Instead:
- every job writes one Prometheus result per run (records, seconds, success, model version) through node_exporter's
  textfile collector; alerts when a job has not succeeded for 36 h and when the slice hits its CPU or memory limit;
- the encoder serves `/metrics` (requests, latency, errors); MSP counts its fallbacks to name search;
- MSP logs one line per export call into its own non-Sentry channel (counted in Loki); errors reach Sentry as usual.

**Proxied-looking requests.** Direct calls send `Host: myspeedpuzzling.com` and `X-Forwarded-Proto: https`; MSP's web
already trusts private subnets as proxies (`TRUSTED_PROXIES=PRIVATE_SUBNETS`), so URLs and redirects behave. P2 adds
a check that an export answers 200, not 301 or 400.

## Where it runs

- **lily** (i9-9900K, 16 threads, 130 GB): the `msp-ai` slice - at most 8 threads, a memory cap, low CPU and I/O
  weight (the site always wins), heavy batch outside 00:00-04:00 UTC. Measured 2026-11-10…12-11: the whole server
  averages 16 % CPU, p99 19-27 %, memory peak 41 GB; disk I/O is the tight resource (backups at night).
- **the Mac** (M3 Max, nightly): jobs that need the GPU or big models - the same code, run by launchd.
- Images are built by this repository's CI and pushed to GHCR; lily pulls them through `~/www/lily.srv`.
