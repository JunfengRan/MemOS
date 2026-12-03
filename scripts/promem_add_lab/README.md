# Project memory Add verification

The default revision is `bf98a62b2723a1c53a6f8da49fe89a87dbeec2ed`.
The lab builds that tree from Git and runs the open-source ASGI app with a fresh
PostgreSQL 17, Neo4j, and Qdrant. The PostgreSQL image includes pgvector, btree_gist, and
zhparser. Candidate containers use an internal network and a read-only root
filesystem. The fixture provider supplies deterministic embeddings and a small,
fixed set of model and attachment responses. Results apply to this controlled
provider configuration.

## Run

From the repository root, with Docker, Git, Python 3.12+, and the lab's
dependency images available:

```sh
python3 scripts/promem_add_lab/run.py --suite whitebox
python3 scripts/promem_add_lab/run.py --suite all --private-cases /absolute/controller/cases
```

Use `--context` to select a Docker context and `--revision` to test a Git commit.
The public unit checks can also run directly:

```sh
PROMEM_ADD_LAB=1 python -m pytest -q tests/lab/promem_add --tb=no
```

The direct command requires `PROMEM_ADD_LAB_DSN` for storage and
`PROMEM_ADD_LAB_BASE_URL` for live stage checks. Use a disposable database
initialized by the candidate. The runner pauses the candidate during direct
queue tests so its workers cannot claim their fixtures.

## What is measured

| Contract | Public checks |
| --- | --- |
| Add review, acceptance and stages 1–2 | Raw write and per-space episode receipt, Unicode source coordinates, sanitization, attachment outcomes, turn construction, greeting skip, provider outage retry |
| Add review, stages 3–4 | Unmatched draft staging, persisted decision provenance, timeline retry and topic metadata, version-conflict rollback |
| Confirmed storage interface and PostgreSQL queue design | Worker transaction order, failure accounting, claim gates, lease recovery, close and split, ordering, turn upsert, raw/chunk deletion |
| Revised table design | Semantic catalog, generated search and indexes, scoped keys, interval and cross-space constraints, cascades, decision child rows |
| Field alignment and product requirements | The private HTTP judge covers open-source Add, task status and public reads |

Physical layout follows the revised table design. Public endpoints use the
open-source request and response contract. Cloud gateway mapping, exact
cross-request replay with the same supplied message ID, and competing episode
capacity units require separate interpretation. The lab uses scripted outputs to
test deterministic processing and persistence.

## Reports and private cases

Public results are written to `.lab-results/promem-add/<run-id>/`, which Git
ignores. The summary pins the candidate commit, harness commit, and available
specification hashes. Each public group writes JUnit and pytest output.
Exit codes are 0 for success, 1 for an executed suite with failures, and 2 for a
blocked prerequisite or missing result. Review skipped checks alongside the totals.

The black-box case pack is provided separately by the evaluator. It lives
outside Git in a directory with mode 0700 and runs in the independent judge
image. Private requests, full responses, and JUnit go to that directory's
`results/<run-id>/`. Only its filtered `feedback.json` is suitable for automated
repair-agent feedback. The candidate image is built from the selected Git tree
and runs without access to the case or result mounts.

Run repair agents in a separate sandbox with access to the public checkout and
the filtered feedback. A shell running as the controller account can read its
private case files.
