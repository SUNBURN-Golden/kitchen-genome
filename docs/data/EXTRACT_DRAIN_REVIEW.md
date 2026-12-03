# Extraction drain review

Reviewed `feat/collect-extract-drain` against `origin/main` at `5a4a0b1` for the 2026-12-03 nightly. The review covers the original build (`5925f31`) and the cutoff and reporting fixes in this commit.

## Findings and resolutions

- **Cutoff and overlap.** A copied-DB run of the original build completed at 04:03 KST with a 03:50 cutoff because the wall clock advanced faster than the monotonic clock. The supervisor now enforces both elapsed time and the KST cutoff. A backward clock adjustment cannot extend the slot. An external stop sends TERM and gives the worker up to two seconds before forced teardown. The worker and provider descendants are reaped under the existing `kg_daily.lock` and `heavy_crawl.lock` flocks. The CLI admits runs only in the three KST gaps and acquires both locks before any writable DB connection. It also takes the existing `kg-collect` SQLite lease. The lease covers the remaining slot with a short cleanup allowance. Regression tests exercise a civil-clock jump during a running stage, a separate-session provider, supervisor death, and each of the three locks.
- **Queue and contention.** Drain and daily use the same `stage_extract` and priority query, with the same score default and timestamp order. The drain uses `KG_HEAVY_BUSY_MS` for SQLite, bounded by the applicable phase. Deterministic evidence commits before model transport. A busy error yields to the next drain after rolling back the unfinished write. The concurrent-writer test proves that another writer can commit during transport and that contention during settlement preserves protections for unreplayable requests (#152 and #161). The next run leaves the protected request pending without dispatching it again.
- **Pre-skip and discovery.** The gate applies to first-pass prose with no prior extraction or coverage, no context or official/booking ownership, and no cue or gazetteer alias. It retains parenthetical glosses, long documents, titles with names, rule triggers and multilingual career cues. Its alias probe uses the same Unicode normalization and a superset of the spacing and punctuation allowed by the sentence matcher. The entertainment decision precedes the new check, so fixtures and mixed feeds retain their existing behavior. A fast miss records the current extractor version, the usual prefilter-miss coverage and, when enabled, the web funnel count. A forced marker failure rolls the coverage back with it. The pre-skip fired in the mocked no-signal cases. It fired zero times in the production-copy slices below.
- **False links and downstream work.** The drain runs the existing gaps, apply, and quality stages. It omits evaluate because host scoring reads robots.txt and updates the discovery registry. The normal daily cycle continues to score those hosts. Source and publication eligibility still use the existing source guards, publisher and snapshot checks, identity resolution and evidence requirements. Unknown host tier defaults to `press` for source-attributed claims. A single affiliation statement can enter move review. AI web findings stay pending, and the lineage adapter applies its existing span, identity and evidence checks. Tests demonstrate candidate promotion from qualified evidence, a mapped lineage link, and a closure written as a `source_claim`.
- **Idempotency and counters.** Extraction IDs and evidence links are deduplicated. Retrying resumes with the unmarked fetches, and downstream stages can finish after an interrupted extraction. Twin-DB tests compare extraction, snapshot and target rows against a direct daily-stage invocation. The review fixed an undercount when deterministic rows committed while the AI gate deferred the fetch. Those rows now contribute to `new_extractions` and `labels`, while `docs` counts completed visits. The web adapter retains its daily `ai_docs` funnel and the report separately includes committed lineage coverage and assertions. Interrupted-run progress is best effort and identified by `counts_complete=false`. The backlog is recalculated from SQLite when the reporting window and DB permit it.
- **Rollback.** Remove the drain cron entry if installed, then revert the drain commits or the squash merge. The branch adds no migration. A code revert leaves already committed evidence, review items, and extraction markers in place. Any evidence or publication correction should use the existing provenance and rollback procedures. Drain run records have their own daemon name and any orphaned lease expires within the scheduling buffer.
- **Site and output guards.** The drain only processes stored content. The web client fails closed if a handler tries to fetch. Gaps can prepare SQLite publication review entries for normal downstream consumption. The branch leaves the seed, built site, deployment, Instagram, proxy and zecbot paths untouched. The verdicts and newsletter flags remain false and the site passes the `noindex` check. JSON and the one-line log expose IDs, timestamps, labels, counts and allowlisted reason codes. Worker output is suppressed so provider diagnostics and credentials stay out of the log.

The follow-up review preserves elapsed time consumed by a forward clock correction even if the clock moves back. An exit first observed at the cutoff is reported as interrupted. SQLite cleanup observes the remaining reporting window. The final message carries the checkpoint counters and initial backlog with the run result, so dropped progress messages cannot leave a successful report with stale counts. The fast gate checks NFC-normalized names in titles and bodies. Empty normalized aliases cannot turn the alias probe into a match for every document.

The final review found that the worker could release the SQLite lease before reaping a provider subprocess. A direct `kg_collect cycle` relies on that lease for exclusion. The drain now reaps providers before releasing it. A regression test checks that the lease remains active during teardown and expires after the provider exits.

## Copied-database runs

The live DB was opened read-only to make a SQLite backup under `/tmp/kg-drain-smoke`. The final 30-visit check used a separate copy of that backup after the initial passes. The check disabled model construction, network connections and raw-store writes. It used temporary locks and logs. Production scores, version markers and raw references were preserved.

| Run | Result | Pending text-bearing fetches |
| --- | --- | ---: |
| Ordered prefix, `--limit 412` | 412 completed, including 5 first-pass docs. Added 1,736 extractions and completed all four stages. | 10,753 → 10,748 |
| Interrupted by an external timeout | 129 fetches gained a durable marker, including 16 first-pass docs. The run closed at extract and the lease expired. | 10,748 → 10,732 |
| Short deadline | 41 completed, including 21 first-pass docs. Extract yielded and all downstream stages finished. | 10,732 → 10,711 |
| Reviewed cutoff code, `--limit 30` | 30 completed, including 16 first-pass docs and 14 version reruns. Added 167 extractions in 28 seconds, with zero model calls and all four stages done. | 10,711 → 10,695 |
| Follow-up review, `--limit 30` | 30 completed on a fresh copy of the previously warmed snapshot. Added 167 extractions, with zero model calls and all four stages done. | 10,711 → 10,695 |
| Final review, 30-visit limit | 30 completed on a new `/tmp` copy of the warmed snapshot in 27 seconds. Added 167 extractions, with zero model calls and all four stages done. | 10,711 → 10,695 |

The final JSON and `EXTRACT_DRAIN` log agreed on all shared counts. The original priority queue put many older-version reruns before the first unextracted fetch. The production backlog trend with AI enabled will determine whether the schedule catches up with heavy-crawler intake.

## Scheduling

The exact line for the existing KST crontab is also in the build PR body.

```cron
5 3-6,8-10,14-21 * * * /workspace/kitchen-genome/scripts/extract_drain.sh >> /workspace/kitchen-genome/data_store/logs/extract_drain.cron.log 2>&1 # kg-extract-drain
```

The wrapper defaults to the same AI setting as daily collection and uses each hour's `:50` cutoff. The 15 slots allow up to 11 hours 15 minutes per day, subject to lock skips. There is no daily document, call or spend cap. Each slot uses the existing deadline-based model dispatch gates. No crontab was edited.

## Verification

- `TZ=UTC python3 -m pytest -q` passed 1,107 tests and 441 subtests after the follow-up fixes. All six daily signal cases also passed in a separate pytest process that inherited a blocked and ignored SIGINT.
- The final review passed 1,108 tests and 441 subtests, including the provider teardown and daily signal checks.
- The signal fixture now explicitly resets and unblocks the tested signal before executing the pipeline. It still checks exit 129, 130 or 143, collect-stage cause, log agreement, restoration of the original branch and tracked file, preservation of the untracked file and absence of a push or PR.
- The drain deadline regression advances the test clock after provider launch and after TERM. It checks the forced stop, descendant reaping, stage recovery and lease expiration without a fixed elapsed-time assertion that depends on host scheduling.
- `git diff --check origin/main`, `bash -n scripts/extract_drain.sh` and Python compilation of the changed modules passed.
