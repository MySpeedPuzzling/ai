# Journal

## 2026-12-11 - repository created

- Created from the AI-opportunities research of the same day (59 ideas, tracker in the MSP repository).
- Decisions D1-D6: separate public Python repository, internal API only, nothing derived from players' data in git,
  push results, at most half of lily, baseline before shipping.
- lily measured over 30 days (Prometheus, 2026-11-10…12-11): CPU median 16 %, p95 18 %, p99 19 % (5-min);
  1-min p99 27 %, 4 minutes over 50 % (16 and 25 Nov, maintenance days); memory 29 GB typical, 41 GB peak of 130 GB;
  disk busy p95 18 %, bursts to 97 % around the night backups. Conclusion: a 50 % CPU slice is safe; give it low
  I/O weight and keep heavy batch outside 00:00-04:00 UTC.
- Earlier measurements on lily (8 threads, SigLIP 2 so400m text tower): 0.20-0.24 s per query at full precision,
  ~10 queries/s with 4 workers; int8 too lossy (0.90 cosine). Details in the MSP repository,
  `docs/features/insights/ai-opportunities/04-servers-and-benchmarks.md`.
- Skeleton: API client (NDJSON exports, batched results, retries, token per request), settings, `msp-ai check`,
  tests including the repository-hygiene guard, CI (ruff + pytest).
