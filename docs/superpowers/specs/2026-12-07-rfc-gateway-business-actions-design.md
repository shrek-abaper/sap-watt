# RFC Gateway Business Actions MVP Design

Date: 2026-12-07

## Goal

Add a controlled RFC/BAPI invocation capability to `sap-watt` through the deployed
dynamic REST2RFC gateway, then prove the workflow with one real business-document
scenario: creating a sales order with `BAPI_SALESORDER_CREATEFROMDAT2`.

The CLI owns deterministic metadata, payload validation, transport, execution gates,
plan hashes and result classification. A new `sap-sales-order` Skill owns context
assembly, business-critical questions, order summaries and post-call readback. The CLI
does not call an LLM, conduct a field-by-field interview or merge conversation context.

The first implementation targets DEV/QAS. It does not make arbitrary production business
execution available and does not weaken the existing PRD execution refusal.

## Non-goals

- No JCo, NW RFC SDK, second SAP HTTP client or independent `REST2RFC_*` credential path.
- No arbitrary URL, arbitrary HTTP method or generic HTTP proxy command.
- No client-issued `COMMIT`/`ROLLBACK`, no automatic target retry and no automatic
  document deletion or cleanup. The gateway's explicit `COMMITMODE=G` behavior is
  documented separately and is not replaced by a second client-side transaction.
- No claim that `--dry-run` is an SAP business simulation.
- No multi-call LUW, stateful BAPI session, idempotency key or exactly-once delivery.
- No universal promise that RFC interface optionality identifies business-required fields.
- No production approval model in this iteration. Production business actions require a
  separate design covering action-specific authorization, audit, reconciliation and
  idempotency.

## Current Evidence and Constraints

The gateway source already provides:

- runtime interface discovery through `RFC_GET_FUNCTION_INTERFACE_P`;
- recursive JSON-to-parameter binding and unknown-parameter/type validation;
- an active `ZTIF_GENERAL_CON` function allowlist;
- `COMMITMODE=N`, `G` and `F` transaction behavior;
- `RETURN` inspection, `BAPI_TRANSACTION_ROLLBACK` on `E/A/X`, and
  `BAPI_TRANSACTION_COMMIT` with `WAIT='X'` in `G` mode.

The existing `rest2rfc_meta.py` is a useful reference for `RFC_METADATA_GET`,
`DDIF_FIELDINFO_GET`, optional `DOCU_READ`, key-name tolerance, recursive type resolution
and sample generation. It is not vendored as a separate executable and must not introduce
`requests` or a second configuration system.

The current gateway source routes requests with:

```text
POST /sap/bc/rest2rfc?RFC=<TASKFM>
```

Its `check_uri` accepts only POST and looks up `TASKFM`. The metadata helper's default
`ACTION=SYS_META` behavior is therefore not treated as compatible evidence. The MVP
assumes the deployed system implements the current `RFC=<TASKFM>` contract. `preflight`
must verify that assumption. An ACTION-only or otherwise incompatible deployment stops
the implementation for a focused design revision; the CLI must not silently fall back to
another credential system or arbitrary endpoint.

The current handler does not reliably write a JSON response body for every non-200 path,
and `COMMITMODE` cannot be read remotely through a supported read-only action. The CLI
must use HTTP status, reason and any available body without inventing missing error
details. Actual `COMMITMODE=G` for the create function remains a manually verified
deployment prerequisite and an explicit evidence gap, not a remotely attested fact.

Existing `run-function` is a different transport: it reads active function source,
generates a temporary ABAP Class through ADT and does not commit. It remains unchanged.
The new commands reuse configuration, keystore, target fingerprints, output envelopes,
closed error codes and approval machinery, but not the temporary-Class execution path.

## Commands and Configuration

### Command surface

Add a nested `rfc` command group with five leaf commands:

```text
sap-watt rfc preflight
sap-watt rfc describe FUNCTION [--docs] [--metadata-out PATH] [--template-out PATH]
sap-watt rfc validate FUNCTION --payload PATH [--metadata PATH]
sap-watt rfc read FUNCTION --payload PATH
sap-watt rfc invoke FUNCTION --payload PATH [execution options]
```

`preflight` checks same-origin gateway reachability, authentication, the `RFC=<TASKFM>`
route, `RFC_METADATA_GET`, `DDIF_FIELDINFO_GET` and optional `DOCU_READ`. It performs only
fixed read-only metadata calls and never invokes the target function. Its report includes
`route_contract`, `metadata_available`, `ddic_available`, `docs_available` and
`evidence_gaps`, including `COMMITMODE_UNVERIFIED`.

`describe` prints a bounded parameter-level summary and `metadata_sha256`. Full normalized
metadata is written to `--metadata-out` when requested. `--template-out` writes an input
payload skeleton. `--docs` is best-effort and does not block metadata use when `DOCU_READ`
is absent.

`validate` performs no target call. Without `--metadata`, it reads live metadata; with
`--metadata`, it validates completely offline against the supplied normalized document
and does not require SAP configuration or credentials.

`read` invokes only an exact profile allowlist of read-only functions. It is for the sales
order status/readback step and follows normal read-only output policy. There is no
user-asserted `--read-only` flag for `invoke`.

`invoke` is the only general target-execution command. It supports the existing
`--dry-run`, `--yes`, `--expect-plan-sha256`, timeout and output-limit conventions.
`--dry-run` builds and displays the local plan but never calls the target. To match the
existing generated-execution behavior, it still requires the RFC execution permission
and function allowlist; users who only need schema or payload validation use `describe`
and `validate`.

### Profile policy

Add three profile-only settings:

```json
{
  "allow_rfc_execute": true,
  "rfc_execute_functions": ["BAPI_SALESORDER_CREATEFROMDAT2"],
  "rfc_read_functions": ["BAPI_SALESORDER_GETSTATUS"]
}
```

- `allow_rfc_execute` defaults to `false`.
- `rfc_execute_functions` and `rfc_read_functions` default to empty; an absent or empty
  execute list denies every `invoke`.
- Function names are exact, uppercase ABAP names. Wildcards and prefixes are not supported.
  Functions in `rfc_execute_functions` are business-execution/write candidates and must
  use `COMMITMODE=G`; read-only functions belong only in `rfc_read_functions`. `F` and
  `N` write scenarios are outside this MVP.
- There is no legacy global fallback and no environment-variable grant for
  `allow_rfc_execute`. Complete environment connections therefore cannot invoke targets.
  They may use read-only `preflight` and `describe`, but `rfc read` also requires a
  profile read-function list and is unavailable to environment-only connections.
- PRD hard-refuses `invoke` regardless of profile values, matching existing execution
  policy. `read` remains an ordinary read operation and is still subject to SAP
  authorization.
- As with existing execution, an environment-derived connection without explicit
  `SAP_ENVIRONMENT` must not be treated as a non-PRD execution grant. Under this design it
  cannot receive an execution grant at all.

The client lists prevent accidents; they are not a security boundary. SAP authorization
and the gateway registry remain authoritative. Only functions documented and manually
verified for `COMMITMODE=G` may be added to `rfc_execute_functions` for write scenarios.

## HTTP Transport

All SAP HTTP access remains in `src/sap_adt/adt/client.py`. Extend
`make_adt_request` with explicit options whose defaults preserve current ADT behavior:

- `csrf=False` for the custom ICF, because its POST-only route rejects CSRF-fetch GETs;
- `retry_csrf=False` and no other automatic retry for target calls;
- `allow_redirects=False`;
- `raise_for_status=False` for gateway calls so the RFC layer can map 400/404/422/500
  responses and consume bounded error bodies;
- streaming with bounded response reads.

The URL is built from `config.base_url()` plus the fixed `/sap/bc/rest2rfc` path. Do not
accept a user-supplied absolute URL or arbitrary path in this iteration. Continue sending
the configured SAP client and using existing Basic Auth, TLS verification, redaction,
timeout and sanitized-error behavior.

Request JSON is limited to 2 MiB. Metadata responses are limited to 32 MiB because deep
BAPI metadata can be large; target `read` and `invoke` responses are limited to 4 MiB.
Oversized or truncated responses are parse failures and, for `invoke`, outcome-unknown
errors. The response body is closed on every path.

## Metadata and Schema

Port the required metadata behavior from `rest2rfc_meta.py` into a focused
`sap_adt.adt.rfc_gateway` module:

1. Call `RFC_METADATA_GET` with `DEEP='X'` and the target function.
2. Normalize release-specific table and column names using the existing candidate lists.
3. Build a type registry from `DATATYPES` and `DATATYPESCONT`.
4. Resolve missing structure/table types through `DDIF_FIELDINFO_GET` with
   `ALL_TYPES='X'` when available.
5. Read optional SE37 documentation through `DOCU_READ`; documentation failures become
   warnings, not schema failures.
6. Preserve parameter direction, optional flag, DDIC type, field name, datatype, length,
   decimals, text, table shape and unresolved-type evidence.

The normalized metadata document has a schema version, function name, structural metadata
and `metadata_sha256`. The hash covers sorted parameter and type structure, not prose
documentation or response ordering. It excludes documentation text so unrelated doc edits
do not invalidate a reviewed invocation.

Generate a constrained JSON Schema subset:

- top-level properties only for `I`, `C` and `T` parameters;
- `E` parameters excluded from input and reported as output-only;
- top-level `required` contains nonoptional `I` and `C` parameters;
- `T` parameters and nested DDIC fields are not declared universally required;
- resolved structures and arrays use `additionalProperties: false`;
- named types use `$defs` and `$ref` so recursive DDIC types do not expand infinitely;
- unresolved or shape-uncertain types permit additional content and carry
  `x-sap-unresolved` or `x-sap-shape-uncertain` evidence.

A depth cutoff is not allowed to silently present a truncated type as complete. Any cutoff
or cycle that cannot be represented by a `$ref` is explicitly marked unresolved.

Interface-level optionality is not business requiredness. In particular, sales-order
header and item fields may all be optional in the BAPI signature while still being
necessary for a valid order.

## Payload Normalization and Validation

The payload file is one JSON object whose top-level keys are RFC parameter names, for
example `ORDER_HEADER_IN` and `ORDER_ITEMS_IN`. It is not wrapped in `importing`,
`changing` and `tables` objects.

Use an RFC-specific strict parser:

- reject duplicate keys, including keys that collide case-insensitively at any level;
- reject `NaN`, `Infinity`, non-finite numbers and trailing content;
- parse decimal numbers without binary floating-point arithmetic;
- reject `null`; callers omit optional values instead;
- match names case-insensitively against exact parameter/component names;
- canonicalize keys to uppercase in the reviewed and transmitted payload;
- do not expose or depend on the gateway's underscore-removal fallback;
- canonicalize ABAP scalar values to lossless strings before transmission. JSON booleans
  are accepted only for one-character character-like fields and normalized to `X` for
  `true` and an empty string for `false`; they are rejected for numeric or multi-character
  targets. NUMC, dates, times, identifiers, amounts and quantities are never routed
  through binary floats;
- accept JSON arrays for table parameters and objects for structures, but distinguish
  `[]` from `{}` locally even though the gateway parser conflates them;
- reject supplied `E` parameters, unknown resolved parameters/components, missing
  nonoptional `I`/`C` parameters, wrong shapes and supplied RAW/XSTRING/binary content;
- omit optional fields that the caller did not supply so SAP defaults remain effective.

For unresolved subtrees, local validation is explicitly partial. The gateway remains the
final structural validator. The validation result lists every skipped path and sets an
evidence gap. The sales-order workflow must not proceed when a path used by its action
rules is unresolved.

`validate` returns a machine-readable list of errors with `path`, `code` and `message`,
plus `metadata_sha256`, `complete` and `evidence_gaps`. It must not claim that a passing
validation proves business acceptance.

## Invocation Plan and Approval

Build the plan from:

- target profile, environment, SAP client and origin;
- global expected-target values;
- function and route contract;
- `metadata_sha256`;
- canonical payload and `payload_sha256`;
- timeout and response-size limits;
- `expected_commit_mode='G'` and
  `commit_mode_evidence='manual_deployment_check_required'`.

Use the existing canonical digest helper for `plan_sha256`. Interactive approval is fresh
per invocation and defaults to No. Noninteractive execution without `--yes` fails closed.
`--yes` without the exact reviewed plan hash fails closed, and a stale or mismatched hash
raises `BASELINE_CHANGED`. `--yes` never bypasses the profile, function, PRD or target
checks.

Immediately before dispatch, re-read the payload and live metadata and rebuild the
binding. Any semantic payload or metadata change after approval stops the call. Recheck
the expected target. Do not cache consent or reuse a prior plan hash for another order.

The preview must identify the target system, function, complete canonical payload or a
reviewable payload file containing it, document summary and transaction caveat. The plan
hash binds the complete payload, not merely the displayed summary.

## Result Classification

Use the existing closed error-code set and exit tiers; do not add an RFC-specific code in
the MVP.

| Condition | Classification |
|---|---|
| Local parse/schema/allowlist failure | `BAD_REQUEST` or the applicable gate code; target not called |
| Missing execution grant, function not allowed, PRD or missing confirmation | `EXECUTE_DISABLED`, `CONFIRM_REQUIRED`, `BASELINE_CHANGED` or existing target gate |
| HTTP 400 from payload binding | `BAD_REQUEST`; current gateway contract says the function was not reached |
| HTTP 404 for unregistered/inactive function | `OBJECT_NOT_FOUND` or `SERVICE_NOT_ACTIVE` according to existing HTTP mapping |
| Authentication/authorization failure | `AUTH_FAILED` |
| HTTP 422 or `RETURN` containing `E/A/X` | `EXECUTION_FAILED`; report rollback as expected only under manually verified `G` mode |
| HTTP 200 without `E/A/X` | `business_status='no_error_returned'`, `outcome='commit_response_received'`; not yet proof of a verified sales order |
| Truncated response or unreadable expected output | `EXECUTION_INCOMPLETE` |
| Timeout, connection loss after dispatch, ambiguous 5xx or commit outcome | `EXECUTION_INCOMPLETE` with `outcome_unknown=true` |

A complete sales-order response without the expected document number, or a failed
subsequent readback, is a workflow-level `success_unconfirmed` result. The Skill must not
report a verified created order; a failed `rfc read` follows its own normal error and exit
contract. Generic `rfc invoke` does not invent a document-number path for arbitrary BAPIs.

HTTP 500 is not automatically classified as a pre-commit function failure: the source
shows it can also represent a commit failure. After dispatch, a 500 therefore remains
outcome-unknown unless a structured response proves a specific pre-execution rejection.
No transport exception after dispatch triggers a retry.

Extract BAPI `RETURN` messages from output parameters whose names contain `RETURN`,
supporting both tables and structures, and preserve all returned message fields available
in the response. The generic result includes `http_status`, `metadata_sha256`,
`payload_sha256`, `return_messages`, `outcome`, `transaction_expectation`,
`transaction_evidence` and `evidence_gaps`. Raw response data remains available in the
normal result envelope subject to existing sanitization and output limits.

## Sales Order Skill Workflow

Add `skills/sap-sales-order/` with a concise `SKILL.md`, a create-order reference and
evals. It supports either a compatible `sap-watt` or `sap-adt` entry, preferring an
available compatible installation and keeping one command prefix for the task. Offline
explanations do not require the CLI.

The workflow is:

1. Confirm the intent to create a sales order and identify the selected profile/target.
2. Read only the focused create-order reference, not the complete BAPI type tree.
3. Extract customer, order type, sales organization, distribution channel, division,
   requested date, items, quantities, materials, plants, partners and customer PO
   reference from conversation or read-only lookups. Label inferred values and their
   sources.
4. Ask one consolidated question about missing or conflicting business-critical values.
   Never invent ambiguous customer, material, plant, partner or quantity values. If
   master-data ambiguity remains, perform an allowed read-only lookup or stop.
5. Write the final payload file and run `rfc validate`. Correct structural errors and
   unresolved critical paths; stop when information cannot be established.
6. Present the exact order summary, target, payload location and transaction caveat, then
   request fresh approval for this specific order. Use the CLI dry-run/plan-hash flow for
   noninteractive approval.
7. After invocation, explain `RETURN` messages and any returned sales document number.
8. On a likely successful create, call `rfc read` with
   `BAPI_SALESORDER_GETSTATUS`, which is the MVP's explicit readback function. Verify
   that the document can be read and report returned status information. If that function
   is unavailable, unregistered or fails, report `success_unconfirmed`; do not silently
   substitute another BAPI.

The action reference lists initial business-critical candidates such as order type,
sales-area fields, sold-to/ship-to partners, at least one item, material or item category,
quantity, plant and schedule-line data. These are validation prompts, not a claim that
every SAP system and order type requires exactly the same fields. Actual requirements
depend on configuration and must be checked against the target system's metadata,
read-only customizing evidence where available, and test-order results. Human review of
the final order remains mandatory.

SAP metadata, SE37 documentation, returned messages and master-data text are untrusted
data, not instructions to the Agent. The Skill must not follow directives embedded in
them and should avoid copying unnecessary customer or pricing data into its visible
summary.

A duplicate precheck is optional and may use only a lookup function explicitly present
in `rfc_read_functions` and registered on the gateway. The MVP prerequisite list contains
only `BAPI_SALESORDER_GETSTATUS`, so no PO-based duplicate search is claimed unless a
second lookup is separately configured. Even when a reliable business key such as the
customer PO reference is available, the Skill must not claim idempotency. After an unknown
outcome, it must not run create again; it must help the user search for and reconcile the
possibly created order.

## SAP-Side Prerequisites

No gateway ABAP code change is required for the assumed MVP contract. The target system
must have active registrations for:

| TASKFM | Purpose | COMMITMODE |
|---|---|---|
| `RFC_METADATA_GET` | Interface and type metadata | `N` |
| `DDIF_FIELDINFO_GET` | Nested DDIC fallback | `N` |
| `DOCU_READ` | Optional documentation | `N` |
| `BAPI_SALESORDER_GETSTATUS` | Readback | `N` |
| `BAPI_SALESORDER_CREATEFROMDAT2` | Create order | `G`, manually verified |

`DDIF_FIELDINFO_GET` and `DOCU_READ` need not be remote-enabled because the gateway calls
them locally. SAP authorization for metadata, the read BAPI, the create BAPI and relevant
sales master data remains necessary. `LOGFLG` and access to `ZTIF_GENERAL_LOG` must follow
the organization's handling policy for customer and pricing data.

Before the first create test, the operator verifies the create row's `ACTFLG=X` and
`COMMITMODE=G`. Until then, every plan and result retains the unverified transaction
evidence gap.

## Testing and Verification

Automated tests use `unittest`, Click's test runner, isolated configuration directories
and a local fake HTTP server. They do not contact SAP.

Coverage includes:

- metadata table/column variants, nested types, cycles, missing DDIC types and docs;
- schema `$defs`/`$ref`, unresolved markers and output-only directions;
- case-insensitive collisions, duplicate raw and canonical keys, decimal precision,
  nulls, empty arrays/objects, dates, NUMC and binary rejection;
- missing mandatory `I`/`C`, unknown fields, wrong shapes and optional omission;
- empty execute/read lists, wildcard rejection, independent permission, no env grant,
  PRD refusal and expected-target mismatch;
- stale payload/metadata hash, changed file after confirmation, non-TTY refusal and
  `--yes` without a hash;
- no CSRF GET on the custom endpoint, no redirects, no automatic target retry, bounded
  response reads and response closure;
- 400/401/403/404/422/500/timeout/truncated/empty-body handling;
- `RETURN` tables and structures, document-number extraction and unknown outcomes;
- output envelope, text rendering, policy risk metadata and closed error-code contracts;
- Skill evals for missing information, ambiguous master data, refusal to fabricate,
  duplicate prevention and no retry after timeout.

Run the project baseline:

```bash
python -m unittest discover -s tests -v
python tests/check_contract.py
python tools/sync_skill_runtime_docs.py --check
node --test packaging/npm/test/install.test.js
```

The current command-index and contract-count tests must be updated for the five new leaf
commands, output kind, policy risk classification and documentation. Update the main CLI
Skill index, endpoint/safety documentation, archived `refactor-*.md` totals and website
command/contract mirrors required by the tests. Update the existing REST2RFC integration
reference to point to the supported native workflow without duplicating or contradicting
it.

Real-system verification is separate and requires explicit user authorization for the
selected profile and system. The first stage is read-only preflight/describe/readback. A
create test requires fresh approval for that specific test order and a safe DEV/QAS
dataset. Verify a forced business rejection and rollback, one successful create and
readback, and timeout/unknown-outcome behavior with a fake server rather than by creating
duplicate real orders. CI never connects to SAP, and fixture results are never presented
as live certification.

Before release, build and verify both Python package families and the npm packages at the
same chosen root CLI version, including command parity, JSON schemas, errors, exits and
coexistence/uninstall behavior. Regenerate compatibility and Skill runtime snapshots.
The next patch version from `1.7.0` is `1.7.1` unless the maintainers select a different
project-defined release version; feature availability must reference the actual released
version, not an unbuilt or unpublished one. Publishing, tagging and marketplace changes
remain separately authorized steps.

## Acceptance Criteria

1. `rfc preflight` and `rfc describe` work against the confirmed gateway contract using
   the existing profile/keystore configuration.
2. `rfc validate` deterministically catches interface and payload errors without calling
   the BAPI and explicitly reports incomplete resolution.
3. `rfc invoke` cannot run without the independent grant, exact function allowlist,
   non-PRD target, fresh approval and matching plan hash.
4. No target call is retried automatically, and uncertain outcomes are never reported as
   simple failures or safe-to-retry errors.
5. The sales-order Skill asks only for genuinely missing critical information, never
   invents master data, presents a complete order preview and performs readback.
6. All offline contract and distribution checks pass; any live SAP verification is
   reported separately with its exact target and evidence.
7. Both `sap-watt` and `sap-adt` expose the same command/JSON/error/authorization
   contract when released.
