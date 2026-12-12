# Decisions

## D1 - A separate public repository, in Python (2026-12-11)
Training and scoring live here, not in the MSP repository. MSP's toolchain, CI and rules are built for PHP and
Symfony; this work needs Python (implicit, LightGBM, OR-Tools, ONNX), its own image and its own deploy into lily's
capped slice. Own CLAUDE.md, journal and Infisical project. Public like every MySpeedPuzzling repository.

## D2 - MSP data only through the internal API (2026-12-11)
Reads through export endpoints, writes through intake endpoints. No database credentials here. Privacy rules stay in
PHP, covered by MSP's tests and canaries, and the contract is explicit and versioned. Considered: a read-only
database role on views (cheaper to start, but it puts MSP's privacy rules and database access into a second
codebase) and a nightly training copy of the database (6-12 GB, one more Postgres to run; not worth it at a 9.5 GB
database). The role on views stays the fallback if an export ever gets too heavy.

## D3 - Nothing derived from players' data in git (2026-12-11)
No exports, evaluation sets with real rows, trained weights or vectors - they are personal data. They live under
`MSP_AI_HOME` on private storage. Guarded by `.gitignore` and `tests/test_repository_hygiene.py`.

## D4 - Push results; MSP never blocks on this repository (2026-12-11)
Batch results are pushed into MSP's own tables and read there. The only live call is the query encoder, with a
~1 s timeout and a fallback to name search, so a broken or retrained model never takes a page down.

## D5 - At most half of lily, the site always wins (2026-12-11)
Everything of this repository on lily runs in the `msp-ai` systemd slice: `CPUQuota=800%` (8 of 16 threads), a
memory cap (~24 GB), low CPU and I/O weight, heavy batch outside 00:00-04:00 UTC. Prometheus, 30 days to
2026-12-11: the server averages 16 % CPU (p99 19 %, 5-min), was over 50 % for 4 minutes in 30 days (maintenance
days), memory peak 41 GB of 130 GB; disk I/O peaks at 97 % in bursts around the backups.

## D6 - A model ships only after beating a baseline offline (2026-12-11)
Every job names its baseline (popularity, the current rule, last value) and metric, and is measured on held-out
data before MSP shows anything from it. Small classical models on our own labels; no training or fine-tuning of
big models unless a test set shows a gap only that closes.

## D7 - Never exposed to the internet; internal network only (2026-12-11)
Nothing of this repository is reachable from outside: no Traefik router, no published port, no public hostname.
- **On lily** every container sits only on a private Docker network shared with MSP's `web` containers
  (`internal: true` for the runtime network). Jobs call MSP's internal API there, directly on the web containers,
  not through the public URL; MSP calls the query encoder there. Nothing else can reach either.
- **No internet at runtime.** Models and dependencies are baked into the image at build time (CI), so a running
  container needs no outbound access either.
- **The Mac** (GPU jobs, like the image pipeline today) listens on nothing; it only makes outbound HTTPS calls to
  MSP's internal API with the token. A job that must not leave lily's private network runs on lily.
- The intake endpoints still require the token on the internal network too: the network is one guard, the token
  the second.

## D8 - Service-to-service practice on lily (2026-12-11, proposed)
Direct calls on a dedicated `internal: true` network (not an internal Traefik entrypoint: its one access log feeds
CrowdSec), retries + all-or-nothing exports + idempotent intake for blue-green deploys, a token of its own scoped to
`/internal-api/ai/*`, per-run Prometheus results through the textfile collector plus alerts, proxied-looking headers.
Details in `architecture.md` "Network and service-to-service practice".

## D9 - What training sees (Jan, 2026-12-11)
- **Private players are included** in training. Whatever a model computes for them is shown back only under MSP's
  private-profile rules.
- **Blocklists are not applied in exports** (an export has no viewer); MSP filters blocked players wherever a result
  names another player (swap matches, "players like you").
- **Unapproved puzzles are included** - real puzzles people own and solve, only not yet reviewed.
- Before any feature shows model results to players, the privacy policy mentions that activity data is used for
  recommendations.

## D10 - Search-query log, no impression log (Jan, 2026-12-11)
- **No log of what players were shown and picked.** Shadow jobs are measured offline against what players did
  afterwards (kept, re-solved, wished, lent); impression logging would cost more than it teaches at our size.
- **Search queries are logged in MSP** because it is nearly free: measured 2026-12-11 (one full day of the access
  log) 6,185 site-search requests with a query, 1,538 puzzle-search updates, 134 "load more" - under 8k rows a day,
  one insert every ~10 s, a few tens of MB over 90 days. A row keeps the text, locale, surface and result count, never
  a player id, session or IP; pruned after 90 days. Exported to this repository like the other exports.
