# AI review drain build review

Reviewed `feat/ai-review-drain` against `origin/main` at `636a346` for the 2026-12-05 nightly. The review covers build commit `d00773f`, recovery commit `43fdb54`, and the follow-up regression fixes.

## Findings and fixes

- **Interrupted batch close.** The model cache committed before the reviewer closed each finding separately. An interruption could leave a partial batch and change the next request key. The reviewer now closes all decisions and stores their delivery payloads in one transaction per model batch. A fault after the first row rolls back the batch. The next pass recovers the settled result without another model turn.
- **Interrupted model correction.** A billed canonical failure could hide an unfinished correction on the next review pass. The concurrent reviewer looks up the exact correction key and can start a correction that had yet to be reserved. An ended Sol reservation can resume under the existing attempt guard. A guarded takeover preserves the original reservation, and active owners and ambiguous metered reservations retain replay protection.
- **Venue attachment.** Hourly approval and daily delivery can see different seed revisions. The delivery payload records the restaurant or kitchen ID that matched at review time. When the direct match changes, the unlinked annotation retains the reviewed target so the venue-only sweep respects it even after acknowledgment. Career promotion still requires the ordinary evidence checks. A fixture moves a previous-name alias to another restaurant and exercises the venue-only sweep before and after acknowledgment.
- **Failed review cleanup.** On a failure before commit, the pipeline restores the tracked seed and review log from its base while it still owns the crawl branch. The next daily pass can replay the DB payloads. Real temporary Git checkout tests inject a changed seed and a torn audit append, then verify cleanup after either a review timeout or a later build failure. A failed PR keeps the committed crawl and leaves its pending payloads available for replay into a clean checkout.
- **Recheck reconciliation.** An admitted pass reconciles linked rechecks even when there are zero open model items. Supervised runs bound this work by the worker deadline.
- **Candidate routing.** A candidate with a linked extraction follows that extraction's AI decision. If the extraction has only an unrelated review item, the AI reviewer evaluates the candidate on its own retained evidence.

## Reviewed behavior

- **Decisions and throughput.** The drain uses the existing stored-text, verbatim quote, name and date precheck, the entertainment and target gates, and the same `ai-review-2` instruction and response schema. Eight workers by default run model transports. The coordinator owns SQLite writes and permits one in-flight batch per article. Token use is metered without a daily allowance. Provider pauses and per-article replay guards remain in force.
- **Scheduling and ownership.** The existing hourly wrapper gives review first use of its KST window and passes the same absolute cutoff to extraction. The daily Git lock, heavy-crawl lock and `kg-collect` lease exclude competing work. SQLite waits are bounded by the worker deadline. The supervisor reaps provider processes before releasing the lease. Daily model budgets default to 1,800 seconds for backlog review and 480 seconds after collection. Both shell timeouts add a 300-second delivery reserve, since both stages can replay the outbox. A pass skips the second delivery scan when it commits zero new decisions. The hourly `REVIEW_DRAIN` line goes to `data_store/logs/review_drain.log`, and daily retains the `AI_REVIEW` format.
- **Publication and rollback.** Hourly review stores decisions and their delivery payloads in SQLite. Under the daily lock, `_finish_delivery` writes the seed atomically, repairs a torn audit tail and appends missing audit records. Daily apply and the site builders consume the result before staging the crawl PR. Acknowledgment reads the committed seed and audit from `origin/main` and clears matching payloads only after the merge or a committed withdrawal. Rollback and withdrawal records suppress replay. An offline fixture verifies a corroborated career link, its promotion event and the AI review badge in Korean and English output.
- **Site guards.** The daily pipeline still asserts `SHOW_VERDICTS=false`, `SHOW_NEWSLETTER=false` and the absence of `noindex` in `web`. The branch diff contains no extraction rule, held-out set, crawler access, Instagram, proxy, zecbot, site asset or cron changes.

Code rollback uses the existing `KG_AI_REVIEW=0` switch to pause new review calls while daily continues to deliver and acknowledge already-decided work. Once the outbox is empty, reverting the drain requires no schema migration. The previous publisher clears the delivery after local writes, so reverting with pending payloads would lose merge-time replay protection.

## Copied-data run

The review-fix dry run made a fresh SQLite backup and copied the seed and audit into a disposable Git checkout under `/tmp/kg-review-fix.5bszoM`. The original database and raw snapshots were opened read-only. The harness blocked live provider HTTP and CLI calls and supplied deterministic Sol responses. The run used `review-drain --until 15:50 --limit 40 --workers 8 --codex`, followed by the daily delivery entry point.

| Check | Result |
| --- | --- |
| 40-row hourly pass | 2,627 → 2,587 open rows. 35 eligible, six model calls, 26 approvals and 14 rejections, including five deterministic rejects. Five model turns overlapped. |
| File and Git isolation | The copied seed, audit and Git status were byte-identical after hourly review. SQLite held 40 pending deliveries. |
| Daily delivery and merge | `_finish_delivery` wrote 40 distinct audit rows and 26 annotations. The copied site builders rendered all 26 with source links and review badges. Repeated delivery left both files byte-identical. Acknowledgment cleared the 40 payloads once the local `origin/main` represented the simulated merge. |
| Remaining cohort | A second pass closed 2,573 rows in about 15 seconds with mocked responses. Six turns overlapped. The repeated pass reported `stalled` with 14 guarded rows and zero provider dispatches. |
| Full daily delivery | Applied 2,573 payloads in 189 seconds during concurrent test load, including 1,935 approval annotations and 20 promotions. |

## Remaining limitation

Two pre-existing `attempts_exhausted` article guards account for all 14 remaining rows, in groups of six and eight. The drain reports those rows as quarantined and leaves them open under the existing replay policy. The copied run of `--until-empty` reported `stalled` and exited 1. The fixture run measures local processing and delivery only. Live Sol throughput and daily queue clearance remain unverified.

## Verification

- `TZ=UTC python3 -m pytest -q` passed 1,170 tests and 441 subtests with external networking disabled.
- Python compilation, syntax checks for both shell scripts and `git diff --check origin/main` passed. The instruction, prompt version, batch size and deterministic precheck matched `origin/main`.

## Final re-review

- A DeepSeek circuit breaker now leaves Sol available when several concurrent primary batches fail with a fallback-eligible error. Exact-request replay guards and the schema circuit breaker still apply.
- An expired cached result or a reservation conflict leaves the affected finding open while other batches continue. Candidates can use their own retained evidence when a linked extraction review closed without an AI decision.
- A fresh offline copy run closed 40 rows, leaving 2,587. Daily delivery wrote 40 audit entries and rendered 26 approvals. A repeated delivery preserved both tracked files byte-for-byte, and the simulated merge cleared all 40 payloads. A volume pass closed another 2,573 rows and exercised eight concurrent turns. Daily delivery replayed that outbox in 94 seconds. `--until-empty` reported `stalled` with the same 14 guarded rows open.
- The full offline test suite passed 1,173 tests and 441 subtests. The final diff passed `git diff --check origin/main` and both shell syntax checks.
