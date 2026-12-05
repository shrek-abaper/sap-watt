"""MCP command group."""
import click


def register(shared):
    cli = shared.cli

    @cli.group("mcp", help_group=shared._SETUP_HELP, help_order=25,
               short_help="Expose read-only CLI evidence tools over MCP stdio.")
    def mcp_group():
        """Thin MCP adapter; every tool call reuses the existing CLI and gates."""

    @mcp_group.command("serve")
    def mcp_serve():
        """Run a newline-delimited JSON-RPC MCP server on stdin/stdout."""
        from sap_adt.mcp import server as mcp_server
        root = click.get_current_context().find_root().params
        server = mcp_server.MCPServer(cli, root_options=root)
        mcp_server.serve(server)

    @mcp_group.command("list-tools")
    def mcp_list_tools():
        """List the explicit read-only MCP tool names and command paths."""
        from sap_adt.mcp import server as mcp_server
        root = click.get_current_context().find_root().params
        server = mcp_server.MCPServer(cli, root_options=root)
        tools = [{"name": name, "command": tool["path"]}
                 for name, tool in sorted(server.tools.items())]
        shared._local_output(
            {"tools": tools, "count": len(tools)},
            "\n".join(f"{item['name']:<42} {item['command']}" for item in tools))
