# Credential configuration

Read this when `status` reports `CONFIG_MISSING`, when setting up a profile's
password, or when a user reports credential/keystore problems. See
`profiles.md` for multi-environment (profile) management.

## First-time setup

Run `status` first. On `CONFIG_MISSING`, guide the user through local
configuration. Ask only for missing non-secret settings:

1. SAP System URL — include port, e.g. `https://my-sap.example.com:8000`
2. SAP Username — dialog user, e.g. `DEVELOPER`
3. SAP Client — 3 digits, e.g. `100`

Save non-secret fields, then have the user enter the password in the local
hidden prompt. Never ask for it in chat or a question form.

```bash
sap-adt configure --profile dev \
  --url "https://my-sap-dev.example.com:8000" \
  --username "DEVELOPER" --client "100"
sap-adt credentials set dev        # hidden prompt
```

For non-interactive setup, use a locally injected `SAP_PASSWORD` rather
than putting a literal password in the command or shell history.

Verify with `status`. Flagged configure failures are JSON error envelopes
(`CONFIG_MISSING` for missing fields, exit 2; `BAD_REQUEST` for an invalid
profile name, exit 1).

## Where secrets live

- Connection profile (non-secret): `~/.sap-adt-cli/config.json` (mode 0600).
- Password: the operating-system keystore only, never plain config text.
  Old single-connection / plaintext configs migrate automatically to a
  profile named `default` with the password moved into the keystore.
- Backend priority: `env` (`SAP_ADT_<PROFILE>_PASSWORD`) → `keyring`
  (Credential Manager / Keychain / Secret Service) → `dpapi` (WSL2) →
  `pass` (GPG) → `file` (scrypt + Fernet fallback with a master passphrase).
- Stored passwords are **not machine-portable** (DPAPI / Keychain binding);
  re-run `credentials set <profile>` after moving machines.
- There is no export command; `-v/--verbose` output and tracebacks stay
  redacted. Global `--keystore <name>` forces a backend fail-closed.

## Credential commands

| Command | Purpose |
|---|---|
| `credentials status` | Stored/not-stored per profile; never prints the secret |
| `credentials doctor` | Active backend, file modes, entries — run first on credential issues |
| `credentials set PROFILE [--user U] [--password P]` | Store a password (hidden prompt preferred) |
| `credentials forget PROFILE` | Purge the password from all writable keystores |

## Environment / `.env` overrides

- Explicit dotenv file: fill `SAP_URL`, `SAP_USERNAME`, `SAP_PASSWORD`,
  `SAP_CLIENT` (template in `setup.md`, saved to a private path), then declare it with
  `SAP_ADT_DOTENV=/path/to/.env`. The CLI never scans the current directory
  or the skill folder; unset `SAP_ADT_DOTENV` to use profiles only.
- One-off env vars (nothing written): `SAP_URL=… SAP_USERNAME=… SAP_PASSWORD=…
  SAP_CLIENT=100 sap-adt status`.
- Precedence: process env vars → dotenv (SAP_ADT_DOTENV) → selected profile.
  When all four `SAP_*` are present they override profiles entirely;
  `SAP_PROFILE` only selects among profiles otherwise.
- Optional: `SAP_LANGUAGE`, `SAP_VERIFY_SSL=0`, `SAP_ALLOW_WRITE=1`,
  `SAP_ALLOW_TRANSPORT=1`, `SAP_ALLOW_DEBUG=1` (CLI 1.6.1+). Keep capability
  flags `0` unless the user explicitly authorizes that capability. Debug
  controls also require explicit `SAP_ENVIRONMENT=dev|qas`.

## Capability flags

`--allow-write` controls `write-source`/`activate`; `--allow-transport`
controls `create-transport`/`release-transport`. Both default to disabled;
prefer profile scope, with legacy global fallbacks only when the corresponding
profile flag is absent. `--allow-debug` independently enables debugger
setup/controls on one non-production profile and defaults to disabled.
It never inherits source/transport permissions or a global flag; those
permissions can remain false. Verify the active profile with `status`.
Enabling a flag never bypasses per-operation `[y/N]` confirmation.

Fiori BSP deployment additionally requires independent authorization and DEV.
CLI 1.7.2 supports the profile flag `--allow-fiori-deploy`. CLI 1.7.3+ supports
`--global-allow-fiori-deploy` as a global fallback for explicitly
marked DEV profiles and `SAP_ALLOW_FIORI_DEPLOY=1` on a complete env/dotenv connection
with explicit `SAP_ENVIRONMENT=dev`. A profile-level `false` overrides the
global fallback. Transport authorization and fresh interactive consent apply
to all modes.
Debug execution may change business data even though the CLI does not edit
source or variables. Existing session reads and cleanup do not need source
write permission or re-enabling debug permission.
