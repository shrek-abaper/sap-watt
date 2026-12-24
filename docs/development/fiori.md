# On-premise Fiori development (CLI 1.7.2+)

Use either `sap-watt` or `sap-adt` (CLI 1.7.2+) throughout. Online reads share the selected
profile and keystore. No BTP destination, second password store or MCP required.
Start with `--profile dev fiori capabilities`; a missing catalog is not evidence
that every service is missing. Check `fiori services --search NAME` or
`fiori services --binding BINDING`. Use an actual same-origin service root.

## Optional engine

Only generation, mock preview, lint and build need the Node.js engine.
Install Node.js with npm first. The locked dependencies support Node.js
22.23.4+ on 22.x, 24.22.1+ on 24.x or 26.12.1+ on 26.x. Watt does not
install Node.js or change your PATH.

On first use, confirm the npm download in the terminal to continue the same
command. Declining or running non-interactively never triggers installation.
To prepare an environment explicitly (including CI):

```bash
sap-watt fiori setup --check  # no download; exit 1 if not ready
sap-watt fiori setup          # install if missing
sap-watt fiori setup --upgrade  # reinstall the version pinned by this CLI
```

Both CLI entries share `~/.sap-adt-cli/fiori/`. The adapter and lockfile ship
with the CLI. Setup runs `npm ci` with lifecycle scripts disabled in a staging
directory, without SAP credentials or project data. It needs npm registry
access or a populated cache. A changed bundle uses a separate directory;
`--upgrade` never selects unpinned packages. An explicit absolute
`WATT_FIORI_ENGINE` overrides managed installation. Unset it to let Watt
manage the engine. No checkout or environment variable is otherwise required.

## Generate and preview

```bash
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

Deployment is experimental and DEV-only. Enable the separate permission on a
DEV profile using `configure --profile NAME --allow-fiori-deploy`. A profile's
explicit `false` overrides the optional `--global-allow-fiori-deploy` fallback,
which applies only to profiles explicitly marked `environment: dev`.
With a complete environment connection, use `SAP_ALLOW_FIORI_DEPLOY=1` and
explicit `SAP_ENVIRONMENT=dev`; process values override the dotenv selected by
`SAP_ADT_DOTENV`. This mode never inherits profile or global flags. Check the
effective setting with `status`. Environment and global authorization require
CLI 1.7.3+; 1.7.2 supports profile authorization only.

Deployment also requires transport permission, an owned modifiable TR and
object policy compliance. Use `fiori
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
