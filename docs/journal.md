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

## 2026-12-11 - live on lily (P2 + P3)

- **Slice** `mspai.slice`: `CPUQuota=800%`, `MemoryMax=24G`, `CPUWeight=20`. A 16-thread burn inside it measured exactly
  800 % (178 throttled periods in 10 s). The deploy refuses to run if the slice is not loaded with its quota.
- **Network** `msp-ai`: `internal: true`, 10.200.120.0/24, members: the jobs and MSP's web (alias `msp-web`).
- **Token**: minted on the box, never printed; MSP accepts it only for `/internal-api/ai/*` and only from the subnet.
  Rehearsed on the sandbox first: no token 401, token 200, token on another endpoint 401, token through Traefik from
  the internet 401 ("not accepted from this address"), no internet from the network.
- **First production run of `export-check`** (no records kept, counts only):

  | Export | Records | Seconds |
  |---|---|---|
  | solves | 704,270 | 8.9 |
  | shelf | 118,089 | 1.1 |
  | wishes | 10,970 | 0.1 |
  | lends | 7,874 | 0.1 |

  11 s in all, including the container start. Nightly at 07:20 Prague through `lily-cron-run` (metric + alert on failure).
- Lessons: the deploy executor is sandboxed (`ProtectSystem=full`) - host files such as the slice go through the
  reconciler's class-C rows; `docker compose run` without `</dev/null` swallows the rest of a script fed on stdin.

## 2026-12-12 - plan A-E, snapshots live

- Jan: data gathering and preparation first, nothing players see changes. P4 (log of what players were shown and
  picked) declined; the search-query log kept because it is nearly free (D10, measured: under 8k rows a day).
- `snapshot` replaces `export-check` on lily (07:20 Prague). First production run, by hand:

  | Export | Records | gzip MB | Seconds |
  |---|---|---|---|
  | solves | 704,595 | 37.2 | 15.8 |
  | shelf | 118,322 | 3.1 | 1.4 |
  | wishes | 10,977 | 0.3 | 0.2 |
  | lends | 7,876 | 0.4 | 0.2 |

  18.6 s with the container start, 39 MB on the volume; 26 kept snapshots ≈ 1 GB. (The run happened at 03:27
  Prague, inside the backup window - 18 s of light reads; the cron itself stays at 07:20.)
- In progress in MSP: the search-query log (B4) and the exports `market`, `catalogue`, `decisions`, `notifications`
  (A1-A4); `EXPORTS` here grows when they are live.

## 2026-12-12 - five more exports, search log live

- MSP #772 (search-query log) and #789 (`market`, `catalogue`, `decisions`, `notifications`) merged and deployed.
- First pull of the new exports on production (counts only):

  | Export | Records | Seconds | Notes |
  |---|---|---|---|
  | searches | 1,381 | 0.0 | first 5.2 h: site 1,271, puzzle 110; ~6.4k/day; 92 % signed in; 12 % found nothing |
  | market | 4,070 | 0.1 | 2,358 sales, 1,712 current listings (a sold listing is deleted - no listing history) |
  | catalogue | 49,763 | 0.7 | |
  | decisions | 9,434 | 0.2 | 7,416 change requests, 1,821 merges, 197 time verifications |
  | notifications | 1,777,332 | 9.3 | 1,752,004 are "a followed puzzler added a time" |

- `snapshot` now pulls all nine exports.

## 2026-12-12 - baselines (phase C)

`msp-ai baselines` on the snapshot of 2026-12-12: 14 s, 33 MB of memory. Aggregates only; the report stays on the volume.

- **C1 taste** (cutoff 2026-10-13, 60 days held out; 3,255 players who knew ≥ 3 puzzles and touched a new one;
  60,594 test pairs; median 55 known, 8 new):

  | Baseline | hit@20 | recall@20 | nDCG@20 |
  |---|---|---|---|
  | popularity, all time | 0.349 | 0.067 | 0.055 |
  | popularity, last 30 days | 0.360 | 0.072 | 0.060 |
  | random | 0.008 | 0.001 | 0.001 |

  The bar for taste v0: beat recall@20 0.072 on this split.
- **C2 swaps**: 2,596 players own something, only 464 keep a wishlist. 10,420 two-way pairs among 330 players on
  shelves; 82 players offer swaps on the marketplace and only 14 pairs work there. The matchmaker's real limit is
  willingness (AI-90) and wishlists, not matching.
- **C3 notifications** (window 2026-09-13…12-05, 1.02 M sent, 68 % read): "a followed puzzler added a time" is 98 % of
  them, read after a median **294 hours** - read in bulk, not opened. Players with 1,000+ notifications read 83 %, those
  with under 100 read 40 %. Direct ones (lent to you, change approved) are read 90-99 % within hours. A notification
  model needs real opens (B1) before it can learn anything; "read" alone would teach it "heavy users mark all read".
- **C4 moderation**: change requests 7,267 approved, 108 rejected, 47 outdated, median 0.2 days to decide; internal API
  ones are always approved; piece counts are the least approved field (82 %). The rule (majority per source + fields)
  scores 98.85 % = the majority baseline, catching 2 of 17 rejections in the test months. Merges: 1,746 approved, 72
  rejected, median 2.6 days. Time verification: 197 decisions, median 60 days from detection.
  **Conclusion: AI-63 triage has little to win** - moderators already decide fast and nearly always approve; better
  spent on catching the few bad piece counts. Proposed: deprioritise D4.

## 2026-12-12 - taste v0 in shadow, push opens, sale facts

- **Taste v0** (`msp-ai taste`, nightly 07:40 after `baselines` 07:35): on the C1 split
  popularity (30 days) recall@20 0.071 · ALS 0.076 · item-kNN cosine 0.067 · BM25 0.040 ·
  **ALS + recent popularity 0.100** (hit@20 0.446 vs 0.358, ×1.40). The ALS settings and the blend weight were picked
  on this same split (a small grid: factors 32-128, alpha 5-40, weight 0.3-1.0) - optimistic by construction; the next
  snapshot's fresh 60 days are the real test. Shadow picks: top 50 for 7,095 players, 2.4 MB, on the volume only.
  Image needed `libgomp1` for `implicit`.
- MSP #792 (push opens: `sent_push`, export `pushes`) and #793 (a sale keeps the listing's date and condition) live;
  `snapshot` now pulls ten exports. Reports and shadow outputs follow the snapshot retention.
- Prediction model v9: what this repository can add is in MSP `docs/features/insights/ai-opportunities/07-prediction-v9.md`
  (O1 `predictions` export + residual lab first).

## 2026-12-12 - residual lab (can a small model beat v8?)

`msp-ai residual-lab`: LightGBM (Huber) on the residuals of the current model's stored predictions (MSP export
`predictions`, #800: 3.66 M rows read, 481,323 solo times kept), 25 as-of features, fitted before 2026-09-01, measured on
90,187 later times. v8 0.0831 → 0.0816 overall; **first tries 0.0876 → 0.0881 (no gain)**; **repeats 0.0776 → 0.0737
(−5 %)**. Top features: v8's window bucket, brand, prior, predicted time, difficulty, player volume, earlier attempts
and days since the last one. Reading: first tries are at the limit of stored information (only new information can
help: picture ambiguity, personalised picture vector, stopwatch data); repeats have terms left for v9. 109 s, 34 MB,
in `mspai.slice`. Also measured: projecting a player's own improvement trend does not help the next solve.

## 2026-12-12 - first tries measured hard

Walk-forward residual lab (cuts 09-01 / 10-01 / 11-01): repeats −5.0 / −5.4 / −6.1 %, first tries +0.2 / +0.2 / +0.3 %.
Trained on the last 150 days only, first tries −0.8 / −1.0 % (the error pattern drifts → recency weighting). Adding the
as-of residuals of earlier solvers, low-rank "players like you" residual factors, or 49 piece-level picture measures
(piece_scale / traits / segmentation / crop_trust, extracted puzzle-level to a scratch file on lily, no player data):
no stable gain. Picture-only difficulty: estimate 1.3.0 (out of fold) MAE 0.0830 / 0.0715 (≥ 5 / ≥ 15 solves,
Spearman 0.79 / 0.81); a GBM adding brand, size, factors and the 49 measures 0.0834 / 0.0731. Conclusion: v8 + the
estimate use our data nearly to its limit for first tries; realistic v9 = repeats −5-6 %, first tries ~−1 %.
Details: MSP docs/features/insights/ai-opportunities/09-out-of-the-box.md §4c.

## 2026-12-12 - v9 started, scoreboard live

- Jan: "go and deliver it fully" + "start measuring v7 vs v8 vs v9". Explicit repeat terms prototyped first (Huber
  ridge on the residual lab data): repeats −2.4 / −2.3 / −2.6 % (cuts 09/10/11), first tries −0.2 %: v9 = v8 + a
  repeat correction, built in MSP as candidate version 9 (side by side, not shown) - PR in progress.
- `msp-ai scoreboard` (nightly 07:50, 71 s): first run - paired candidate v7 vs v8 on the same repeats: 7 d −13.1 %
  (1,644), 30 d −11.6 % (8,541), 90 d −12.5 % (27,784). Pairs/teams 90 d: group v2 MAE 0.151 vs v1 0.166, windows
  50.3 / 80.3 %. Live v8 rows so far: 75 (flipped today).
