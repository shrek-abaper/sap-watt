# Multiple SAP environments (profiles)

Read this when working with more than one system (DEV/QAS/PRD) or when the
user names an environment. Credential storage details are in `credentials.md`.

Profiles store one connection (URL/username/client/language/SSL) per system
in `~/.sap-adt-cli/config.json`; the per-profile password lives in the
keystore. Capabilities are profile-scoped. Source/transport write and Fiori
deployment support legacy global fallbacks; debug and execution do not.

```bash
# Configure environments (each save activates that profile)
sap-adt configure --profile dev --url "https://sap-dev…" --username … --client 100
SAP_PASSWORD="…" sap-adt configure --profile prd --url "https://sap-prd…" --username … --client 200

profile list                 # all environments, * = active
profile use prd              # persistent switch
--profile dev <command>      # one-off override (global option, BEFORE the command)
SAP_PROFILE=qas <command>    # one-off override via env
profile remove qas           # delete (active profile is protected)
```

Profile selection order (highest first): `--profile` > `SAP_PROFILE` >
`active_profile` (`profile use`). With exactly one profile it is used even
when `active_profile` is unset.

## Per-profile environment and capability flags

`configure --profile NAME` opens the local setup wizard. With CLI 1.7.4+,
review the
environment (`dev|qas|prd`), connection, TLS, permissions, and source policy
before saving. The password preview shows only whether a password will be
set, updated, or kept. Saving requires confirmation and does not test the
SAP connection. Package and namespace limits are managed by `profile policy`;
the wizard does not change legacy global switches.

With CLI 1.7.4+, settings flags such as `--environment qas` or `--verify-ssl` save
non-interactively and preserve unspecified profile settings.

`configure --profile NAME --allow-fiori-deploy` is a separate, default-off
DEV-only permission (1.7.2+). Never enable it automatically. BSP deployment
also needs transport authorization and a new interactive confirmation. A
legacy global deployment fallback applies only to explicitly marked DEV
profiles without their own setting.

Each profile section carries `environment` (`dev|qas|prd`) and its own
capability settings. `configure --environment N` and
`configure --allow-write/--allow-transport` write the **profile section**
(the preferred scope). `configure --global-allow-write/--global-allow-transport`
writes the legacy top-level fallback, used only when the profile does not
declare that individual flag. Effective write/transport resolution: `environment=prd` → always refused;
else profile value if declared; else legacy global.

- Environment defaults to an inference from the profile name (`prd`/`prod`
  anywhere → `prd`, loose substring match by design; `qas`/`qa` → `qas`).
  Override with `--environment`. `status` shows the resolved value and source.
- A prd profile hard-refuses write, transport, ABAP execution, deployment and debugger
  setup/controls regardless of
  any flag; the env-var path requires explicit `SAP_ENVIRONMENT` to write.
- Debug permission (CLI 1.6.1+) defaults to false, independently of writes.
  `configure --profile qas --allow-debug` updates an existing profile while
  preserving unspecified write/TLS settings; `--no-allow-debug` disables it.
  It has no global fallback. Complete env/dotenv connections instead use
  `SAP_ALLOW_DEBUG=true` and explicit `SAP_ENVIRONMENT=dev|qas`. Debugging can
  pause execution or let application code write business data even when
  source writes are disabled. Keep per-action approval and scoped cleanup.

## Package and namespace policy (CLI 1.7.0+)

Use `profile policy` to restrict generic source mutations independently of the
write flag. Package values are case-insensitive glob patterns such as `ZDEV*`
or `$TMP`; namespace values are case-insensitive object-name prefixes such as
`ZCL_` or `/ACME/`. When both dimensions are configured, both must match.

```bash
sap-adt profile policy qas --package 'ZDEV*' --package '$TMP' --namespace ZCL_
sap-adt profile policy qas --clear-packages   # null = unrestricted
sap-adt profile policy qas --reset            # clear both dimensions
```

No change flags displays the current values. `null`/absent means unrestricted;
an explicitly stored `[]` denies every object in that dimension. Package
attribution is read from ADT object properties and must be confirmed when a
package allow-list is active. A denied create, source write, definition update,
deletion, activation or change-set operation exits 3 with `WRITE_DISABLED`
before that mutation. Execution-owned temporary `$TMP` Classes and debugger
controls remain governed by their separate permissions, not this source policy.

Complete environment/dotenv connections can set
`SAP_ALLOWED_PACKAGES=ZDEV*,$TMP` and `SAP_ALLOWED_NAMESPACES=ZCL_,ZIF_` as
comma-separated values. Process environment overrides dotenv and profiles as
usual. `status` prints the effective non-secret policy.
`profile policy` manages a saved profile, not an environment-only connection.
If there is no saved profile to inspect, skip that command and use `status`.

## Agent rules

- When the user names an environment ("在 QAS 看一下 / check in PRD"), run
  `profile list` if unsure, then `profile use NAME` for a whole session in one
  system or prefix individual commands with `--profile NAME`.
- State the target profile before/after writes or debugger controls; do not
  infer authorization from a flag set on another profile or for another capability.
  When unsure, run `status` and read the `Profile:` line.
- Editing a profile with the wizard and leaving the password blank keeps the
  previously stored password.
- `.env` / the four `SAP_*` environment variables override profiles
  completely; if `status` shows `Config source: … environment …`, profile
  switching has no effect until the override is removed.
