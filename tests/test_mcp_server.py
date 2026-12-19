"""Dependency-free MCP stdio adapter over the existing Click command tree."""
import json
import unittest
from unittest.mock import patch

from click.testing import CliRunner

from test_sap_adt_cli_config import load_cli_module


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.cli, _ = load_cli_module()
        from sap_adt.mcp import server as mcp_server
        self.mcp = mcp_server
        self.server = mcp_server.MCPServer(self.cli.cli, root_options={})

    def call(self, method, params=None, request_id=1):
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        return self.server.handle(message)

    def test_initialize_negotiates_supported_version_and_reports_tools(self):
        response = self.call("initialize", {"protocolVersion": "2025-03-26"})
        result = response["result"]
        self.assertEqual(result["protocolVersion"], "2025-03-26")
        self.assertFalse(result["capabilities"]["tools"]["listChanged"])
        self.assertEqual(result["serverInfo"]["name"], "sap-watt-adt")
        self.assertEqual(self.call("ping")["result"], {})

    def test_every_catalog_tool_has_strict_object_schema_and_read_annotations(self):
        response = self.call("tools/list")
        tools = response["result"]["tools"]
        names = {tool["name"] for tool in tools}
        self.assertIn("sap_adt_search_object", names)
        self.assertIn("sap_adt_get_class", names)
        self.assertGreaterEqual(len(tools), 20)
        for tool in tools:
            schema = tool["inputSchema"]
            self.assertEqual(schema["type"], "object")
            self.assertFalse(schema["additionalProperties"])
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["annotations"]["destructiveHint"])
        excluded = {
            "sap_adt_write_source", "sap_adt_create_object", "sap_adt_activate",
            "sap_adt_apply_change_set", "sap_adt_release_transport", "sap_adt_run_abap",
            "sap_adt_run_unit_test", "sap_adt_debug_breakpoint", "sap_adt_configure",
            "sap_adt_credentials_set", "sap_adt_diagnose", "sap_adt_run_sql",
            "sap_adt_type_hierarchy",
        }
        self.assertFalse(names & excluded, names & excluded)

    def test_tools_call_reuses_cli_json_envelope_and_handler(self):
        objects = {"objects": [{"name": "ZCL_TEST", "type": "CLAS"}]}
        with patch.object(self.cli.handlers, "search_object",
                          return_value=self.cli.handlers.AdtResult(kind="objects", data=objects)) as search:
            response = self.call("tools/call", {
                "name": "sap_adt_search_object",
                "arguments": {"query": "ZCL_TEST", "max_results": 5},
            })
        result = response["result"]
        self.assertFalse(result["isError"])
        envelope = result["structuredContent"]
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["command"], "search-object")
        self.assertEqual(envelope["data"], objects)
        search.assert_called_once_with("ZCL_TEST", 5)
        self.assertEqual(json.loads(result["content"][0]["text"])["data"], objects)

    def test_sap_error_envelope_remains_a_tool_error_with_structured_evidence(self):
        failure = self.cli.handlers.AdtResult(
            is_error=True, error_code="OBJECT_NOT_FOUND", text="missing object")
        with patch.object(self.cli.handlers, "get_class", return_value=failure):
            response = self.call("tools/call", {
                "name": "sap_adt_get_class", "arguments": {"class_name": "ZCL_MISSING"}})
        result = response["result"]
        self.assertTrue(result["isError"])
        self.assertFalse(result["structuredContent"]["ok"])
        self.assertEqual(result["structuredContent"]["error"]["code"], "OBJECT_NOT_FOUND")
        self.assertEqual(result["_meta"]["exit_code"], 4)

    def test_unknown_tool_arguments_and_methods_are_protocol_errors(self):
        unknown_tool = self.call("tools/call", {"name": "sap_adt_release_transport", "arguments": {}})
        self.assertEqual(unknown_tool["error"]["code"], -32602)
        bad_args = self.call("tools/call", {
            "name": "sap_adt_search_object", "arguments": {"unknown": "value"}})
        self.assertEqual(bad_args["error"]["code"], -32602)
        unknown_method = self.call("not/a/method")
        self.assertEqual(unknown_method["error"]["code"], -32601)

    def test_notifications_and_invalid_json_have_no_response_or_parse_error(self):
        self.assertIsNone(self.server.handle({
            "jsonrpc": "2.0", "method": "notifications/initialized"}))
        response = self.server.handle_raw(b"{not json")
        self.assertEqual(response["error"]["code"], -32700)

    def test_catalog_initialization_failure_is_local_and_keeps_stdout_clean(self):
        for command in ("list-tools", "serve"):
            with self.subTest(command=command), patch.object(
                self.mcp, "MCPServer", side_effect=AttributeError("implementation detail")
            ):
                result = CliRunner().invoke(self.cli.cli, ["--format", "json", "mcp", command])
                self.assertEqual(result.exit_code, 1)
                if result.stderr_bytes is not None:
                    self.assertEqual(result.stdout, "")
                error = json.loads(result.output)["error"]
                self.assertEqual(error["code"], "SERVER_ERROR")
                self.assertIn("local MCP", error["message"])


if __name__ == "__main__":
    unittest.main()
