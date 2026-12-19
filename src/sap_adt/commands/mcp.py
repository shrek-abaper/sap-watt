"""MCP command group."""
import click

from sap_adt import errors


def register(shared):
    cli = shared.cli

    def create_server():
        from sap_adt.mcp.server import MCPServer

        root = click.get_current_context().find_root().params
        try:
            return MCPServer(cli, root_options=root)
        except Exception:
            shared._emit_error(errors.decision(
                errors.SERVER_ERROR, "The local MCP tool catalog failed to initialize.",
                hint="Check the CLI installation and report this as a CLI error."))

    @cli.group("mcp", help_group=shared._SETUP_HELP, help_order=25,
               short_help="Expose read-only CLI evidence tools over MCP stdio.")
    def mcp_group():
        """Thin MCP adapter; every tool call reuses the existing CLI and gates."""

    @mcp_group.command("serve")
    def mcp_serve():
        """Run a newline-delimited JSON-RPC MCP server on stdin/stdout."""
        from sap_adt.mcp import server as mcp_server

        mcp_server.serve(create_server())

    @mcp_group.command("list-tools")
    def mcp_list_tools():
        """List the explicit read-only MCP tool names and command paths."""
        server = create_server()
        tools = [{"name": name, "command": tool["path"]}
                 for name, tool in sorted(server.tools.items())]
        shared._local_output(
            {"tools": tools, "count": len(tools)},
            "\n".join(f"{item['name']:<42} {item['command']}" for item in tools))
