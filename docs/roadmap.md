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
| P4 | Logging in MSP of what players were shown and picked (Picker, look-alikes, Home), search queries and clicks | MSP | proposed |
| P5 | The data gaps: open to swaps, stopwatch ↔ result, listing date on sales, push opens, "didn't enjoy it", enjoyment ★ (AI-90…95) | MSP | proposed |
| P6 | Evaluation sets: held-out "kept / re-solved" for taste, judged queries for search | here (code) + private storage (data) | proposed |
| P7 | Move `tools/puzzle-vision` here | here + MSP | later |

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
