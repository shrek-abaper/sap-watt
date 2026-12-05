# P0 Governed Change Sets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add enforceable package/namespace policy, local change-set audit events and delivery verification of completed change-set evidence.

**Architecture:** Extend `SapConfig` and the existing `policy` module; resolve package metadata through `development.metadata`; bind policy into mutation targets. Add a small `audit` module used only by change-set execution. Extend `delivery` without changing existing evidence kinds.

**Tech Stack:** Python 3.10+, Click, requests, unittest, existing ADT handlers.

**Spec:** `docs/superpowers/specs/2026-12-05-sap-watt-engineering-roadmap-design.md`

## Global Constraints

- All SAP HTTP remains in `adt/client.py`; reuse `development.metadata`.
- No new error code, secret storage format, package dependency or IDE subsystem.
- Read-only remains the default; PRD and independent execute/debug gates are unchanged.
- Do not record source, credentials, diffs or lock handles in audit events.
- Run tests with `.venv/bin/python -m unittest ...`; generated docs only through sync tools.
- Commit only after focused and full offline verification and recorded real-system checks.

---

### Task 1: Configuration and policy matching

**Files:** `src/sap_adt/config.py`, `src/sap_adt/policy.py`, `src/sap_adt/cli.py`, `tests/test_executor_policy.py`, `tests/test_sap_adt_cli_config.py`

- [ ] Add optional `allowed_packages` and `allowed_namespaces` to `SapConfig`, profile loading/saving and complete environment loading. Validate lists of at most 100 nonempty strings; preserve profile values when unrelated settings are saved.
- [ ] Add `profile policy` view/replace/clear commands and show non-secret policy in `status`.
- [ ] Add `policy.object_rules(target)` and `policy.authorize_object(target, name, *, package=None, uri=None)`. Raise `policy.PolicyDenied` for a mismatch or unconfirmed required package; map it to `WRITE_DISABLED`.
- [ ] Tests cover absent versus empty lists, glob matching, prefix matching, AND semantics, env precedence, preservation and fail-closed package lookup.

### Task 2: Apply policy to generic source mutations

**Files:** `src/sap_adt/cli.py`, `src/sap_adt/adt/change_set.py`, `tests/test_change_set.py`, `tests/test_sap_adt_cli_write_source.py`, `tests/test_object_lifecycle.py`

- [ ] Extend `_write_target` with `policy.target(config)` identity and `audit_file`; preserve existing `url`, `user`, `profile`, `environment` and `client` keys.
- [ ] Enforce policy in create, write-source, write-definition, delete, activate and every change-set operation before a lock/write/activation.
- [ ] Bind resolved package and policy decision into each change-set item and add explicit `plan["transports"]`.
- [ ] Verify denied operations make no mutation call and that a changed target/policy invalidates the reviewed plan hash.

### Task 3: Change-set audit trail

**Files:** create `src/sap_adt/audit.py`, `src/sap_adt/adt/change_set.py`, `tests/test_change_set.py`

- [ ] Implement `append_change_set_event(path, event)` using append-only JSONL, user-only file permissions and bounded sanitized fields.
- [ ] Emit `started`, `operation`, `activation`, `gate` and `finished` events with run ID and UTC timestamp. Add `run_id`, `captured_at`, `completed_at` and `audit` to execution result.
- [ ] Fail before mutation when the initial audit write fails; stop subsequent operations when later audit persistence fails.
- [ ] Tests assert no `content`, `baseline`, `password`, `diff` or `lock_handle` keys and preserve unknown-state behavior.

### Task 4: Delivery evidence closure

**Files:** `src/sap_adt/delivery.py`, `tests/test_delivery_package.py`, `skills/sap-adt-cli/SKILL.md`, `skills/sap-adt-cli/references/executor.md`

- [ ] Add `change-set` to `KINDS` and `PRIMARY`; accept raw envelopes and result data.
- [ ] Verify top-level plan hash, completed outcome, operation errors, requested activation and final gate evidence. Add gaps for unknown/incomplete results and missing transport attribution; validate every explicit transport.
- [ ] Document the new asset kind, audit file, policy commands and version floor without changing generated files by hand.

### Task 5: Verification, version and commit

**Files:** `pyproject.toml`, `CHANGELOG.md`, generated compatibility/README snapshots

- [ ] Run focused tests, all 709 baseline tests, `python tests/check_contract.py`, `tools/sync_skill_runtime_docs.py --check` and npm install tests as applicable.
- [ ] Run real read-only package-metadata and allow/deny probes on `stg`; record that discovery/dry-run does not certify writes.
- [ ] Bump CLI from 1.6.9 to 1.6.10, add a changelog entry and regenerate required snapshots.
- [ ] Review the diff, scan staged content for secrets and commit with the required attribution trailer.
