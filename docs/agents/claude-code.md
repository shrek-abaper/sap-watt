# Claude Code

## Install the plugin

```
/plugin marketplace add shrek-abaper/sap-watt
/plugin install sap-watt-skills@sap-engineering
```

The plugin distributes **skill documentation only** — no CLI core. It does
not install the CLI, and it never downloads or upgrades anything at session
start.

## Migrate from `sap-engineering-skills`

In 1.4.2, the plugin ID changed; the marketplace and the four Skill IDs did not.
An update of the old plugin does not migrate it. Refresh the `sap-engineering`
marketplace in `/plugin`, install `sap-watt-skills@sap-engineering`, then
uninstall `sap-engineering-skills@sap-engineering` at the scope where it was
installed. Update namespaced references such as `/sap-watt-skills:sap-adt-cli`.
The CLI and local SAP configuration are unchanged.

## CLI is a separate, explicit install

Plugin installed ≠ CLI installed. The skills perform a conditional readiness
check (see `skills/<name>/references/setup.md`):

- offline tasks (reviewing provided ABAP source, knowledge questions) run
  without any CLI probe;
- online tasks check `sap-adt --version`, compare against
  `references/runtime-compatibility.json`, and ask before installing or
  upgrading.

## Compatibility

- Plugin/docs: 1.4.2.
- CLI range: `>=1.5.0,<2.0.0`.
- The live marketplace entry uses the `archive` source
  (`sap-watt-skills-<ver>.zip` + SHA-256), which requires Claude Code
  ≥ 2.1.224 (verified against the official marketplace reference). Older
  clients cannot install this plugin until they upgrade.
