# Project memory Add review experiments

The default contract is the December 4 review. The default candidate is
`e6f2eaaad12e1fbfc32610523ec4597019351fb6`, the development snapshot at the start
of the experiment redesign. Choose a later commit with `--revision`. The
candidate comes from that Git tree, even when the harness is in a separate
worktree. The runner uses a fresh PostgreSQL 17, Neo4j, Qdrant and synthetic
provider for each suite.

## Run

Use Python 3.12+, Git and Docker from the root of the debug worktree.

```sh
python3 scripts/promem_add_lab/run.py --suite all
python3 scripts/promem_add_lab/run.py --suite whitebox --revision <candidate>
python3 scripts/promem_add_lab/run.py --suite blackbox --revision <candidate>
```

Use `--context` for the Docker context, `--reuse-images` to use provisioned
images, and `--spec-dir` for the directory containing these review sources.

- `review/Add 算法实现评审.md`
- `review/Add 算法实现设计.md`
- `review/项目记忆MemOS表结构文档(评审版).md`
- `review/drawio/Add 算法实现评审.drawio`

The manifest records the revision, harness commit, image digests and hashes of
all four sources. The white-box suite builds a separate reference schema
transactionally from the PostgreSQL blocks in the reviewed table document.
This allows PostgreSQL to resolve defaults, index predicates, generated
expressions and constraints on both sides of the comparison.

## Coverage

| Review | Where exercised |
| --- | --- |
| 01–06 acceptance, source rows and S1 | HTTP input/scope and fast readback, white-box field and turn boundaries, close, split, checkpoints, attachment and embedding paths |
| 07–09 S2 | White-box anchors, evidence checks, attachment deferral, window budgets, carry and resume. HTTP terminal behavior and unverified evidence. |
| 10–12 S3 | White-box recall scores, assignment, Formation triggers and guards, narrative validation and publish handoff. HTTP staged and published visibility. |
| 13–15 S4 | White-box entry-type decisions, version and lease fences, savepoints, rollback, visibility and clear. HTTP topic and entry reads. |
| 16 status and queue | White-box stage combinations, stage 6, ordering, leases, retry and metrics. HTTP receipt, active, completed, failure and absent status. |

The lifecycle probes follow the same task IDs from Add to scheduler status and
then to project Search and Get Memory. They check per-request counts, timing,
and published IDs across shared conversations and Spaces. The completed
project-only response has zero added/deleted counts and an updated count equal
to the number of committed Topic IDs. Gateway authentication and gateway
response filtering are outside this direct API experiment.

Every inventory entry names runnable pytest cases. The white-box inventory is
in `tests/lab/promem_add/coverage_*.json`. The HTTP judge inventory is in
`tests/lab/promem_add_judge/coverage_http.json`. The report joins those exact
parameterized node IDs against JUnit. The `edges_*.json` maps bind each labelled
draw.io decision exit to those probe IDs. A missing probe, figure or decision
exit blocks the result. Failed assertions and setup errors have separate counts.

The white-box container uses the candidate package and a disposable database.
The runner pauses candidate workers during the catalog and direct queue tests.
The HTTP suite runs in a separate judge image, with a read-only case mount, the
candidate HTTP URL and a writable results directory. It does not use database
state, internal Python interfaces or private cases. Its model and file fixtures
are synthetic, and model quality or production-gateway behavior is outside this
isolation experiment. Lease ownership, internal checkpoints, CAS, savepoints
and model input validation are white-box assertions. The gateway-generated
conversation ID, engineering-side replay and caller authorization are upstream
contracts.

Where the old branch and new review differ, review cases follow the reviewed
table and the relevant written rule. Figure 03 still shows a fingerprint box,
while the table omits a fingerprint and leaves replay to the gateway. Tests
check append semantics and the reviewed layout. The HTTP replay case accepts
one or two search results for two identical submissions and separately checks
that a distinct message is visible. Figure 09 and the table describe
window order by `chat_time`. The detailed implementation design specifies stored
`message_seq` order, which the late-batch probe uses to keep the reviewed append
order when timestamps differ across batches. Raw retrieval is checked at the
existing public Search boundary because the review promises post-acceptance
readability. The three storage lanes and the Topic header's visibility are
checked using the reviewed S3 plan / S4 publish timing. A provisional maximum
attachment wait has no numeric acceptance threshold.

## Reports and historical mode

Results live in `.lab-results/promem-add/<run-id>/`. Each suite writes pytest
logs, JUnit and `coverage.json`. The runner reports exit 0 for a matching
candidate, exit 1 for executed conformance failures and exit 2 for incomplete
or blocked execution. New assertions can score lower on the previous
implementation even when the harness is working correctly.

The historical contract retains the previous suite.

```sh
python3 scripts/promem_add_lab/run.py --contract legacy --suite whitebox --revision 7758fb02
python3 scripts/promem_add_lab/run.py --contract legacy --suite blackbox --private-cases /absolute/controller/cases
```

The historical sealed cases are a separate directory outside Git with mode
0700. Only their filtered feedback is intended for repair agents. The new
review suite reads its own synthetic HTTP cases.
