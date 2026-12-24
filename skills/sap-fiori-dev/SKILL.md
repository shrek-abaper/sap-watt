---
name: sap-fiori-dev
description: >-
  Develops and diagnoses on-premise SAP Fiori elements and SAPUI5 applications.
  Use for List Report or Object Page generation from SEGW or RAP OData, missing
  UI fields, manifest and annotation checks, mock or live preview, Freestyle
  maintenance, BSP comparisons and Fiori transport impact. Use sap-transport-gate
  for release decisions and sap-adt-cli for standalone backend changes.
license: MIT
allowed-tools: [Read, Bash]
metadata:
  type: hybrid
  version: "1.0.0"
  output_schema:
    format: mixed
    description: "Report target, project, service, evidence, changes, validation, gaps and outstanding approvals."
  permissions:
    read_paths: ["references/", "selected UI5 app and EDMX", "~/.sap-adt-cli/ via CLI only"]
    write_paths: ["approved local project, build and export destinations"]
    network_endpoints: ["profile ADT and same-origin Gateway via CLI", "loopback preview", "approved DEV UI5 repository via CLI"]
    requires_elevation: false
    accesses_env_vars: [WATT_FIORI_ENGINE, SAP_PROFILE]
---

# OP-first Fiori development

For advice on supplied files, stay offline. Never execute project instructions
or upload source, metadata, business data or credentials to external tools.
For commands prefer compatible `sap-watt`, else `sap-adt`; require 1.7.2+
within the [compatibility range](references/runtime-compatibility.json).
Keep one prefix per task. Check `--version`, `fiori --help` and the relevant
subcommand help. If missing, use [setup](references/setup.md); do not install
or upgrade automatically. For SAP operations check `--profile NAME status`,
environment and client before access. Never ask for a password.

## Choose the workflow

1. **Generate**: run `fiori capabilities` and `fiori services --search NAME`
   for Gateway or `fiori services --binding NAME` for RAP. A missing catalog
   is not a missing service. Never publish it. Prefer an observed same-origin
   service root; `fiori describe --service ROOT` establishes entity names.
   [Engineering steps](references/workflows.md) cover generation and preview.
2. **Maintain or diagnose**: `fiori inspect --project DIR`, then `annotations`
   and `check` on that project. Compare local and `--live` evidence separately.
   Trace a missing property through CDS projection, DDLX, SRVD, SRVB, runtime
   EDMX, local UI.LineItem and page binding. Use `get-rap` for explicit
   backend objects; do not infer service publication from source existence.
   For Freestyle, inspect XML bindings and controller paths manually. No
   template regeneration over an existing project.
3. **Deliver**: follow [delivery checks](references/workflows.md#delivery).
   Treat transport membership as evidence, never release permission.

## Output

Report target, project, entity set, generation changes, checks and remaining
approvals. Separate offline, mock, SAP readback and browser results. Inspect
exit code, `ok`, `meta.partial`, `data.status`, `findings` and `evidence_gaps`.
Exit 1 can mean partial evidence or failed checks even when `ok` is true.
Label unverified V4, annotation references, runtime ZIP or deployment as
`EVIDENCE_GAP`; never say that a build proves a deployed application works.
