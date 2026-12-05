# P1 Agent Code Understanding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reduce Agent round trips and token use with bounded source-line search, batch source reads and position-level definition navigation.

**Architecture:** Reuse object search, source reads and the shared ADT client. Source-line search resolves an explicit, bounded object set, fetches current source and searches locally; it never claims SAP full-text indexing. Definition navigation POSTs the reviewed source buffer to `/navigation/target` with a source-position fragment and never saves.

**Tech Stack:** Python 3.10+, Click, ElementTree, unittest and existing ADT parsers.

**Spec:** `docs/superpowers/specs/2026-12-05-sap-watt-engineering-roadmap-design.md`

## Verified feasibility

On 2026-12-05 against `stg`, `POST /sap/bc/adt/navigation/target` with
`uri=<source URI>#start=<line>,<col>;end=<line>,<endcol>`, `filter=definition`,
`Content-Type: text/plain` and the current source body returned HTTP 200 and an
`adtcore:objectReference` with source `#start=` fragment. An earlier GET probe was not
valid for this workflow and must not be used as evidence.

## Global Constraints

- Bounded object count, source bytes, matches and response lines; no whole-system scan.
- Every result carries object/part/source URI and version semantics; partial reads exit nonzero.
- Search patterns are literal by default to avoid unbounded regex behavior.
- Navigation is candidate-buffer analysis, not proof of all runtime references.
- Preserve source envelopes and target/evidence-gap conventions.

---

### Task 1: Bounded source-line search and batch reads

**Files:** `src/sap_adt/adt/code_intelligence.py`, `src/sap_adt/adt/handlers.py`, `src/sap_adt/cli.py`, `tests/test_code_intelligence.py`

- [ ] Add `search-source QUERY --object NAME... [--type CLASS] [--package PACKAGE] --term TEXT` with at most 20 resolved objects, 2 MiB per source and 200 matches. Reject broad `Z*`/`Y*` patterns and empty terms.
- [ ] Return line number, exact line, bounded context and object identity; mark unreadable/truncated objects as evidence gaps.
- [ ] Add `get-source-batch` for 1..50 explicit object identities or relative source URIs, with per-object errors and aggregate byte caps.

### Task 2: Definition navigation

**Files:** `src/sap_adt/adt/code_intelligence.py`, `src/sap_adt/adt/handlers.py`, `src/sap_adt/cli.py`, `tests/test_code_intelligence.py`

- [ ] Add `goto-definition TYPE NAME --line N --column N [--part MAIN] [--implementation]`; fetch the current source, select the token end column, POST the candidate buffer and parse the returned object reference.
- [ ] Return target URI, line and zero-based column when present; empty/no-reference responses are explicit `not_found`, not fabricated definitions.
- [ ] Validate relative ADT source paths and reject credentials/query/fragment injection.

### Task 3: Verification and docs

**Files:** command index and references, `CHANGELOG.md`, `pyproject.toml`, generated snapshots

- [ ] Offline tests cover bounds, partial failures, URI parsing, empty references and XML escapes.
- [ ] Live `stg` verify one literal source search, batch read and the already-probed class-name definition navigation.
- [ ] Run full contract/unit suites and bump CLI 1.6.12.
