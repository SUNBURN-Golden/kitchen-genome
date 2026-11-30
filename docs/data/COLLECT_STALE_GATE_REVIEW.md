# Final review of the collect AI stale gate

Reviewed `fix/collect-ai-stale-gate` against `origin/main` at `4aea949` for the 2026-11-30 nightly. The live service database was opened read-only. All model calls in the replay used fixtures.

## Incident verification

| Night (KST) | Web extraction | Lineage extraction |
| --- | --- | --- |
| Nov 28, `run_9f07523dae54` | `465/0/4/4/0`. Four stale lookups and zero new web request rows. | 54 settled Sol requests linked to 27 distinct career assertions. |
| Nov 29, `run_7aec64a81bf9` | `406/0/1/1/0`. One stale lookup and zero new web request rows. | Five actual Sol requests returned `rate_limited` and latched `identical_failures:rate_limited`. Their recorded units were zero. |

The daily summary's `ai_docs` tuple describes the web extractor. Before #152, an old unknown reservation could pause a web task and use its only available Sol slot without dispatching. The live DB has 18 zero-unit Sol web timeouts and 25 Sol lineage timeouts from two abandoned collect owners. It also has one ambiguous web timeout each for DeepSeek and Qwen. The guard logged the stale failure signature without the exact request key, so the historical head request can only be inferred. The [design and incident notes](COLLECT_STALE_GATE_DESIGN.md) record the log locations and matched request keys.

## Findings and resolutions

- **Correctness.** `kg_collect cycle` already acquires the `kg-collect` lock and abandons orphaned collect runs before handlers execute. The startup regression checks lock contention, a resumed Sol owner, and a Grok owner on fresh start. The shared client already provides ended-run replay from #152. The branch makes an unreplayable lookup local to one document in both extractors. Ambiguous DeepSeek and Qwen reservations stay protected. Definite unbilled rejections retain the existing cross-run retry rule. Real balance, schema, and identical-failure stops remain observable alongside `ai_skipped_unknown_attempt`.
- **Sol slot accounting.** The earlier build predicted the provider before calling the client. A protected primary reservation could send a web request to Sol after that prediction and bypass the existing wall-time allowance. The client now checks the allowance before registering each window's first Sol dispatch, after cache and reservation lookup. Only a window that enters Sol transport spends a slot. The one-slot regressions cover a resumed multiwindow recheck, fallback from a protected primary, and a persisted cache hit after the slot is spent.
- **Concurrent reservations.** A conflict on a new key or a replacement leaves the collect document queued. Both reservation and response writes check the owner. A superseded run's late success, invalid JSON response, or throttle cannot settle or annotate the replacement request, clear its attempt counter, or write to its ledgers. Two-connection regressions check those interleavings and verify that the replacement's response completes its item and charges both ledgers exactly once. Billed canonical failures keep their charges when an already-reserved correction is retried.
- **False links and idempotency.** Web results still require exact quote evidence and enter review as pending-only inferences. Lineage still validates source offsets and identity and withholds its completion marker for a deferred window. Web deferral leaves lineage coverage and recheck inspection incomplete. Earlier valid web findings keep stable IDs and review dedupe keys. The tested recheck preserves offsets and its existing pending findings across retries. The replay's new web finding stayed open in review, and counts for claims, employment, and career assertions matched the snapshot in the one-slot run.
- **Onjium and site guards.** The page renders one curated note badge and two badges for projected chef career entries. The old test's heading split counted a projected badge as a note badge. The corrected assertion checks the owning title, definition values, and note paragraph. The site's `SHOW_VERDICTS=false` and `SHOW_NEWSLETTER=false` guards passed, and the web tree scan found zero `noindex` matches. The diff contains no publication, seed, Instagram, proxy, or zecbot configuration changes.

## Copied-database replay

The extract-stage replay was rerun against a fresh private SQLite backup under `/tmp/kg-collect-rereview-xwacw475` with copies of the selected raw and text snapshots. The production extraction query preserved queue priority. The comparison marked out-of-cohort fetches ineligible on the copies. The protected-reservation scenarios assigned `6cb3c777ca5b` to a synthetic running owner from another daemon. The balance fixture reported zero and each mock Sol dispatch returned 120 usage tokens. Network access was blocked in the replay.

| Scenario | Comparison | Reviewed build |
| --- | --- | --- |
| Original ended owners, 3,840 seconds | `origin/main` dispatched nine times and recorded four cache hits. Both ledgers recorded 0.54 units. | Same dispatches, cache hits, and ledger totals. |
| Protected owner, 421 seconds | `origin/main` logged `previous_attempt_unknown_or_failed` and `1/1/0` called/failed/findings, with zero dispatches. | Skipped the protected fetch and dispatched on `fch_706ea0572597`, yielding one pending finding and one 0.06-unit entry in each ledger. The protected fetch stayed queued. |
| Protected owner, 3,840 seconds | `origin/main` dispatched on eight later fetches and counted the protected lookup as a failed call. | Dispatched on the same eight fetches, recorded one protected skip and zero failed calls. Both ledgers recorded 0.48 units. |
| Repeat of the eight dispatched fetches | | Eight cache hits, zero dispatches, zero new ledger entries. |

The pre-#152 code at `4291a03` also reproduced the zero-dispatch `1/1/0` outcome on the first matched document with its original abandoned owner and 421 seconds remaining. The copied replay models a responding Sol backup. The five real lineage rate limits are established by the incident data and covered separately by a mocked circuit-breaker regression.

## Rollback and verification

The change needs a code rollback only. Keep settled requests, ledger entries, and review items so a reverted collector can reuse them. Reverting restores the prior handling of protected lookups. A rollback smoke test ran `origin/main` on a copy of the build's one-slot database. It reused the newly settled request with one cache hit, zero dispatches, zero new cost or extractions, and the same open review item. `PRAGMA foreign_key_check` returned zero violations on the snapshot, replay copies, and rollback copy.

- `python3 -m pytest -q` passed with 1,042 tests and 441 subtests in both KST and UTC. This includes the one-slot failure, late responses after takeover, multiwindow recheck, false-link and publication rollback cases, and Onjium rendering.
- The focused collector, backup, lineage, recheck, review, and Onjium tests passed all 211 cases.
- `git diff --check origin/main` and `bash -n scripts/collect_daily.sh` passed.
