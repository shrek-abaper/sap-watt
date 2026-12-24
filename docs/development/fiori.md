# On-premise Fiori development (CLI 1.7.2+)

Use either `sap-watt` or `sap-adt` (CLI 1.7.2+) throughout. Online reads share the selected
profile and keystore. No BTP destination, second password store or MCP required.
Start with `--profile dev fiori capabilities`; a missing catalog is not evidence
that every service is missing. Check `fiori services --search NAME` or
`fiori services --binding BINDING`. Use an actual same-origin service root.

For generation, mock preview, lint and build, install the optional adapter from a
trusted checkout of the matching release (Node 22.13+):

```bash
npm ci --prefix packaging/npm/fiori-engine --ignore-scripts --no-audit
export WATT_FIORI_ENGINE="$PWD/packaging/npm/fiori-engine"
sap-watt --profile dev fiori create --service /sap/opu/odata/sap/ZORDER_SRV/ \
  --entity Orders --app-id demo.orders --ui5-version 1.96.1 --output ./orders
sap-watt fiori inspect --project ./orders
sap-watt fiori preview --project ./orders --mock --resources /path/to/sapui5/resources
```

Use the actual target release and a trusted matching local UI5 resources
directory containing `sap-ui-core.js`. Without resources only the local
static files and synthetic OData endpoints are served. Stop with Ctrl+C.
Preview only trusted projects, never a directory containing secrets. The
adapter receives EDMX and project parameters, not SAP login details. Keep
generated metadata private. Use `--metadata FILE` for offline generation;
specify a relative `--service` root to avoid the local placeholder. The export
ZIP contains `metadata.xml`, `contract.json` and a hash manifest. Never
overwrite an existing project. UI annotations and external references may
need further authoring; a generated project is not evidence of a working app.

## Read-only integration

`fiori annotations --project DIR` inspects local terms. `fiori check --project DIR`
checks the main model against its local EDMX; add `--live` for the selected
profile. Static declarations only: indirect paths, missing sources and
unresolved targets are evidence gaps, not a successful runtime check.

For trusted apps only, replace `--mock` with `--live` to grant that page
read access to its bound entity sets. Keep the single-session loopback URL
private. Only metadata and bounded collection GETs are served; no batch,
actions, key navigation, arbitrary filters, redirects or writes. The preview
overrides the in-memory manifest to use direct requests. No SAP credentials
or response headers are forwarded. Stop the server before switching profiles.

## BSP delivery

Run `fiori lint --project DIR` and `fiori build --project DIR` against a
trusted application. The fixed build excludes test/localService and does not
execute project npm scripts or custom builders. Review modern UI5 linter
findings against the OP release; do not silently upgrade a legacy manifest.
Move an existing dist aside yourself. Review all runtime files before upload.

`fiori list-apps --search Z` reads TADIR registrations; `fiori download --app
ZAPP --output-file new.zip` needs the Gateway repository service with runtime
ZIP support. These are deployed artifacts, not development sources. Use
`fiori diff` or `fiori verify` with `--app ZAPP --project DIR`. A server without
runtime download cannot establish equality; never infer an empty repository.

Deployment is experimental. Only an operator may enable `--allow-fiori-deploy`
on an explicitly selected DEV profile via `configure`. Also requires transport
permission, an owned modifiable TR and object policy compliance. Use `fiori
deploy --app ZAPP --project DIR --package ZPKG --transport TR --dry-run`
before a separately authorized interactive invocation. No unattended approval,
retry, service activation, TR release or automatic rollback. Unknown outcome:
stop and inspect the BSP and TR manually.

## Full-stack evidence

`fiori impact --project DIR --field Property` gives bounded static file/line
candidates, not a complete dependency graph. `--binding NAME` checks an
explicit RAP binding's service root; `--live` compares against runtime EDMX.
`--transport TR --app BSP` collects request and task membership for WAPA
and, if supplied, SRVB and matched SRVD. Other DDLS, DDLX and BDEF objects
are candidates only. A missing match is a gap, not proof of absence from
all transports. Pass the evidence to the separate transport gate; this
command never authorizes release or claims to inspect dynamic bindings.
