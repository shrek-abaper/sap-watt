# MCP stdio adapter (CLI 1.7.0+)

Check `sap-adt mcp --help` before use. The adapter is dependency-free and uses
newline-delimited JSON-RPC over stdin/stdout. It negotiates `2025-06-18`,
`2025-03-26` or `2024-11-05`; stdout is reserved for protocol messages.
Use CLI 1.7.1 or later for the Click compatibility fix.

```bash
sap-adt --profile dev mcp serve
sap-adt --format json mcp list-tools
```

For an MCP client, use the absolute CLI path and any supported root target
guards. Example shape (replace the executable path and do not put a password in
the client arguments):

```json
{
  "mcpServers": {
    "sap-watt-read": {
      "command": "/absolute/path/to/sap-adt",
      "args": ["--profile", "dev", "--expect-environment", "dev", "mcp", "serve"],
      "env": {"SAP_ADT_DOTENV": "/absolute/path/to/private/.env"}
    }
  }
}
```

The initial catalog contains only explicit read-only object, source, DDIC,
history, ATC catalog, feed/dump, transport-read and runtime-evidence commands.
Use `tools/list` as the authority for names and JSON input schemas. Tool names
are `sap_adt_` plus the command path with spaces/hyphens normalized to
underscores. `sap_adt_search_object`, `sap_adt_get_class` and
`sap_adt_get_transport` are examples.

Not exposed: source/transport writes, `apply-change-set`, activation, deletion,
release, execution/Unit/debug, configure/credentials/profile changes, updates,
SQL/data preview, delivery/diagnose file producers and commands requiring local
source-file buffers. This allowlist is a protocol surface, not a new permission
system. SAP authorizations, profile `allow_*` flags, production refusal,
package/namespace policy, target expectations and evidence-gap semantics all
remain in the existing CLI. Every call runs in-process through Click with
`--format json`; a failed SAP command returns MCP `isError:true` while retaining
the structured CLI error envelope and exit tier in `_meta.exit_code`.

MCP initialization and `tools/list` do not contact SAP. A successful handshake
does not prove SAP connectivity or authorization. Verify one bounded read such
as `search-object` before relying on a client setup. MCP does not make source,
dumps or business data safe to send to a hosted model; follow the organization's
data policy.
