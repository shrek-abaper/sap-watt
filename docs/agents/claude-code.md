# Claude Code

## Install the plugin

```
/plugin marketplace add shrek-abaper/sap-watt
/plugin install sap-watt-skills@sap-watt
```

The plugin distributes **skill documentation only** — no CLI core. It does
not install the CLI, and it never downloads or upgrades anything at session
start.

<a id="migrate-from-sap-engineering-skills"></a>

## Migrate from `sap-engineering`

In 1.4.3, the marketplace became `sap-watt`. Updating the old installation
does not migrate the ID. In `/plugin`, uninstall the old plugin at its original
scope: `sap-watt-skills@sap-engineering` (1.4.2) or
`sap-engineering-skills@sap-engineering` (1.4.1 and earlier). Remove the
`sap-engineering` marketplace, then follow the install commands above to
re-add the same GitHub source and install `sap-watt-skills@sap-watt`.

The four Skill IDs, CLI and local SAP configuration are unchanged. If you
are upgrading from 1.4.1 or earlier, update Skill references to the new
namespace, for example `/sap-watt-skills:sap-adt-cli`.

## CLI is a separate, explicit install

Plugin installed ≠ CLI installed. The skills perform a conditional readiness
check (see `skills/<name>/references/setup.md`):

- offline tasks (reviewing provided ABAP source, knowledge questions) run
  without any CLI probe;
- online tasks check `sap-adt --version`, compare against
  `references/runtime-compatibility.json`, and ask before installing or
  upgrading.

## Compatibility

- Plugin/docs: 1.4.3.
- CLI range: `>=1.5.0,<2.0.0`.
- The live marketplace entry uses the `archive` source
  (`sap-watt-skills-<ver>.zip` + SHA-256), which requires Claude Code
  ≥ 2.1.224 (verified against the official marketplace reference). Older
  clients cannot install this plugin until they upgrade.
