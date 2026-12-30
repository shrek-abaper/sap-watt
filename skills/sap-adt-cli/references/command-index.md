# Watt and sap-adt commands

## Contents

- Command index
- Unit risk, coverage and evidence bundles
- Git mapping

## Command index

The extended discovery-audit reads, the added `get-definition` / `get-rap`
object types, `transport check` and `runtime workprocesses` require CLI
**1.6.9+**. The latter two also require `allow_execute` and the normal
hash-bound execution confirmation; their options and output shapes are not
part of older runtimes. Verify the selected entry with `sap-watt --version` or
`sap-adt --version` and check the relevant nested `--help` before use. Older
compatible runtimes keep their existing unrelated workflows; never upgrade
silently. On systems where a capability is disabled or its response schema is
unavailable, report an evidence gap rather than inventing data or retrying
state-changing methods.

Transport mutations `update-transport`, `remove-tr-object` and
`delete-transport` require CLI **1.6.8+**; verify the available entry's version
before using them and do not retry them through an older compatible CLI.

### Commands and result kinds

| Command | One-liner | kind |
|---|---|---|
| `status` | active profile, switches, config source (plain text) | — |
| `update [--check] [--major] [--yes]` | explicit CLI update; same-major stable by default; no SAP configuration needed; read updating.md before applying | — |
| `configure [--profile N]` | preview and confirm profile setup in the wizard; settings flags save non-interactively | — |
| `profile list\|use\|remove` | manage environments | — |
| `profile policy [NAME] [--package GLOB] [--namespace PREFIX] [--clear-packages\|--clear-namespaces\|--reset]` | view/replace/clear restrictions for a saved profile (CLI 1.7.0+); for an environment-only connection, use `status` to see effective policy | — |
| `mcp serve` | read-only MCP stdio JSON-RPC adapter (CLI 1.7.0+); root `--profile`/target guards apply; no SAP call during initialize | — |
| `mcp list-tools` | list explicit read-only MCP tool names and command paths (CLI 1.7.0+) | scalar |
| `credentials set\|forget\|status\|doctor [--coverage]` | keystore management; `doctor --coverage` = command/resource matrix for this system | — |
| `discovery` | ADT resources this system exposes (href/title/content-types) | capabilities |
| `system info [information\|components\|clients\|landscape]` | read one Atom system feed; no user enumeration | scalar |
| `activation inactive` | list objects with inactive versions | objects |
| `activation result` | `<RESULT_ID>`; read one opaque activation result and messages; no replay | scalar |
| `repository-types [--type ADT_TYPE] [--max-results N]` | read object-type labels, lengths and URI templates from the ADT type catalog | scalar |
| `inspect-element <OBJECT_NAME> --type T` | read repository element properties and nested metadata; pass the bare object name, not an ADT URI | scalar |
| `type-hierarchy --uri SOURCE_URI --file F [--line N] [--column N] [--super-types]` | calculate hierarchy at one source position from a local buffer; empty response is not proof of no relatives | scalar |
| `cds-dependencies <NAME> [--metrics] [--related]` | read CDS SQL dependencies/metrics or related extension folders; dynamic references are not proven absent | scalar |
| `object-relations network\|components <URI> --type T --name N [--context ENV\|WUL]` | run the read-only Relation Explorer calculation | scalar |
| `format-source --file F [--diff]` | SAP-formatted local buffer or unified diff; no lock/save/activation | source\|diff |
| `formatter-settings` | read Pretty Printer indentation/style settings | scalar |
| `activation graph` | `--object-name N --object-type T --log-name L`; read a DDIC activation graph from an existing activation log; missing logs are evidence gaps | scalar |
| `get-text-elements` | `program\|class\|function-group <NAME> [--max-chars N]`; read advertised text symbols/selections and other declared parts | scalar |
| `preview-data cds\|ddic <NAME> [--top N] [--parameter NAME=VALUE ...] [--metadata-only]` | bounded SELECT rows or column/parameter metadata; CDS parameters become escaped SQL literals; no arbitrary query/clauses | rows\|scalar |
| `runtime sqlm` | `<SOURCE> [--object-type PROG] [--max-markers N]`; SQL Monitor aggregate markers for one source | scalar |
| `runtime workprocesses [--max-elems N]` | read current work processes through typed `TH_WPINFO`; requires `allow_execute` and reviewed execution approval | execution |
| `runtime abap-traces` | list ABAP trace request entries | scalar |
| `runtime trace-requests [--user U]` | list ABAP trace requests; no trace creation | scalar |
| `runtime trace` | `<TRACE_ID> hitlist\|statements [--with-system-events] [--max-chars N]`; read existing trace detail; no trace start/stop | scalar |
| `runtime st05` | `directory\|state`; ST05 analysis link or instance trace states; no trace control | scalar |
| `runtime cross` | `traces\|activations\|components\|request-types`; Cross Trace lists/catalogs; no trace control | scalar |
| `unit cds-dependencies` | `<NAME> [--level N] [--with-associations] [--context-package P]`; CDS dependency/model evidence for DB test doubles | scalar |
| `unit test-double-data` | `<NAME>`; read CDS test-double definitions; no generated ABAP upload | scalar |
| `api-release get` | `<ADT_URI>`; read one API release-state document | scalar |
| `api-release states` | list advertised release states | scalar |
| `atc variants [--pattern P] [--max-items N]` | list ATC check variants | scalar |
| `atc results [--created-by U] [--age-max D] [--display-id ID]` | list/read historical ATC result summaries | scalar |
| `atc worklist` | `<WORKLIST_ID> [--include-exempted]`; read one ATC worklist; `run-atc` now returns `meta.worklist_id` | findings |
| `atc exemptions [--requested-by U] [--assessed-by U] [--state S] [--aggregates-only]` | read exemption view only; a backend error is not an empty exemption list; never apply/approve | scalar |
| `atc failure-log` | `<WORKLIST_ID> --display-id ID`; read ATC failure log evidence; empty shell is not proof of no failures | scalar |
| `atc object` | `variant\|check\|category\|exemption <NAME>`; read one named CHKV/CHKO/CHKC/CHKE XML object | scalar |
| `atc variant-template` | `<NAME>`; enumerate checks/categories through a variant form template | scalar |
| `run-class <NAME>` | explicitly approved IF_OO_ADT_CLASSRUN execution; --dry-run, hash-bound --yes, --timeout, --max-chars; no XML | execution |
| `run-report <NAME> [--variant V] [--parameters-file F]` | native default selections, or explicit temporary-Class SUBMIT wrapper with variant/RSPARAMS; classic List only, no GUI/ALV-control/Spool | execution |
| `run-abap --file FILE` | explicitly approved method-body snippet, local CALL FUNCTION/BAPI/method calls; temporary owned Class in $TMP; writes/activation/cleanup reported separately | execution |
| `get-function-signature <NAME> --group G` | observed active-source typed interface and hash; ambiguous/generic/reference types refused | scalar |
| `run-function <NAME> --group G --input-file F` | typed local CALL FUNCTION/BAPI via reviewed temporary Class; JSON result/SUBRC; no automatic COMMIT or business-success inference | execution |
| `list-feeds` | diagnostic feed catalog and FQL schemas | feeds |
| `query-feed <URI> [--query FQL] [--max-results N] [--page-uri URI]` | one advertised feed page; `$query`/`$top`; next_uri is explicit, never auto-fetch all | feeds |
| `get-dump <ID_OR_URI> [--max-chars N]` | runtime dump XML metadata + bounded diagnostic chapters; partial detail exits 1 with gaps/ST22 fallback | dumps |
| `get-source <URI> [--start-line N] [--end-line N]` | read a returned repository source/test include URI on the current profile; optional one-based line window | source |
| `get-source-batch [--uri URI] [--object TYPE:NAME] [--object-type T] [--part P] [--version working\|active]` | read up to 50 sources with per-object errors and 2/8 MiB item/total budgets; partial evidence exits 1 | scalar |
| `goto-definition <TYPE> <N> --line N --column N [--group G] [--part P] [--implementation]` | POST current source position to ADT navigation/target without saving; empty reference is found=false | scalar |
| `check-source <TYPE> <N> --file F [--part P] [--group G]` | check an unsaved candidate buffer; failed/unavailable is nonzero and preserves evidence; no mutation | findings |
| `create-object <TYPE> <N> --package P --description D [--group G] [--transport T] [--software-component C] [--transport-layer L] [--service-definition S] [--binding-protocol V2\|V4] [--binding-category 0\|1] [--dry-run] [--yes --expect-plan-sha256 H]` | explicit supported type; create once, revalidate absence/dependencies and read back metadata; no implicit source/activation/publication | scalar |
| `get-definition <domain\|data-element\|srvb\|table-type\|ddlx\|drul\|dtdc\|dteb\|db-procedure-proxy\|ktd> <N>` | XML definition in scalar envelope; only domain/data-element writes are supported | scalar |
| `write-definition <domain\|data-element> <N> --file F [--transport T] [--dry-run] [--yes --expect-plan-sha256 H]` | reviewed XML PUT under lock/readback/unlock; no implicit activation or existing DDIC storage conversion | scalar |
| `delete-object <TYPE> <N> [--group G] [--transport T] [--dry-run] [--yes --expect-plan-sha256 H]` | one customer object with independent absence readback; table/container/published-or-unknown SRVB deletion refused | scalar |
| `apply-change-set --file F [--dry-run] [--yes --expect-plan-sha256 H]` | bounded dependency DAG, package/namespace policy, sanitized JSONL audit, verified writes, combined activation/readback, final Unit/ATC gates; separate create/source phases, no rollback | scalar |
| `get-rap <cds\|bdef\|srvd\|srvb\|ddlx\|drul\|dtdc> <N>` | explicit CDS/RAP and related sources or binding metadata/service URLs/status; partial binding evidence exits 1 | source\|scalar |
| `odata-read <SERVICE_ROOT> [--entity-set E] [--top N] [--max-bytes N]` | same-origin runtime metadata or bounded entity GET; no actions, redirects, arbitrary query or next-page traversal | scalar\|rows |
| `fiori doctor` | locate Node/npm locally (Fiori group: 1.7.2+, JSON/text only) | scalar |
| `fiori setup` | [--check or --upgrade]: check locally, install or refresh the CLI-pinned Fiori engine with npm; no SAP access | scalar |
| `fiori inspect` | --project DIR: local manifest, data sources, entities and UI5 version | scalar |
| `fiori create` | --service ROOT or --metadata FILE, --app-id ID --entity SET --output NEW --ui5-version VERSION: generate List Report/Object Page | scalar |
| `fiori preview` | --project DIR --mock or --live --resources DIR: foreground loopback server; private readiness URL, stop with Ctrl+C | scalar |
| `fiori annotations` | --project DIR: declared local annotation targets, terms and paths | scalar |
| `fiori impact` | --project DIR [--field NAME] [--binding SRVB] [--app BSP --transport TR] [--live]: static candidates, optional binding and TR membership evidence; not a release gate | scalar |
| `fiori lint\|build` | --project DIR: isolated official UI5 tools; build requires absent dist | scalar |
| `fiori list-apps` | --search PREFIX --top N: bounded TADIR WAPA list | scalar |
| `fiori download` | --app BSP --output-file NEW.zip: runtime files only | scalar |
| `fiori diff\|verify` | --app BSP --project DIR: compare dist hashes; verify exits 1 on drift | scalar |
| `fiori deploy` | --app BSP --project DIR --package PKG --transport TR [--dry-run]: DEV only, independent deployment permission plus transport authorization, interactive confirmation | scalar |
| `fiori check` | --project DIR [--live]: check static bindings against local or selected SAP metadata; failed/partial exits 1 | scalar |
| `fiori capabilities` | component releases, UI5 version and V2/V4 catalog metadata; unknown is not unsupported | scalar |
| `fiori services [--search NAME] [--top N] [--binding NAME]` | one bounded Gateway page or an explicit RAP binding instead | scalar |
| `fiori describe` | --service ROOT or SAP namespace V2 name: declared EDMX contract | scalar |
| `fiori export` | --service ROOT --output-file NEW.zip: private metadata and contract package; no rows | scalar |
| `debug serve` | bounded foreground HTTP owner; --ttl/--idle seconds, per-action gate; ready/final JSONL | debug |
| `debug status` | private local owner state; all clients require --session HANDLE | debug |
| `debug breakpoint` | one owned external source breakpoint; --uri SOURCE --line N; fresh gate | debug |
| `debug listen` | one bounded same-user long poll; --timeout 1..30; timeout is not a hit; fresh gate | debug |
| `debug attach` | --debuggee from this owner's listener, exactly once; fresh gate | debug |
| `debug stack` | bounded attached stack read | debug |
| `debug vars` | explicit --id values or one --parent scope; --limit/--max-chars budgets | debug |
| `debug step` | one --action into/over/return; fresh gate; never automatic replay | debug |
| `debug continue` | resume execution; fresh gate; may modify business data | debug |
| `debug detach` | non-terminating detach and scoped cleanup; ends owner | debug |
| `debug cleanup` | independent scoped cleanup; --discard-local requires confirmation and leaves remote state unknown | debug |
| `get-versions <TYPE> <N> [--group G] [--max-results N]` | per-include version history; limit per part; partial history exits 1 | versions |
| `get-version-source <URI>` | opaque content_uri from get-versions; plain source default | source |
| `diff-versions <FROM_URI> <TO_URI> [--context N]` | local unified diff of two version contents; `--format text` for patch output | diff |
| `compare-object <TYPE> <N> --from-profile A --to-profile B [--part P] [--group G]` | strict named profiles, isolated sessions; active source/metadata hashes and diff; same origin/client refused, missing side is a gap, never an empty baseline | scalar |
| `git status` | --repo ROOT: porcelain state, rename paths, branch and HEAD; no SAP credentials required | scalar |
| `git map` | TR --repo ROOT --mapping-file FILE [--commit REF] [--verify-transport]; explicit object/file links, optional current SAP membership verification | scalar |
| `git export` | Same arguments plus --output-file NEW.zip; changed mapped ABAP/XML/JSON files and existing .abapgit.xml; delta evidence, not a certified importable abapGit repository | scalar |
| `git trace` | TR --repo R --mapping-file M [--commit REF] [--history-limit N] [--output-file NEW.json]; online current TR membership + local commit/file history in both directions; unmapped objects/uncommitted files remain explicit; no inferred commit/TR link or SAP serialization claim; gaps exit 1 | scalar |
| `delivery pack` | REQUIREMENT --transport TR (repeatable) --asset KIND=PATH (repeatable; KIND includes change-set) --target-fingerprint SHA --output-file NEW.zip; verifies nested hashes/target/TR/age, change-set plan hash/outcome/activation/gates, explicit missing evidence, no SAP calls or test replay | scalar |
| `get-transport <TRKORR>` | request/task metadata and deduplicated objects; read-only | records |
| `diagnose --output-file NEW.zip` | exactly one --dump-id ID or --message TEXT; optional --feed-uri/--query, --max-entries/--max-dumps/--max-chars; bounded dump/feed/termination-source evidence, literal candidate correlation only, gaps exit 1 | scalar |
| `get-object <TYPE> <N> [--max-nodes N]` | message-class, lock-object, enhancement-spot, badi (named BAdI spot and declared definitions), badi-implementation, enhancement-implementation, source-enhancement; enhancement-point lists lexical declarations in the named owner program | scalar |
| `transport check` | `<TRKORR>`; execute TR_READ_REQUEST + TR_CHECK_REQUEST with lockability disabled; requires `allow_execute` and hash-bound execution approval, never releases | execution |
| `transport diff` | request object diffs; missing baselines/unsupported objects/limits exit 1 with evidence gaps | diff |
| `transport analyze` | TRKORR, --max-objects 1..100, --depth 1..5, --max-nodes 1..500; request/tasks, bounded static reverse references, versioned explainable technical risk indicators, no release approval | scalar |
| `transport compare` | TRKORR --from-profile A --to-profile B [--max-objects N]; compare selected request object identities on two active systems, not exact released snapshots or import predictions | scalar |
| `get-program / -class / -function-group / -function --group / -include / -interface / -cds-view / -type-group` | read source; get-class accepts --part main/definitions/implementations/testclasses and main-only --abap-doc for short-text ABAP Doc enrichment | source |
| `get-table / get-structure <N>` | DDIC fields (DDL on S/4) | fields |
| `get-type-info <N>` | domain/data element with `resolved_as` | scalar |
| `get-transaction <CODE>` | package/application/facets | scalar |
| `search-source <TERM> [--object N] [--package P] [--object-type T] [--context-lines N] [--max-matches N]` | literal case-insensitive search over bounded fetched sources; exact objects or one direct package, never a whole-system index; gaps/truncation exit 1 | scalar |
| `search-object "<PATTERN>" [--max-results N]` | wildcard search (`*`) | objects |
| `get-package <N>` | package contents | objects |
| `where-used <TYPE> <N> [--group G] [--max-results N] [--depth 1..5] [--max-nodes N]` | static references; depth greater than 1 adds a bounded deduplicated graph, gaps exit 1; never proves dynamic impact completeness | objects |
| `syntax-check <TYPE> <N> [--group G]` | findings; hard errors exit 1, warnings exit 0 | findings |
| `run-unit-test [N...] [--type T] [--package P] [--transport T] [--recursive] [--max-objects N] [--risk-level harmless\|dangerous\|critical\|all] [--duration short\|medium\|long\|all] [--junit F] [--dry-run] [--expect-plan-sha256 H] [--yes] [--fail-on error\|warning\|info\|never] [--require-tests]` | repeatable risk/duration sets in one request per object; explicit names OR package OR TR/tasks; aggregate real method evidence/JUnit; no-tests is not passed | findings |
| `unit skeleton` | NAME --output-file F; local intentionally failing ABAP Unit template; no SAP writes or invented business assertions | scalar |
| `run-atc <N> [--type T] [--variant V] [--fail-on …]` | Static ATC checks (no gate); stable `check_id`/`message_id`, priority 1/2/3→error/warning/info; exempted findings auditable but never fail | findings |
| `quality-check <N>` | --type/--group/--variant, repeated --engine syntax\|atc\|abaplint, --fail-on error\|warning\|info, optional --output-file NEW.zip; SAP checks by default, supplied abaplint report/manifest opt in; incomplete engines never pass | findings |
| `run-sql "<SELECT>" [--max-rows N]` | Open SQL preview; SELECT only; `--max-rows` (rowNumber) is the hard cap and overrides SQL `UP TO N ROWS` — conflicts flagged in `meta.row_limit_conflict` | rows |
| `config-data read` | NAME [--kind table\|view] [--filter FIELD=VALUE] [--column FIELD] [--max-rows 1..1000] [--output-file NEW.json]; one active table or database/projection view, private snapshot; maintenance/help views refused | rows |
| `config-data compare` | NAME --from-profile A --to-profile B, same selection options plus repeated --key FIELD and --include-client; key-based schema/data comparison, DDIC CLNT normalized by default, partial/non-unique evidence never proves equality or absence | scalar |
| `list-transports [--user U] [--status D\|R]` | transport tree (read-only) | records |
| `write-source <TYPE> <N> --file F [--part P] [--create-part] [--check-before-write] [--group G] [--transport T] [--activate] [--dry-run] [--expect-baseline-sha256 H] [--expect-content-sha256 H] [--expect-plan-sha256 H] [--yes]` | baseline→diff/confirm→parent LOCK→baseline re-check→optional candidate check/include generation→PUT/readback→UNLOCK→optional parent activation/readback; non-main --yes also requires the plan hash | write |
| `activate <TYPE> <N> [--group G] [--yes]` | `?method=activate`; no lock/shared session needed, succeeds in a separate process (real-verified Basis 7.56) | gated |
| `create-transport --package P --description D --ref URI [--yes]` | CreateCorrectionRequest ASX (`DEVCLASS`+`REF` required, `$TMP`=local); real-verified Basis 7.56, 2026-09-17 | gated |
| `update-transport <TRKORR> [--description D] [--long-description-file F] [--owner U] [--target T] [--cts-project P] [--dry-run] [--yes]` | Request or Task; short/long description may change together; owner/target/CTS project are separate action groups and cannot be combined; target/CTS project are request-only; full current values are echoed for save and every change is read back; a PUT error is followed by one readback (all applied = verified with `meta.put_error`, none applied = the SAP rejection, partial/unknown = `WRITE_INCOMPLETE`); empty `--target`/`--cts-project` attempts local/clear and SAP validates | records |
| `remove-tr-object <TRKORR> --object PGMID:TYPE:NAME[:POSITION] (repeatable) [--dry-run] [--yes]` | Remove E071 object records, not repository objects; pass the **Task number** for entries under a task. Every entry is validated against the current GET and omitted positions are resolved; duplicates require `:POSITION`. Batch is non-atomic; readback reports `deleted`/`remaining`, partial or unknown outcome is `WRITE_INCOMPLETE` | records\|scalar |
| `delete-transport <TRKORR> [--dry-run] [--yes]` | Request or Task; CTS status/ownership/lock/reference checks may reject; DELETE then independent absence readback; unknown outcome is `WRITE_INCOMPLETE`, never an automatic retry | records\|scalar |
| `release-transport <TRKORR> [--dry-run] [--yes]` | release with TRSTATUS readback (2s poll, 120s); dry-run = preflight only | gated |
| `transport ping\|collect` | transport utilities (read-only): ping = ADT connectivity (plain text); collect = TR object list + sources into `review_package/` (manifest schema unchanged from tr_collector; `--legacy-config` explicitly opts into the old plaintext collector config — never implicit) | — |

## Unit risk, coverage and evidence bundles

> **Unit risk levels**: `dangerous`/`critical` tests execute ABAP that may
> modify business data — CLI 1.6.5+ requires independent `allow_execute`
> (not `allow_write`), a risk/object/data-change warning in `[y/N]`,
> and hard-refuses `environment=prd`. `--yes` requires the reviewed plan hash. Empty
> `runResult` → `ok:true, no_tests_found:true, total:0` (same for an
> alert-only defective test class, with warning findings).
> `ok` means the request was parsed, not that tests passed. Inspect
> `data.summary.status`; class setup failures can occur with zero methods.
> Partial evidence exits 1 even with `--fail-on never`. Default empty-run
> exit 0 remains compatible; `--require-tests` opts into exit 1.

Unit adds `--coverage-file F`, `--min-coverage 0..100` and `--bundle NEW.zip`.
The result includes `data.gate` and `data.coverage`; missing required coverage
fails closed. Coverage is NOT inferred from passing tests or ADT API coverage.
Supplied line coverage must contain `schema_version:1`, `target_fingerprint`
(from JSON status) and `files` entries with same-target source `uri`,
canonical `source_sha256`, `executable_lines` and `covered_lines` arrays.
Each file must belong to a selected Unit container and match current source.
Percentages and thresholds apply only to supplied files; the CLI does not
attest measurement authenticity or full-scope/native SAP instrumentation.
Bundle paths, supplied report hashes and thresholds bind the reviewed Unit plan.
Bundles contain a hash manifest, results, JUnit, coverage and gate; existing
files are never overwritten. Missing native coverage is explicit evidence,
not zero percent or a passing threshold.

Quality abaplint import requires both `--abaplint-report` (native CLI JSON
issue array) and `--abaplint-manifest`. The manifest declares `schema_version:1`,
`completed:true`, positive `files_checked`, `engine_version`, `source_file`,
`target_fingerprint`, the current canonical `source_sha256` and `object_uri`,
and `report_sha256` of UTF-8 `json.dumps(report, ensure_ascii=False, indent=2)`
plus LF. Issues must belong to that one source file. Bindings are verified,
but external measurement execution/authenticity is caller-supplied, not attested.
No abaplint download, install or arbitrary subprocess is performed.

## Git mapping

Git mapping JSON: `{"schema_version":1,"transport":"DEVK900001","objects":[{"pgmid":"R3TR","type":"CLAS","name":"ZCL_A","files":["src/zcl_a.clas.abap"]}]}`.
The map is caller-supplied, not inferred from names/history. Offline membership
is explicitly unverified (partial/exit 1). `--verify-transport` checks current
request/task membership using the selected SAP connection. Commit exports use
that commit's blobs/config; otherwise exports use working-tree bytes, not staged
blobs. Missing/deleted file content is a gap, never an empty source. No remote
abapGit endpoint is guessed or ordinary ADT source relabelled as its serialization.
