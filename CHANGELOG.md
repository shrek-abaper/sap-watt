# Changelog

## CLI 1.7.4 / plugin/docs 1.4.7 — 2026-12-30

- Expand the local `configure` wizard in both `sap-watt` and `sap-adt` to
  confirm the environment and show independent execution and DEV-only
  deployment permissions.
- Preview the connection, effective permissions, and source policy before
  saving. The password is never shown, and cancellation leaves configuration
  and credentials unchanged. The wizard does not connect to SAP.
- Honor explicit settings flags without opening the wizard. Updates preserve
  unspecified TLS and capability settings on existing profiles.

## CLI 1.7.3 / plugin/docs 1.4.6 — 2026-12-24

- Allow DEV Fiori deployment authorization from complete environment/dotenv
  connections or a global fallback for explicitly marked DEV profiles.
  Profile values win over the global setting; environment connections require
  explicit `SAP_ENVIRONMENT=dev`.
  Transport authorization and fresh interactive confirmation remain required.
- Document precedence and guards in `configure --help` and `fiori deploy --help`.
  Read-only Fiori asset inspection remains available in QAS and PRD, subject to
  SAP endpoint availability and read permissions. Live V4 and real BSP
  deployment remain unverified.

## CLI 1.7.2 / plugin/docs 1.4.5 — 2026-12-24

- Add on-premise Fiori development to both `sap-watt` and `sap-adt`, reusing
  SAP profiles and credentials for Gateway discovery, EDMX export, annotation
  checks and bounded read-only live preview.
- Generate Fiori elements apps, preview mock data, lint and build using an
  optional Node.js engine. Run `fiori setup --check` to check prerequisites;
  install with `fiori setup` or confirm on first use. Non-interactive project
  commands do not install dependencies.
- Add BSP comparison, RAP and transport impact evidence, and experimental
  DEV-only deployment requiring independent permission, transport controls
  and interactive confirmation. Add `sap-fiori-dev` as the fifth Skill.
- Verification limits: V2 discovery, metadata export and bounded live reads
  were exercised on SAP. V4 was tested offline only. Full browser interaction
  and BSP deployment were not verified; repository access returned HTTP 403.
  Modern UI5 lint rules may flag older on-premise targets.

## CLI 1.7.1 / plugin/docs 1.4.4 — 2026-12-19

- Fix MCP tool discovery and stdio startup on supported Click versions. Report
  local catalog initialization failures instead of suggesting a SAP network retry.
- Let `get-dump` read same-system dump feed entry URIs directly.
- Clarify when a namespaced ATC variant is listed but its ADT details are
  unavailable. Keep the existing error code and exit tier.
- Correct the MCP JSON example, `inspect-element` argument, saved-profile
  policy guidance and OData Postman entity placeholder guidance.

## Plugin 1.4.3 — 2026-12-19

- Renamed the Claude Code marketplace from `sap-engineering` to `sap-watt`.
  The new installation ID is `sap-watt-skills@sap-watt`. The GitHub source,
  plugin name and four Skill IDs are unchanged. Existing installations must
  remove the old marketplace and add the same GitHub source again.
- Plugin-only release. The Watt and sap-adt CLIs remain at 1.7.0.

## Plugin 1.4.2 — 2026-12-19

- Renamed the Claude Code plugin to `sap-watt-skills`; the marketplace remains
  `sap-engineering`. Existing users must install the new ID and remove the old
  `sap-engineering-skills` entry to avoid duplicate Skills.
- Streamlined the four Skill entry points, split out CLI reference material,
  and clarified offline code review and transport release decisions.
- Plugin-only release. The Watt and sap-adt CLIs remain at 1.7.0.

## CLI 1.7.0 / plugin/docs 1.4.1 — 2026-12-05

Includes the unreleased 1.6.10–1.6.13 development increments; no intermediate
1.6.10–1.6.13 package was published to npm or PyPI.

- Add `git trace TR --repo ... --mapping-file ...` for bidirectional traceability
  between explicit object/file mappings, local commit history and current TR
  membership. The reverse direction lists every unmapped TR object, and
  uncommitted files remain separate from commit-bound evidence.
- Report bounded Git history, `.abapgit.xml` presence and adjacent AFF metadata
  pairs without schema validation, remote Git access or a claim of SAP
  abapGit serialization. Optional exclusive JSON output carries target,
  timestamp and TR binding into `delivery pack`.
- Verification: 745 Python tests, 125-command contract, generated snapshots and
  49 npm tests passed. On live `stg`, released request ECDK901619 exposed 38
  objects; a temporary Git repository explicitly mapped one real Class. The
  mapped object was verified in the TR and linked to one commit, 37 unmapped
  objects were reported and the expected coverage exit was 1. The resulting
  trace JSON passed delivery target/time/TR binding checks while preserving the
  unmapped-object gap. History rename following, all-ref provenance and full
  AFF schema validation remain outside this implementation.

### Release distribution

Linux and Windows native runtimes passed diagnostics/debugger/execution or
isolated npm dual-entry smoke as applicable. Windows-local npm regressions
passed 43 with 6 platform-specific skips and 0 failures. Both macOS targets
passed offline tests, native build and isolated npm installation in Actions run
47527475346. The Windows Inno Setup 6.7.4 installer also passed temporary-path silent
install, same-version upgrade, PATH/config preservation and uninstall smoke.
Public registry installation and marketplace verification passed after publication.

### Internal structure

- Split transport-request, diagnostics/version-history and repository-read ADT
  domains while keeping `adt.handlers` as the shared-helper facade; the latter
  dropped from 2,661 to 877 lines. Group MCP, Git and evidence implementations
  into dedicated packages and move their Click groups under `commands/`.
- Preserve existing command names, JSON/error contracts and handler patch
  seams. This is the first structural increment; further extraction of the
  remaining large `cli.py` command bodies is not claimed as complete.

### Bounded source understanding

- Add `search-source` for literal, case-insensitive search over exact objects
  or one direct package. Results include object/URI, line/column and bounded
  context; read failures, package limits and match truncation remain visible.
- Add `get-source-batch` for up to 50 object/source-URI reads with 2 MiB
  per-source and 8 MiB total budgets, per-item errors and source hashes.
- Add `goto-definition` for position-level ADT navigation using a POSTed
  current-source candidate buffer. Empty references return `found:false`;
  neither command saves nor activates source.
- Expose all three read primitives through the MCP allowlist and document that
  local bounded search is not SAP HANA full-text search or proof of dynamic
  impact.
- Verification: 743 Python tests, 124-command contract, generated snapshots and
  49 npm tests passed. Live `stg` checks found two literal matches, read two
  classes (7033 bytes) in one batch and resolved a class-name definition to a
  real source URI/line. Package-wide search, partial byte budgets and
  implementation navigation remain fixture-tested rather than live-certified.

### MCP stdio adapter

- Add dependency-free `mcp serve` and `mcp list-tools`. The stdio JSON-RPC
  server negotiates three MCP protocol versions and exposes an explicit
  read-only catalog of object/source/DDIC/history/diagnostic commands.
- Tool calls reuse the existing Click command tree, profile/target guards,
  package policy and JSON envelopes. SAP failures retain `isError`, structured
  evidence and exit tiers; no second HTTP client or permission layer is added.
- Exclude source/transport mutations, execution/Unit/debug, configuration,
  SQL/data preview, local file buffers and evidence-producing file writers
  from the initial catalog.
- Verification: 735 Python tests, 121-command contract, generated snapshots and
  49 npm tests passed. A real `stg` stdio handshake listed 56 tools and completed
  a bounded `search-object` call with the selected profile; stderr was empty
  and stdout contained only the three JSON-RPC responses. The final catalog
  excludes the local-file `type-hierarchy` command and contains 55 tools. MCP
  write tools and non-stdio transports remain unverified/unsupported.

### Governed change sets and evidence

- Add profile-scoped package glob and object-namespace prefix policy for
  source creation, writes, definitions, deletion, activation and change sets.
  `profile policy` manages the values; complete env connections support
  `SAP_ALLOWED_PACKAGES` and `SAP_ALLOWED_NAMESPACES`. Absent/null remains
  unrestricted, while an explicit empty list denies that dimension.
- Bind resolved packages and target policy into change-set/write plans. Add
  sanitized append-only JSONL audit events under the CLI config directory for
  change-set start, operation, activation, gate and finish stages. Audit failure
  before the first mutation prevents writes; later failure stops subsequent
  operations and preserves incomplete/unknown evidence.
- Add `change-set` delivery evidence validation for the top-level plan hash,
  completed outcome, operation evidence, requested activation, final Unit/ATC
  gates and explicit transports. Existing delivery kinds and default required
  categories are unchanged.
- Verification: 729 Python tests, command/output contract, generated runtime
  snapshots and 49 npm tests passed. Isolated-HOME profile-policy CLI checks
  and live `stg` package attribution/allow-deny decisions passed. A disposable
  `$TMP` program was created, written and activated through a reviewed
  change-set plan, then deleted and confirmed absent by search. Its six audit
  events and delivery change-set hash/outcome/operation validation passed;
  audit content contained no source, baseline, diff, password or lock handle.
  Multi-object partial failure, real transport-bound evidence and audit-write
  failure after mutation remain fixture-tested rather than live-certified.

## CLI 1.6.9 / plugin/docs 1.4.0 — 2026-12-05

- Add 32 command paths across ATC governance, API release states, object/CDS
  dependency graphs, system and activation evidence, text elements, source
  formatting, parameterized CDS/DDIC previews, SQLM/ST05/Cross Trace and ABAP
  Trace reads, CDS Unit dependency/double data, repository type catalog and
  transport request checks.
- Add `runtime workprocesses` through typed `TH_WPINFO` and `transport check`
  through `TR_READ_REQUEST`/`TR_CHECK_REQUEST`. Both use the reviewed temporary
  Class execution lifecycle and require `allow_execute`; transport checks do
  not release or lock the request.
- Extend XML definition reads to table types, DDLX, DRUL, DTDC, DTEB, DB
  procedure proxies and KTD. Add DDLX/DRUL/DTDC source reads and
  `get-class --abap-doc`. Preserve raw XML evidence where specialized parsing
  is not verified.
- Fix typed function wrappers for `LIKE <DDIC field>` imports and allow
  underscores in real transport request identifiers. CDS dependency responses
  containing `CDSFRWK_ERRORS` now fail closed instead of appearing successful.
  Review hardening also binds `TR_READ_RC`/`TR_CHECK_RC` to execution failure,
  classifies both execution-backed commands as high-risk, excludes nested
  package references from inactive-object lists, parses wrapped relation
  graphs, and reports ATC catalog truncation and empty failure-log shells as
  partial evidence.
- Live stg/QAS and dev verification covered object/CDS relations, ATC
  variants/results/worklists, API release metadata, SQLM, ST05, Cross Trace
  catalogs, parameterized CDS rows and metadata, activation graph, text
  elements, formatter, system feeds, table-type/DDLX/DRUL/DTDC/DB-proxy/KTD
  definitions, ABAP Doc HTML, `TH_WPINFO`, `TR_CHECK_REQUEST`, and a real ABAP
  Trace hitlist. Temporary verification Classes and CDS objects were cleaned
  up and absence read back.
- Nonempty Trace statements/details, activation result IDs, nonempty ATC
  failure logs, CHKE/exemption approval, DTEB instances and full-name mapping
  remain sample- or protocol-limited. Empty lists and raw XML are not presented
  as complete positive certification. The direct ADT workprocesses endpoint is
  unsupported on the tested systems; `TH_WPINFO` is the verified alternative.
- Offline release candidate: 709 Python tests, command/output and generated
  snapshot contracts, 49 npm tests, Linux diagnostics/debugger/execution
  smokes, Python wheel/sdist builds and isolated `sap-adt`/`sap-watt` installs.
  Both Python entries also passed a live read-only SAP check. Linux and Windows
  native npm install/version/dual-entry uninstall checks passed; Windows-local
  npm regressions passed 43 with 6 platform-specific skips and 0 failures.
  Both macOS targets passed native Actions build and isolated npm installation
  in run 47485294196. Public registry installs are verified after publication.

## CLI 1.6.8 / plugin/docs 1.3.9 — 2026-12-03

- Add controlled transport mutation commands for requests and tasks:
  `update-transport` changes short/long description, owner, target or CTS
  project in separate action groups; `delete-transport` deletes and verifies
  absence; `remove-tr-object` removes E071 object records from a request/task
  without deleting repository objects.
- Require `allow_transport` plus fresh confirmation for every mutation.
  Description saves are read-modify-write and preserve unchanged target, CTS
  project and long text. Object removal validates membership and position
  against current GET; task-owned entries must use the task number.
- Extend shared ADT CSRF handling to DELETE. Every update/delete/removal is
  read back: rejected-but-unchanged writes return the SAP error, fully applied
  writes are verified even after a transport error, and partial or unknown
  outcomes use `WRITE_INCOMPLETE`. Object-removal errors retain
  `data.deleted`/`data.remaining`; no automatic blind retry is performed.
- DEV 7.56 live verification covered request/task long descriptions, owner and
  target action paths with same-value writes, request/task deletion and
  absence readback, a rejected CTS-project write (no CTS project exists), and
  single-object E071 removal from a task. All dedicated probes and a disposable
  program were cleaned up. Real owner/target changes, the CTS-project success
  path and multi-object partial SAP failure remain unverified.
- Offline verification: 659 Python tests, command/output contract, generated
  runtime snapshots, 49 Linux npm tests, 43 Windows npm passes (6 skips), and
  website documentation tests. Linux/Windows native dual-entry npm installation
  and uninstall coexistence passed; Linux diagnostic/debugger/execution smokes
  passed. Both macOS targets passed native Actions build and install smoke
  (run 47128579512). The Windows desktop installer was not rebuilt for 1.6.8;
  public registry installs are verified separately after publication.

## CLI 1.6.7 / plugin/docs 1.3.8 — 2026-11-28

- Introduce **Watt — Power your SAP Engineering**, an independent engineering
  CLI for SAP lifecycle work. ADT/ABAP remains the current foundation, not a
  claim of complete lifecycle coverage or an embedded LLM/agent.
- Add functional `sap-watt` Python/npm packages. Python pins the same-version
  `sap-adt-cli` core; npm reuses its native assets with an independent runtime
  slot. Each package owns only its own command; bare `watt` is not installed.
- Make help/version, npm installation guidance and updates entry-aware.
  Python environments containing Watt update the facade and pinned core
  together; npm updates the actual owning package, never the other entry.
- Preserve `sap-adt`, module/Skill/plugin IDs, configuration, credential
  identifiers, environment variables, native asset names and Windows identity.
  Existing operation, JSON, consent and non-production gates are unchanged.
- Publish bilingual positioning, design principles and migration guidance;
  generated Skill snapshots distinguish Watt's 1.6.7+ minimum from legacy
  compatibility. Review and transport decisions remain advisory.

## CLI 1.6.6 / plugin/docs 1.3.7 — 2026-11-28

- Distribute the JCo properties reference as Markdown for skill-platform
  compatibility; its original properties block and config generator are unchanged.
- Add configured-target expectations (origin/client/environment), operation risk,
  approval annotations and error categories. Normalize explicit JSON envelopes
  for online/local commands and usage failures without replacing text output.
- Read enhancement/BAdI, message-class and lock metadata; retain existing RAP
  readers/history and add bounded static impact graphs and strict two-profile
  active-object comparisons. Missing sides never become empty baselines.
- Add Unit gates, intentionally failing local test skeletons, supplied
  source/target-bound line coverage and hashed result/JUnit bundles. Zero tests
  remain `not_run`; native coverage instrumentation/authenticity is not claimed.
- Collect bounded dump/message diagnosis bundles; analyze TR/task objects,
  observed technical risk and cross-profile versions. Read/export one DDIC
  table/database view and compare matching selections by keys, not row positions.
- Aggregate SAP syntax/ATC and bound native abaplint JSON reports. Incomplete
  engines and unknown severities never pass; no automatic tool installation.
- Bridge read-only local Git status, explicit TR/object/file mapping and changed
  repository-file export. No fetch/commit/push or SAP abapGit serialization is
  performed. Membership remains unverified unless explicitly checked online.
- Assemble requirement/TR evidence packages with nested hash/size/member checks,
  target/TR/age binding, explicit applicability and inherited gaps. No replay,
  business-completeness inference, release approval, LLM or persistent index.
- Real SAP verified metadata, bounded references, two-profile source/config
  comparisons and syntax/ATC. The standard-class Unit run executed zero tests;
  TR/dump success paths remain fixture-tested because the available lists were
  empty. These limitations are not promoted to live certification.
- Rebuild Linux/Windows and both native macOS runtimes, isolated npm
  installations and the Windows desktop installer. Linux ran 613 Python and
  47 npm tests; Windows passed 40 targeted executor tests and 42 npm tests
  (5 skips). Both macOS jobs passed their suites and installation smokes in
  Actions run 46073493281. Silent Windows install/upgrade/uninstall and native
  PATH cleanup tests preserved configuration and user/machine PATH.

## CLI 1.6.5 / plugin/docs 1.3.6 — 2026-11-22

- Extend ABAP Unit to bounded explicit/Package/TR-task regression selection,
  repeatable risk/duration sets, aggregate evidence and local JUnit. Each object
  executes once; unknown requests stop the remainder. Dangerous/critical Unit
  now requires independent `allow_execute`, non-PRD and reviewed confirmation,
  not generic `allow_write`. JUnit dry-runs bind the new report path without
  writing it.
- Add `get-function-signature` and typed `run-function` with source-derived
  interfaces, JSON inputs/outputs and classical exception status. Add explicit
  `run-report --variant/--parameters-file` SUBMIT/List-capture wrappers; native
  Report defaults remain unchanged. Both use the existing execution-owned
  temporary Class and do not require generic write consent or auto-COMMIT.
- Extend controlled creation/source lifecycle to Include, Function Group/
  Function, Domain, Data Element, Structure, Table, CDS, DCL, BDEF, SRVD and
  unpublished SRVB. Domain/Data Element definitions use locked object-root XML
  updates, not text-source endpoints. SRVB requires explicit protocol/category
  and service definition; unsupported mutation contracts fail closed.
- Add reviewed `delete-object` with independent absence readback, excluding
  tables, containers and published/unknown bindings. Existing DDIC storage
  conversions, cascade deletion and service publication are not automated.
- Add bounded dependency-ordered `apply-change-set`, per-object verified writes,
  combined activation/readback and final Unit/ATC evidence gates. Creation and
  first writes against generated stubs remain separately reviewed phases.
  Partial changes are retained and reported, never automatically rolled back.
- Separate implemented object operations, discovery advertisement and live
  verification in the compatibility report. Honor discovery's advertised
  child-resource templates, parent-bound Function Include names and modern
  TABLES row types; generate the correct TABLES-before-CHANGING call order.
- DEV acceptance covers typed inputs/outputs and classical exceptions,
  parameterized/variant Report List capture, DDIC/RAP development, two-object
  Unit/JUnit and recursive Package selection, and dependency-ordered changes
  with real final Unit/ATC gates. Execution-only paths keep generic writes off.
  All owned fixtures were independently confirmed absent; saved permissions
  were unchanged. DEV rejects dangerous Unit classes at its server risk limit:
  the CLI reports incomplete/nonzero, never overrides that policy.
- New DDIC definitions accept identity-matched `version=new` evidence when a
  backend ignores the active-version query. Table writes and activation require
  confirmed new-object metadata; existing/uncertain table conversion stays
  blocked. Physical table activation, published service runtime, non-local
  transport mutation and cross-system behavior are not claimed verified.
- Rebuild and verify Linux/Windows and both native macOS runtimes, clean Python
  installation, npm packages and the Windows desktop installer. Linux passed
  560 Python tests and 47 npm regressions; both native macOS jobs passed their
  suites and installation smokes in Actions run 44951555059. The Windows
  installer passed native PATH helper tests, silent install, same-version
  upgrade and uninstall without changing configuration or user/machine PATH.

## CLI 1.6.4 / plugin/docs 1.3.5 — 2026-11-21

- Supplement the release with the Windows x64 desktop installer, built on the
  Windows host using portable Inno Setup 6.7.4. Native PATH helper tests,
  silent per-user install, same-version upgrade and uninstall passed without
  changing user configuration or user/machine PATH. The installer remains
  unsigned; graphical/elevated installation and real PATH mutation are unverified.
- Let `run-abap` use independent `allow_execute` without `allow_write`, like
  Class/Report execution. Execution approval includes only its invocation-owned
  `$TMP` Class lifecycle; generic create/write/activate commands retain the
  write gate. SAP development permissions and all execution safeguards remain.
- Add named Class main/definitions/implementations/testclasses reads and verified
  writes. Bind part/options to reviewed plan hashes; lock/activate the parent.
  Missing include generation requires explicit `--create-part`, with no blind replay.
- Add `check-source` for unsaved UTF-8 buffers and opt-in
  `write-source --check-before-write`; failed/unavailable checks prevent saving.
- Add controlled `create-object` for Class, Interface, executable Program and
  Package: absence/package/TR preflight, fresh approval, one POST and metadata
  readback; no overwrite, implicit source upload/activation or unknown-outcome deletion.
- Add `get-rap` source/binding evidence and same-origin bounded `odata-read`
  metadata/entity GET. No RAP publication/actions/business-data writes.
- DEV verified local creation/cleanup, all four Class parts, missing test include,
  candidate rejection, activation/Unit, RAP source/unpublished-binding evidence
  and technical OData V2 preview. Published RAP/V4 runtime and non-local package/TR
  creation remain offline-tested rather than live-verified.

## CLI 1.6.3 / plugin/docs 1.3.4 — 2026-11-21

- Added controlled `run-class` (IF_OO_ADT_CLASSRUN), `run-report` (default
  selections, raw List output) and `run-abap --file` (method-body snippets
  including local functions, BAPIs and method calls). All use ADT HTTP,
  without PyRFC/native RFC dependencies.
- Added independent profile-only `allow_execute`, capability-only configure
  updates and `SAP_ALLOW_EXECUTE` with explicit environment. PRD is refused.
  Snippets additionally require `allow_write`; `--yes` binds a reviewed
  `--dry-run` plan hash. No automatic business COMMIT or rollback.
- Temporary Classes are unique and limited to `$TMP`; verified write and
  activation are reused. Cleanup checks invocation ownership/source and
  independent absence; unknown execution/lock state retains the object.
- Unified `execution` evidence separates preparation, protocol completion,
  bounded raw UTF-8 output, business-success uncertainty and cleanup.
  Execution POSTs never replay or follow redirects. New exit-3 codes:
  `EXECUTE_DISABLED`, `EXECUTION_FAILED`, `EXECUTION_INCOMPLETE` (26 total).
- Live DEV verified local ALPHA conversion, read-only
  `BAPI_CURRENCY_GETDECIMALS`, Class Run, Report List and syntax-error
  cleanup. All fixtures were removed with independent absence checks.
  Other Basis releases, GUI/ALV controls, Report parameters/variants,
  native RFC, server cancellation and automatic asynchronous recovery are
  not claimed.
- Added an installed-CLI execution smoke to native npm verification.
- Verified Linux/Windows native npm installation and both macOS 15
  architectures (Actions run 44876118369). The Windows desktop installer
  was not rebuilt; use npm or the portable ZIP for CLI 1.6.3.

## CLI 1.6.2 / plugin/docs 1.3.3 — 2026-11-04

Documentation-only plugin update; the CLI remains at 1.6.2.

- Added the community dynamic REST2RFC Gateway to `sap-integration-wiki` as
  an HTTP/JSON transport for registered RFC/BAPIs on supported ECC and
  S/4HANA On-Premise systems.
- Added routing, OData/JCo/SOAP selection guidance, configuration allowlist,
  JSON examples, explicit transaction modes, security and known limitations.
  Standard OData remains preferred when available; S/4HANA Cloud Public
  Edition is excluded. Project references use public GitHub URLs only.

## CLI 1.6.2 / plugin/docs 1.3.2 — 2026-10-31

Verified `write-source`. Real-system acceptance on one non-production
S/4HANA client with a dedicated probe object and transport; offline
regressions cover failures that cannot be safely produced live.


- `write-source` reliability: baseline read → diff/confirm → lock → in-lock
  baseline re-check → PUT → readback → `finally` unlock → optional activation
  with active-version readback. Binds target/client/user, object, TR,
  baseline and upload sha256 (canonical UTF-8/LF rule documented in
  references/adt_api.md). New `--dry-run`, `--expect-baseline-sha256`,
  `--expect-content-sha256`; `--yes` now requires an expected baseline and
  skips only the prompt. stdout is a JSON `write` result (was "Write
  complete.") with per-stage accepted/verified/failed/unknown status.
- Unlock errors are no longer swallowed; cleanup failures never mask the
  primary error. New codes `BASELINE_CHANGED`, `CONTENT_CHANGED`,
  `WRITE_INCOMPLETE` (exit 3) and `ACTIVATION_FAILED` (exit 1); closed set
  is now 23 codes. Error envelopes of write-source carry the stage `data`.
- `activate` parses `chkl:messages` failure bodies (E/A/X → `ACTIVATION_FAILED`).
- README: project positioning (governed delivery layer), design principles
  and roadmap; `sap-adt-cli` Skill docs updated for the verified write.

## CLI 1.6.1 / plugin/docs 1.3.1 — 2026-10-30

Combines Unit/Dump evidence diagnosis with opt-in experimental debugging.
Live debugger attachment remains unverified; offline verification does not
certify SAP debugger authorization or session affinity.

- Enriched ABAP Unit evidence with test classes/methods, alert kinds,
  details/stacks and explicit passed/failed/not-run/incomplete summaries.
  Added opt-in `--require-tests`; existing empty-run exit behavior remains.
- Added read-only `get-source` for returned repository/test include URIs
  and line windows, and `get-dump` for metadata and bounded diagnostic
  chapters. Unsupported detail, unknown layouts and truncation remain
  explicit evidence gaps; permissions/network failures are not hidden.
- Added evidence-based Unit/Dump Skill routing and a diagnosis report
  schema. No automatic edits, risk escalation, debugging or workflow engine.
- The same Python implementation is included in PyPI and all native npm
  runtime targets; install smokes check the new commands offline.
- Fixed redirected Windows CLI output to UTF-8 so non-English diagnostic
  evidence remains parseable JSON under legacy system code pages.
- Added opt-in `debug` primitives: bounded foreground HTTP session owner,
  private authenticated IPC, owned breakpoint, listen/attach, stack/variables,
  step/continue and non-terminating detach/cleanup. No persisted SAP cookies,
  native RFC dependency, automatic execution or ambiguous-control replay.
  Independent debug/PRD/confirmation gates apply to debugger control actions. Owner death
  is an explicit remote-state gap, not recoverable by a saved PID/cookie.
- Separated debugger consent into profile-only `allow_debug` (default false),
  `configure --allow-debug/--no-allow-debug` and `SAP_ALLOW_DEBUG` for complete
  env/dotenv connections with explicit `SAP_ENVIRONMENT`. No source/transport
  or global inheritance; existing write/TLS settings survive a debug-only
  configuration update. `status` reports the independent effective flag.
  Local refusal is `DEBUG_DISABLED` (exit 3), now in the closed 19-code
  registry; authorized reads and cleanup do not require re-enabling flags.
- Corrected debugger CSRF discovery content negotiation after a read-only
  live probe returned HTTP 406 for generic XML. The Atom service media type
  now obtains a real CSRF token; this does not verify debugger attachment.
- Organized root help into seven task-oriented groups, with registration-owned
  metadata, risk-first short descriptions and narrow/no-color rendering.
  Existing command paths, output formats and exit behavior are unchanged.
- Added an explicitly authorized Skill debugging route, separate from default
  Unit/Dump diagnosis. Live attachment remains unverified; offline synthetic
  regression does not certify SAP debugger permission or transport affinity.

## CLI 1.6.0 / plugin/docs 1.3.0 — 2026-10-29

- Added read-only ADT Feeds, per-part object history, version source/diffs,
  transport detail and transport object diffs. Real QAS checks covered
  diagnostics, history and modifiable/released transport comparisons;
  incomplete evidence remains explicit and partial comparisons exit 1.
- Added explicit, channel-aware `sap-adt update` with same-major stable
  selection, confirmation and final version verification. npm stages its
  package/runtime first; unsupported ownership gets original-channel
  guidance instead of replacement. Package-manager failures report the
  inspection-required state and scoped repair commands.
- Grouped root help into setup/maintenance followed by ADT commands.
- Fixed Windows manual proxy discovery for runtime installation and the
  whole npm update. Python checks now honor pip proxy configuration.
  Added bounded network/extraction/self-test stages, validation-before-
  replacement cleanup, recovery backups and redacted actionable errors.
- Added manually dispatched native macOS 15 Intel/Apple Silicon build,
  offline-test and isolated npm install gates. macOS remains experimental:
  no personal Mac, older macOS, Keychain, Gatekeeper/quarantine,
  signing/notarization or macOS live-SAP verification is claimed.
  Framework links are flattened into safe regular archive members.
- Updated skill workflows, examples, compatibility snapshots and
  cross-platform installation/recovery guidance.
- Fixed the Python `all` extra to resolve `sap-adt-cli` rather than the
  removed legacy `sap-adt` distribution.

## CLI 1.5.3 / plugin/docs 1.2.7 — 2026-10-29

- Added native Windows x64 runtime ZIP and desktop installer to the
  release alongside Linux. Windows builds run on the Windows host through
  WSL interop; npm no longer has a Linux-only runtime manifest.
- Fixed Windows `file://` artifact paths, including drive letters, UNC
  shares, spaces and Unicode. Installer regressions now run with native
  executable/ZIP fixtures on Windows as well as POSIX fixtures on Linux.
- Fixed desktop silent-install dialogs, made the PATH task optional
  (enabled by default), removed only installer-owned PATH entries on
  uninstall, and made a failed runtime self-test fail setup.
- Added isolated npm and Windows desktop smoke tools. Verified native npm
  install, desktop silent per-user install, same-version upgrade, launch,
  uninstall and synthetic configuration preservation. PATH cleanup is
  tested separately without modifying the host PATH.
- Reconciled English/Chinese READMEs, installation/build/release guides
  and generated skill snapshots. Graphical wizard clicks, actual PATH
  mutation, elevated installs and macOS runtimes remain unverified;
  the Windows installer is unsigned.

## CLI 1.5.2 / plugin/docs 1.2.6 — 2026-10-28

- Fixed `sap-adt install` hanging forever on proxied networks. The npm/npx
  wizard downloaded with Node core `https.get`, which ignores
  `HTTPS_PROXY`/`HTTP_PROXY` before Node 24 and had no timeout, so on a
  corporate network that requires a proxy it sat at "fetching …" with zero
  bytes. The wizard now resolves the proxy (`https_proxy`/`HTTPS_PROXY`,
  `npm_config_*`, `http_proxy`/`HTTP_PROXY`, honoring `NO_PROXY`) and
  tunnels through an HTTP proxy with `CONNECT`; TLS still verifies the real
  artifact host and every redirect hop keeps the allow-list check.
- Downloads report size and periodic progress and abort on a bounded
  timeout with an actionable message instead of hanging.
- Fixed `EXDEV: cross-device link not permitted` during install when
  `os.tmpdir()` is a different filesystem from the npm prefix (tmpfs `/tmp`
  on Linux/WSL): the staged tree is copied into place when `rename` cannot
  cross devices.
- Installer tests cover proxy/no-proxy resolution, refusal of non-`http`
  proxies without echoing credentials, fast failure against an unreachable
  or black-holed proxy, and the cross-device fallback (14 tests).
- Install docs gained a "Proxied / restricted networks" section with a
  manual fallback; plugin payload regenerated; marketplace digest updated.

## CLI 1.5.1 / plugin/docs 1.2.5 — 2026-10-28

- Fixed `get-type-group` on S/4HANA 2021 / Basis 7.56: the command requested
  `/sap/bc/adt/typegroups/groups/{name}/source/main` (404 on both DEV and
  QAS). It now uses `/sap/bc/adt/ddic/typegroups/{name}/source/main`;
  recorded as protocol fact 13 with a real fixture and regression tests.
- Fixed `get-package` double-encoding of `parent_name`: `$TMP` became
  `%2524TMP` and the server answered 200 with an empty body (surfaced as
  `PARSE_FAILED`). The raw package name is now passed through and encoded
  once; recorded as protocol fact 14.
- Removed `setup-opencode-abap-cli.bat`. The opencode-specific one-click
  installer no longer matched the supported agent set (Claude Code, Codex,
  WorkBuddy, other `SKILL.md` agents). Windows users install the CLI from
  PyPI and copy the skill folders into their agent's skill directory; the
  self-contained Windows installer (`packaging/windows/setup.iss`) remains
  implemented but not yet built or verified.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.2.4 — 2026-10-28

- Single-source licensing: removed the four per-skill LICENSE copies. The
  repository root LICENSE is authoritative and the build injects it into
  every published skill/plugin snapshot (verified after rebuild). README
  license links now point at the repository URL; transport-gate's snapshot
  license text standardizes to the repository line.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.2.3 — 2026-10-28

- Removed redundant per-skill `.gitignore` files: the root rules cover them;
  `reports/`, `review_package/` and `*.env.local` were added at the root.
- Moved the stale standalone transport-gate changelog to
  `docs/development/archive/sap-transport-gate/` and removed it from the
  README tree; `evals/` is now marked source-only.
- Added LICENSE files to the three skills that relied on the build-time root
  fallback, so a manually copied source skill folder is complete too.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.2.2 — 2026-10-28

- The old PyPI project `sap-adt` was removed after the rename; migration docs
  now say it is gone (not frozen) and that existing 1.4.x installs must be
  uninstalled before installing `sap-adt-cli`.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.2.1 — 2026-10-28

- Corrected the migration guidance: the old PyPI name is frozen at 1.4.2 and
  must be uninstalled before installing `sap-adt-cli`; the 1.5.0
  deprecation-stub approach was withdrawn because a cross-project
  `pip install -U sap-adt` deletes the shared package files.
- Plugin payload regenerated; marketplace digest updated.

## 1.5.0 — 2026-10-28

- **PyPI distribution renamed** from `sap-adt` to `sap-adt-cli`, matching the
  npm package. PyPI cannot rename projects; the old project was later removed
  from PyPI entirely. A cross-project `pip install -U sap-adt` is NOT safe: pip installs
  the new distribution before uninstalling the old one, and the old RECORD
  then deletes the shared `sap_adt` files and the `sap-adt` script. Migrate
  with `pip uninstall -y sap-adt` followed by
  `pip install "sap-adt-cli>=1.5.0,<2.0.0"`.
- Unchanged: the command is still `sap-adt`, the import package is `sap_adt`,
  configuration stays in `~/.sap-adt-cli`, and every command/output/safety
  contract is identical.
- Compatible range is now `>=1.5.0,<2.0.0`; install docs use
  `pip install "sap-adt-cli>=1.5.0,<2.0.0"` and `npm ... "sap-adt-cli@^1.5.0"`.

## Plugin/docs 1.2.0 — 2026-10-28

- Install guidance, compatibility snapshots and the migration notes reflect
  the PyPI rename; plugin payload regenerated and marketplace digest updated.

## 1.4.2 — 2026-10-28

- `sap-adt --help` now documents the credential resolution order (process
  env → `SAP_ADT_DOTENV` dotenv → profile + OS keystore), the all-or-nothing
  rule, and that no `.env` is read from the CWD or a skill folder. The old
  "SKILL-local .env" wording was stale.
- Removed the unused `SETUP_GUIDE` constant from the config module.
- No behavioral, output-contract or safety-gate changes.

## Plugin/docs 1.1.11 — 2026-10-28

- Added a "Credentials & precedence" section to the single-source install
  guide; it now reaches every skill through `references/setup.md`.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.10 — 2026-10-28

- Removed the skill-local `.env.example` templates: the CLI never reads a
  `.env` from a skill folder, so the files implied a workflow that no longer
  exists. The dotenv template now lives in the single-source install guide
  (`docs/installation/runtime-setup.md`) and reaches every skill through
  `references/setup.md`.
- Skill READMEs and connectivity guidance point at that template instead of
  `cp .env.example ...`; the build allowlist no longer ships `.env.example`.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.9 — 2026-10-28

- Installation guidance now resolves the newest release **inside the
  compatible range** instead of pinning one version:
  npm `"sap-adt-cli@^1.4.0"`, PyPI `"sap-adt>=1.4.0,<2.0.0"`, portable
  archive "newest 1.x". This removes the need to regenerate skill snapshots
  on every CLI patch release and keeps standalone skill copies valid; an
  unbounded `@latest` is still forbidden.
- `compatibility.json` now also declares `npm_range` and
  `pypi_requirement` next to `compatible_versions`.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.8 — 2026-10-28

- Install docs, READMEs and skill snapshots now pin CLI `1.4.1` (the
  transport-consolidation release); compatible range stays
  `>=1.4.0,<2.0.0`.
- Plugin payload regenerated; marketplace archive points at the 1.4.1
  release.

## 1.4.1 — 2026-10-28

- Transport collection now uses the shared ADT HTTP client and handlers
  (`sap_adt.adt.client` / `sap_adt.adt.handlers`); the duplicated
  `sap_adt/transport/client.py` and the duplicated source-endpoint helpers
  were removed. One implementation owns Basic Auth, CSRF, retries, redaction
  and the `sap-client` query parameter.
- The shared client gained explicit connection injection (`set_config`) and
  sends `sap-client` on every request, including the CSRF pre-flight.
- No command, output-contract, credential or safety-gate changes. Request
  construction is unchanged apart from the added `sap-client` parameter.
- Plugin/docs payload unchanged (still 1.1.7); local candidate built, not yet
  published.

## Plugin/docs 1.1.7 — 2026-10-28

- Clarified npm vs npx in all install docs: the npm package is
  `sap-adt-cli`, its bin (and therefore the CLI command) is `sap-adt`.
  `npm install -g sap-adt-cli` provides that command on PATH; npx does not,
  so npx users must prefix every call (`npx sap-adt-cli@1.4.0 <command>`).
- Updated runtime-setup (single source), npm guide, npm package README,
  root READMEs and the skill READMEs; skill snapshots regenerated.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.6 — 2026-10-28

- README audit against the post-refactor code: root READMEs now describe the
  installable CLI (npm/PyPI/portable), the src/sap_adt + tools/ + packaging/
  layout, the real test baseline (320 tests, local-only) and the updated
  docs index. Skill READMEs drop the removed requirements.txt/.env-scanning
  steps, document `sap-adt configure` / `SAP_ADT_DOTENV` and the transport
  `collect|ping` commands, and list the generated setup/compatibility
  snapshots in their structure trees.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.5 — 2026-10-28

- Moved development assets out of the skill folder: the four refactor/history
  documents now live in `docs/development/archive/sap-adt-cli/`, and the ADT
  test fixtures (sanitized captures + golden + synthetic + sanitizer) moved
  to `tests/fixtures/sap_adt_cli/` (local `raw/` captures stay git-ignored).
- `skills/sap-adt-cli/` now contains only SKILL.md, READMEs, references and
  the dotenv example. No distribution payload changes beyond the SKILL.md
  reference to the archive location.
- Tests, contract checker, CLAUDE.md and ignore rules updated for the new
  paths. Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.4 — 2026-10-28

- Removed the legacy skill-local script entry points
  (`skills/sap-adt-cli/scripts/sap_adt_cli.py`,
  `skills/sap-transport-gate/scripts/tr_collector.py`) and their
  `requirements.txt` files. Old-path invocations now fail — use `sap-adt`.
  No released artifact ever contained these shims, so no CLI version bump.
- `SKILL.md` now states the missing-CLI path explicitly: probe
  `sap-adt --version`; if absent, diagnose first, then guide the user —
  preferred `npx sap-adt-cli@1.4.0 install` when Node ≥ 18 exists, otherwise
  `pip install sap-adt==1.4.0` or the portable archive — and ask before
  running anything.
- Skill READMEs/references now document the `SAP_ADT_DOTENV` dotenv model
  (no skill-local `.env` scanning) and the `sap-adt transport collect`
  commands.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.3 — 2026-10-28

- All distribution channels are now live: npm `sap-adt-cli@1.4.0`, PyPI
  `sap-adt==1.4.0`, the GitHub Release `sap-adt-v1.4.0` (Linux portable
  runtime, plugin/skill zips, `SHA256SUMS`), and the marketplace `archive`
  source.
- Installation docs, README quick start and the releasing/agent guides now
  describe the published channels; the Windows installer and macOS runtime
  remain unbuilt and unverified.
- Plugin payload regenerated; marketplace digest updated.

## Plugin/docs 1.1.2 — 2026-10-28

- npm package is the unscoped **`sap-adt-cli`** (install:
  `npx sap-adt-cli@1.4.0 install`). No npm scope is needed, so any npm
  account can publish it. The CLI version is unchanged at 1.4.0.
- Supersedes the scoped name prepared in 1.1.1, which was never published
  to the registry.
- Skill snapshots and the plugin payload regenerated; marketplace archive
  points at the regenerated plugin zip.

## 1.4.0 — 2026-10-27

CLI distribution refactor (skill docs plugin version 1.1.0).

### Added
- `sap-adt` console entry point (`python -m sap_adt` equivalent); the Python
  implementation now lives in the installable `src/sap_adt` package.
- Self-contained runtime builds (PyInstaller onedir), portable archives and
  a Windows installer script (implemented, not yet verified on Windows).
- npm/npx channel `sap-adt-cli` with a custom
  `install` wizard (manifest-pinned SHA-256, atomic swap, self-test).
- `sap-adt transport collect|ping`; collection is read-only and uses the
  normal ADT profile/keystore resolution.
- Standalone skill snapshots (`dist/skills/`), docs-only plugin payload,
  per-skill `references/setup.md` + `runtime-compatibility.json` (generated)
  and conditional readiness guidance in SKILL.md.
- Release tooling: `build_manifest.py`, `check_release.py`, `SHA256SUMS`,
  candidate marketplace entry (never written to the live config).

### Changed
- Program name `sap-adt-cli` → `sap-adt` in help/version/messages.
- Skill-local `.env` requires an explicit `SAP_ADT_DOTENV` path; the legacy
  shims set it automatically.
- Tests import the `sap_adt` package; the cloud CI workflow was removed
  (verification is local — see CONTRIBUTING.md).

### Removed
- First-run `pip install` of dependencies from the CLI and collector.
- `tr_collector.py configure` forwarding (it wrote plaintext passwords);
  use `sap-adt configure`.

### Unchanged
- Commands/options, output contract `format_version=1`, 18 error codes and
  exit tiers, safety gates, config directory and keystore identifiers.

### Migration
See `docs/development/migration.md`. Roll back by checking out the previous
release; user configuration is untouched.

## Before 1.4.0

See git tags `v1.0.0`–`v1.1.1` and the skill revision history in
`docs/development/archive/sap-adt-cli/refactor-summary.md`.
