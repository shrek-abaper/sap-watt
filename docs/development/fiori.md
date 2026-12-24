# On-premise Fiori development (CLI 1.7.2+)

Use either `sap-watt` or `sap-adt` throughout. Online reads share the selected
profile and keystore. No BTP destination, second password store or MCP required.
Start with `--profile dev fiori capabilities`; a missing catalog is not evidence
that every service is missing. Check `fiori services --search NAME` or
`fiori services --binding BINDING`. Use an actual same-origin service root.

For generation and mock preview only, install the optional adapter from a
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
