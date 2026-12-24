# Engineering steps

Commands below use `sap-watt`; use one compatible entry and a verified profile.
For create, mock preview, lint or build, check `fiori setup --check` first.
Exit 1 means not ready; report the Node/npm requirements from `data.hint`.
Ask the operator to run `fiori setup` or approve the first-use npm prompt.
Never supply consent on their behalf. `fiori setup --upgrade` reinstalls the
CLI-pinned bundle, not arbitrary newer packages. An absolute `WATT_FIORI_ENGINE`
is user-managed. `fiori doctor` locates executables only. Adapter absence must
not block service inspection or live preview.

## Generate and preview

```bash
sap-watt --profile dev fiori create --service /sap/opu/odata/sap/ZORDERS_SRV/ \
  --entity Orders --app-id demo.orders --ui5-version 1.96.1 --output ./orders
sap-watt fiori check --project ./orders
sap-watt fiori preview --mock --project ./orders --resources /trusted/ui5/resources
```

Replace sample values with inspected ones. Offline: use `--metadata FILE`
instead of a live service; an optional relative `--service` supplies the URI.
Preserve raw EDMX, add missing local display annotations and verify rendering,
filtering and navigation with synthetic rows. Only use trusted local resources.
For explicit SAP reads, `--profile dev fiori preview --live` replaces mock.
Keep the private loopback URL out of reports; stop after use. Live preview
only supports metadata and bounded declared collection GETs, not batch,
arbitrary filters, entity actions or updates. Never route around that limit.

## Delivery

1. Run `fiori impact --project DIR --field NAME` for static candidates, adding
   `--binding NAME --live` only for approved RAP checks. Dynamic references and
   other apps remain outside scope. Inspect matching sources before editing.
2. Run `fiori lint --project DIR`, review OP version conflicts, then `fiori
   build --project DIR` with no existing dist. `fiori list-apps --search PREFIX`
   lists BSP registrations, not deployment permissions. `fiori download
   --app NAME --output-file NEW.zip` is runtime-only. Prefer the Git source.
3. Compare `fiori diff --project DIR --app NAME`. Review additions, replacements
   and deletions. If a deployment is explicitly requested, use `fiori deploy
   --project DIR --app NAME --package PKG --transport TR --dry-run` first.
   Never enable capabilities on behalf of the user. A real operation requires
   independent Fiori deployment and transport permissions plus fresh interactive
   review. CLI 1.7.2 uses a DEV profile; 1.7.3+ also supports
   `SAP_ALLOW_FIORI_DEPLOY=1` with a complete environment connection and explicit
   `SAP_ENVIRONMENT=dev`, or a global fallback for explicitly marked DEV profiles without their
   own setting. Check the installed version and `configure --help`. No PRD,
   QAS, unattended mode, automatic retry or release.
4. Use `fiori verify --project DIR --app NAME` for byte comparison and
   `fiori impact --project DIR --app NAME --transport TR` to inspect membership.
   Compare backend dependencies and import order across separate TRs. Hand
   evidence to `sap-transport-gate` for release review. Missing or incomplete
   evidence cannot yield GO; LOW evidence means NO_GO.
