# SAP Watt Engineering Iteration Design

Date: 2026-12-05

## Goal

Complete four independently shippable batches in order, each with offline regression
coverage, real-system feasibility checks, documentation and one commit:

1. governed change sets and evidence closure;
2. a thin MCP adapter over the existing CLI/core authorization model;
3. agent-oriented code understanding;
4. Git/abapGit/AFF to transport traceability.

The product direction remains a headless, evidence-first SAP engineering toolchain,
not a full ABAP IDE.

## Batch 1: governed change sets

### Policy model

Profiles may declare `allowed_packages` and `allowed_namespaces`. Complete environment
connections use `SAP_ALLOWED_PACKAGES` and `SAP_ALLOWED_NAMESPACES` as comma-separated
lists. An absent or null dimension is unrestricted; an explicitly empty list denies all
objects in that dimension. When both dimensions are configured, both must match.

Package patterns are case-insensitive glob expressions. Namespace entries are
case-insensitive object-name prefixes. Package attribution comes from the existing
`development.metadata(uri)` ADT object-properties path. A required but unconfirmed
package fails closed.

The policy applies to `create-object`, `write-source`, `write-definition`,
`delete-object`, `activate` and `apply-change-set`. Execution-owned temporary `$TMP`
classes and debugger operations remain under their independent execution/debug grants.

### Audit and evidence

Real CLI mutation targets include an audit file under `~/.sap-adt-cli/`. Change-set
execution appends JSONL events with a run ID, plan hash, target fingerprint, explicit
transport IDs, operation IDs, stage/status/error code and timestamps. It never records
source, passwords, diffs, lock handles or full SAP response bodies.

An audit failure before the first mutation prevents that mutation. An audit failure
after a mutation stops subsequent operations and leaves the result incomplete/unknown;
there is no automatic replay.

Execution results include UTC start/completion timestamps and a run ID. `delivery pack`
accepts `change-set=PATH`, verifies the top-level plan hash and requires a completed
outcome, no operation errors, verified requested activation and no failed final gates.
Unknown, partial or failed outcomes become explicit delivery gaps. Explicit transport
IDs are checked against declared delivery transports; absent transport attribution is
an evidence gap, not proof that no transport exists.

### Verification

Unit tests use mocked ADT and isolated config directories. Real-system verification
first checks package metadata and allowed/denied policy decisions with read-only calls.
No real write is implied by discovery or a successful dry run. Any full live write
verification requires the project's separate fresh mutation approval and a disposable
object; otherwise it remains explicitly unverified.

## Later batches

- MCP: protocol adapter only; no second HTTP client, permission model or output schema.
- Code understanding: bounded source search, position-level definitions/references and
  batch source reads with explicit URI/part/version and stale-cache semantics.
- Git traceability: consume explicit mappings and abapGit/AFF metadata; never infer
  commit-to-transport provenance or claim server-side serialization without evidence.

## Constraints

Preserve `sap-watt`/`sap-adt` parity, existing configuration and credential identifiers,
JSON envelopes, closed error codes and exit tiers. Update generated docs through the
project sync tool. Do not push, tag, publish or switch branches. Each batch gets its own
root patch version unless project release conventions require otherwise.
