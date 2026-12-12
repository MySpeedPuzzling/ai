# Roadmap

Ids AI-xx refer to MSP's idea tracker (`docs/features/insights/ai-opportunities/README.md` in the MSP repository;
the big-picture page links from there). P = preparation.

## Preparations
| Id | What | Where | Status |
|---|---|---|---|
| P0 | This repository: client, config, CI, docs | here | done 2026-12-11 |
| P1 | Scoped AI token (+ peer-network check) and the first exports: `solves`, `shelf`, `wishes`, `lends` (`market` later) | MSP | done 2026-12-11 (MSP #756; token + CIDR still to set on lily, P3) |
| P2 | `mspai.slice` (800 % / 24 GB, proven by a 16-thread burn), network `msp-ai` (internal), Infisical project `msp-ai`, scoped token + CIDR | lily.srv | done 2026-12-11 (lily.srv D120, journal) |
| P3 | Image build in CI → GHCR, deploy on lily, nightly `export-check` (07:20 Prague) | here + lily.srv | done 2026-12-11 - first run: all 4 exports, 11 s |
| P4 | ~~Logging what players were shown and picked~~ | - | **declined** 2026-12-11 (Jan): shadow jobs are measured against what players did later (kept, re-solved, wished, lent), no impression log needed. Only the search-query log survives, as B4 |
| P5 | The data gaps (AI-90…95): the invisible ones are B1-B3; the visible ones wait for Jan | MSP | see below |
| P6 | Evaluation sets = phase C | here | planned |
| P7 | Move `tools/puzzle-vision` here = E3 | here + MSP | later |

## Plan (Jan 2026-12-11: data gathering and preparation first, nothing players can see changes)

### A - more data out of MSP (read-only exports, same scoped token)
| Id | What | Feeds | Status |
|---|---|---|---|
| A1 | `market` export: current listings + completed sales/swaps (lends stay in `lends`) | AI-70, AI-72 | **done** 2026-12-12 (MSP #789): 4,070 records |
| A2 | `catalogue` export: pieces, brand, approval, EAN yes/no, tags, artists, difficulty (picture tags not yet) | every model | **done** 2026-12-12 (MSP #789): 49,763 puzzles |
| A3 | `decisions` export: time-verification verdicts, merge + change-request decisions (field names only) | AI-63 | **done** 2026-12-12 (MSP #789): 7,416 change, 1,821 merge, 197 time |
| A4 | `notifications` export: type, recipient, created, read (read follow notifications pruned after 90 days) | AI-62 | **done** 2026-12-12 (MSP #789): 1,777,332, 9.3 s |
| A5 | Nightly snapshots on the artifacts volume (gzip NDJSON + manifest, 14 daily + 12 monthly, never in git) | training on a stable copy | **done** 2026-12-12: 18 s, 39 MB a snapshot |
| A6 | Data checks in every snapshot (count drop, vanished field, stale solves fail; null-rate jumps warn) | catches export bugs | **done** 2026-12-12 |

### B - capture what MSP does not record today (no visible change)
| Id | What | Tracker | Status |
|---|---|---|---|
| B1 | Push opens per notification kind (`sent_push`, export `pushes`) | AI-93 | **done** 2026-12-12 (MSP #792) |
| B2 | Listing date + condition copied onto a sale (the sale's price already is the asking price) | AI-92 | **done** 2026-12-12 (MSP #793) |
| B3 | Stopwatch session ↔ result link (touches the add-result save path: extra browser walk) | AI-91 | planned |
| B4 | Search-query log: text, locale, surface, result count; **no player id**, 90 days | AI-12 | **done** 2026-12-12 (MSP #772, prune 03:29): ~6.4k rows/day, 92 % signed in, 12 % no result |

### C - baselines and evaluation sets (**done** 2026-12-12, `msp-ai baselines`, numbers in the journal)
| Id | What | Bar for | Result in one line |
|---|---|---|---|
| C1 | Taste time split: 60 days held out after the cutoff, 3,255 players | taste models | popularity (last 30 days) recall@20 0.072, hit@20 0.36; random 0.001 |
| C2 | Two-way swap census | AI-70 | 10,420 pairs among 330 players on shelves; 14 on swap listings |
| C3 | Notification read rates | AI-62 | "read" is not "opened": follow notifications read after a median 12 days, heavy recipients read more - needs B1 |
| C4 | Moderation rule vs final decisions | AI-63 | 98 % approved, decided in a median 5 hours; the simple rule = the majority (98.9 %) - little for triage to win |

### D - shadow jobs (computed, measured, shown nowhere)
D1 taste v0 (**done** 2026-12-12: ALS + recent popularity, recall@20 0.100 vs 0.071, nightly 07:40, picks on the volume only) · D2 two-way swap matches · D3 notification-open model · D4 moderation triage ·
D5 taste v1 with picture vectors · D6 catalogue-autopilot candidates as a report (no proposals filed).

### E - groundwork for the heavier features
E1 a quantisation of the query encoder that keeps quality (benchmark only) · E2 multilingual caption vectors on the
Mac, stored, unused · E3 move `tools/puzzle-vision` here · E4 checks PAT for `await_deploy` (Jan).

### Waits for Jan (players would see it)
AI-90 "open to swaps" switch · AI-94 "didn't enjoy it" · AI-95 enjoyment ★ on the add form · the privacy-policy line ·
any surface showing a shadow result.

Order: A1-A6 + B1-B2 + B4 → C1-C4 → D1-D4 → E1-E2 → D5-D6, E3.

## First jobs (shadow first: computed and measured, shown nowhere)
| Job | Baseline | Tracker |
|---|---|---|
| Taste model v0 (implicit feedback on shelf, wishes, re-solves, lends) | popularity | AI-40 |
| Two-way swap matches | - (counts and opt-in coverage) | AI-70 |
| Notification-open model | send everything | AI-62 |
| Change-request triage, shadow mode | queue order today | AI-63 |
| Caption text vectors (multilingual) + query encoder service | name search | AI-12, AI-I3 |

## Not yet (too few labels - collect first)
Time-verification model (197 decisions), merge ranker (72 rejections), price model (1,366 sales), online
completeness (few reviewed photos).
