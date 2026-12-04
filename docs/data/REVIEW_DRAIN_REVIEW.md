# AI review drain build review

Reviewed `feat/ai-review-drain` against `origin/main` at `636a346` for the 2026-12-05 nightly. The review covers build commit `d00773f` and the fixes in this commit.

## Findings and fixes

- **Interrupted batch close.** The model cache committed before the reviewer closed each finding separately. An interruption could leave a partial batch and change the next request key. The reviewer now closes all decisions and stores their delivery payloads in one transaction per model batch. A fault after the first row rolls back the batch. The next pass recovers the settled result without another model turn.
- **Interrupted model correction.** A billed canonical failure could hide an unfinished correction on the next review pass. The concurrent reviewer now looks up the exact correction key and applies the existing reservation rules. A correction from an ended Sol run can resume. An active owner or an ambiguous metered reservation keeps its replay protection.
- **Venue attachment.** Hourly approval and daily delivery can see different seed revisions. The delivery payload records the restaurant or kitchen ID that matched at review time. When the direct match changes, the quote starts unlinked and the ordinary evidence checks still govern any career promotion. A fixture moves a previous-name alias to another restaurant and verifies that the quote stays off that restaurant's page data.
- **Failed review cleanup.** If a review stage fails before commit, the pipeline restores the tracked seed and review log from its base while it still owns the crawl branch. The next daily pass can replay the DB payloads. A real temporary Git checkout test injects a changed seed and a torn audit append, then verifies cleanup before any commit or PR. A failed PR keeps the committed crawl and leaves its pending payloads available for replay into a clean checkout.
- **Recheck reconciliation.** An admitted pass reconciles linked rechecks even when there are zero open model items. Supervised runs bound this work by the worker deadline.

## Reviewed behavior

- **Decisions and throughput.** The drain uses the existing stored-text, verbatim quote, name and date precheck, the entertainment and target gates, and the same `ai-review-2` instruction and response schema. Eight workers by default run model transports. The coordinator owns SQLite writes and permits one in-flight batch per article. Token use is metered without a daily allowance. Provider pauses and per-article replay guards remain in force.
- **Scheduling and ownership.** The existing hourly wrapper gives review first use of its KST window and passes the same absolute cutoff to extraction. The daily Git lock, heavy-crawl lock and `kg-collect` lease exclude competing work. SQLite waits are bounded by the worker deadline. The supervisor reaps provider processes before releasing the lease. Daily backlog review defaults to a 1,800-second model budget and a 2,100-second shell timeout. The post-collection pass defaults to 480 and 600 seconds, respectively. The hourly `REVIEW_DRAIN` line goes to `data_store/logs/review_drain.log`, and daily retains the `AI_REVIEW` format.
- **Publication and rollback.** Hourly review stores decisions and their delivery payloads in SQLite. Under the daily lock, `_finish_delivery` writes the seed atomically, repairs a torn audit tail and appends missing audit records. Daily apply and the site builders consume the result before staging the crawl PR. Acknowledgment reads the committed seed and audit from `origin/main` and clears matching payloads only after the merge or a committed withdrawal. Rollback and withdrawal records suppress replay. An offline fixture verifies a corroborated career link, its promotion event and the AI review badge in Korean and English output.
- **Site guards.** The daily pipeline still asserts `SHOW_VERDICTS=false`, `SHOW_NEWSLETTER=false` and the absence of `noindex` in `web`. The branch diff contains no extraction rule, held-out set, crawler access, Instagram, proxy, zecbot, site asset or cron changes.

Code rollback uses the existing `KG_AI_REVIEW=0` switch to pause new review calls while daily continues to deliver and acknowledge already-decided work. Once the outbox is empty, reverting the drain requires no schema migration. The previous publisher clears the delivery after local writes, so reverting with pending payloads would lose merge-time replay protection.

## Copied-data run

The dry run made a fresh SQLite backup and copied the seed and audit into a disposable Git checkout under `/tmp/kg-review-build-review.Hl6JTX`. The original database and raw snapshots were opened read-only. The harness blocked live provider HTTP and CLI calls and supplied deterministic Sol responses. The run used `review-drain --until 15:50 --limit 40 --workers 8 --codex`, followed by the daily delivery entry point.

| Check | Result |
| --- | --- |
| 40-row hourly pass | 2,627 → 2,587 open rows. 35 eligible, six model calls, 26 approvals and 14 rejections, including five deterministic rejects. Three model turns overlapped. |
| File and Git isolation | The copied seed, audit and Git status were byte-identical after hourly review. SQLite held 40 pending deliveries. |
| Daily delivery and merge | `_finish_delivery` wrote 40 distinct audit rows and 26 annotations. The copied site builders rendered all 26 with source links and review badges. Repeated delivery left both files byte-identical. Acknowledgment cleared the 40 payloads once the local `origin/main` represented the simulated merge. |
| Remaining cohort | A second pass closed 2,573 rows in about 15 seconds with mocked responses. Seven turns overlapped. The repeated pass reported `stalled` with 14 guarded rows and no provider dispatch. |
| Full daily delivery | Applied 2,573 payloads in about 68 seconds, including 1,935 approval annotations and 20 promotions. |

## Remaining limitation

Two pre-existing `attempts_exhausted` article guards account for all 14 remaining rows, in groups of six and eight. The drain reports those rows as quarantined and leaves them open under the existing replay policy. The copied run of `--until-empty` reported `stalled` and exited 1. The fixture run measures local processing and delivery only. Live Sol throughput and daily queue clearance remain unverified.

## Verification

- `TZ=UTC python3 -m pytest -q tests` passed 1,166 tests and 441 subtests with external networking disabled.
- Python compilation, syntax checks for both shell scripts and `git diff --check origin/main` passed. The instruction, prompt version, batch size and deterministic precheck matched `origin/main`.
