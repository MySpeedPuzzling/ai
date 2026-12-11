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
- An export is read whole each run (at our size - ~630k solves ≈ 50 MB - that is cheaper than incremental sync).
  An optional `since` parameter can come later.
- Planned first exports: `solves`, `shelf`, `wishes`, `lends`, `market` (roadmap P1).

## Results (here → MSP)

- `POST /internal-api/ai/results/{name}` with `{"records": [...]}`, in batches; every record names the model
  version that produced it. MSP replaces a model's previous results only after a run's last batch arrived.

## Network (D7)

- Nothing listens on a public interface: no Traefik router, no published port, no hostname.
- On lily, this repository's containers and MSP's `web` containers share one private Docker network; the runtime
  network is `internal: true` (no internet). Jobs reach the internal API on the web containers directly (base URL
  set by lily.srv, e.g. `http://web`), MSP reaches the encoder as `http://msp-ai-encoder:8000`.
- Models and dependencies come with the image (built in CI), so nothing is downloaded at runtime.
- The Mac only makes outbound HTTPS calls to `https://myspeedpuzzling.com/internal-api/…`, as the image pipeline does.
- The token is required on the internal network too.
- **Calls on the private network skip Traefik**: they appear in no access log or Traefik metric, and CrowdSec and the
  bot-blocker never see them (a nightly export cannot be rate-limited as a bot). MSP itself still sees them (Sentry
  for errors, Tempo when sampled, its app logs). For visibility each job logs one line per run (export, records,
  seconds, result) and MSP logs one line per export call into its own non-Sentry channel.
- A direct call must look like a proxied one: `Host: myspeedpuzzling.com`, and MSP must trust the private network as
  a proxy for `X-Forwarded-Proto: https` - otherwise trusted hosts / the HTTPS redirect answer 400 or 301 (check in P2).

## Where it runs

- **lily** (i9-9900K, 16 threads, 130 GB): the `msp-ai` slice - at most 8 threads, a memory cap, low CPU and I/O
  weight (the site always wins), heavy batch outside 00:00-04:00 UTC. Measured 2026-11-10…12-11: the whole server
  averages 16 % CPU, p99 19-27 %, memory peak 41 GB; disk I/O is the tight resource (backups at night).
- **the Mac** (M3 Max, nightly): jobs that need the GPU or big models - the same code, run by launchd.
- Images are built by this repository's CI and pushed to GHCR; lily pulls them through `~/www/lily.srv`.
