"""Small MCP stdio adapter that reuses Click commands and their SAP gates."""
from __future__ import annotations

import json
import sys
from typing import Any

import click
from click.types import FloatParamType, IntParamType
from click.testing import CliRunner

from .. import errors
from ..version import get_version

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_MESSAGE_BYTES = 1024 * 1024

# Explicit allowlist: read-only commands only. Do not infer safety from a
# command name alone; local file producers and business-SQL readers stay out.
READ_COMMANDS = (
    "discovery", "repository-types", "system info",
    "search-object", "get-package", "get-transaction", "where-used",
    "inspect-element", "object-relations", "cds-dependencies",
    "api-release get", "api-release states",
    "activation inactive", "activation result", "activation graph",
    "get-class", "get-program", "get-interface", "get-include",
    "get-function-group", "get-function", "get-cds-view", "get-type-group",
    "get-table", "get-structure", "get-type-info", "get-definition",
    "get-text-elements", "get-rap", "get-source", "get-source-batch",
    "search-source", "goto-definition",
    "get-versions", "get-version-source", "diff-versions", "syntax-check",
    "formatter-settings", "list-feeds", "query-feed", "get-dump",
    "atc variants", "atc results", "atc worklist", "atc failure-log",
    "atc exemptions", "atc object", "atc variant-template",
    "list-transports", "get-transport", "transport analyze", "transport diff",
    "runtime sqlm", "runtime abap-traces", "runtime trace-requests",
    "runtime trace", "runtime st05", "runtime cross",
)

_ROOT_FLAGS = {
    "profile": "--profile", "keystore": "--keystore",
    "expect_target": "--expect-target", "expect_client": "--expect-client",
    "expect_environment": "--expect-environment",
}


class InvalidParams(ValueError):
    pass


def _json_type(param):
    if isinstance(param.type, click.Choice):
        return {"type": "string", "enum": [str(choice) for choice in param.type.choices]}
    if isinstance(param.type, click.IntRange):
        schema = {"type": "integer"}
        if param.type.min is not None:
            schema["minimum"] = param.type.min
        if param.type.max is not None:
            schema["maximum"] = param.type.max
        return schema
    if isinstance(param.type, IntParamType):
        return {"type": "integer"}
    if isinstance(param.type, FloatParamType):
        return {"type": "number"}
    return {"type": "string"}


def _parameter_schema(param):
    if isinstance(param, click.Option) and param.is_flag:
        schema = {"type": "boolean"}
    else:
        schema = _json_type(param)
    if param.multiple or param.nargs == -1:
        schema = {"type": "array", "items": schema, "minItems": 1}
    help_text = getattr(param, "help", None)
    if help_text:
        schema["description"] = help_text
    if param.default not in (None, False, ()) and not callable(param.default):
        try:
            json.dumps(param.default)
            schema["default"] = param.default
        except (TypeError, ValueError):
            pass
    return schema


def _resolve_command(cli, path):
    command = cli
    for part in path.split():
        if not isinstance(command, click.Group) or part not in command.commands:
            raise ValueError("MCP catalog references unknown command: " + path)
        command = command.commands[part]
    return command


def _tool_name(path):
    return "sap_adt_" + path.replace(" ", "_").replace("-", "_")


class MCPServer:
    def __init__(self, cli, root_options=None):
        self.cli = cli
        self.root_options = root_options or {}
        self.tools = {}
        for path in READ_COMMANDS:
            command = _resolve_command(cli, path)
            params = list(command.params)
            if any(isinstance(p, click.Argument) and p.nargs not in (1, None)
                   for p in params):
                raise ValueError("MCP catalog cannot represent variadic argument: " + path)
            properties = {}
            required = []
            for param in params:
                if param.name in ("fmt", "help"):
                    continue
                properties[param.name] = _parameter_schema(param)
                if param.required:
                    required.append(param.name)
            self.tools[_tool_name(path)] = {
                "path": path, "command": command, "params": {p.name: p for p in params},
                "definition": {
                    "name": _tool_name(path),
                    "description": (command.help or command.short_help or path).strip(),
                    "inputSchema": {"type": "object", "properties": properties,
                                    "required": required, "additionalProperties": False},
                    "annotations": {"title": path, "readOnlyHint": True,
                                    "destructiveHint": False, "idempotentHint": False,
                                    "openWorldHint": True},
                },
            }

    def _root_argv(self):
        argv = []
        for key, flag in _ROOT_FLAGS.items():
            value = self.root_options.get(key)
            if value:
                argv.extend([flag, str(value)])
        argv.extend(["--format", "json"])
        return argv

    def _argv_for(self, tool, arguments):
        arguments = arguments or {}
        if not isinstance(arguments, dict):
            raise InvalidParams("arguments must be an object")
        definition = tool["definition"]["inputSchema"]
        unknown = set(arguments) - set(definition["properties"])
        missing = set(definition["required"]) - set(arguments)
        if unknown:
            raise InvalidParams("unknown arguments: " + ", ".join(sorted(unknown)))
        if missing:
            raise InvalidParams("missing required arguments: " + ", ".join(sorted(missing)))
        options, positional = [], []
        for name, value in arguments.items():
            param = tool["params"][name]
            values = value if param.multiple else [value]
            if param.multiple and not isinstance(value, list):
                raise InvalidParams(name + " must be an array")
            if not param.multiple and isinstance(value, list):
                raise InvalidParams(name + " must be a scalar")
            for item in values:
                if isinstance(param, click.Argument):
                    positional.append(str(item))
                elif param.is_flag:
                    if item is True:
                        options.append(param.opts[0])
                    elif item is not False:
                        raise InvalidParams(name + " must be boolean")
                else:
                    if item is None:
                        continue
                    options.append(f"{param.opts[0]}={item}")
        path = tool["path"].split()
        return self._root_argv() + path + options + (["--"] + positional if positional else [])

    def call_tool(self, name, arguments):
        if name not in self.tools:
            raise InvalidParams("unknown MCP tool")
        tool = self.tools[name]
        argv = self._argv_for(tool, arguments)
        result = CliRunner().invoke(self.cli, argv, catch_exceptions=True)
        envelope = self._envelope(result)
        exit_code = int(result.exit_code or 0)
        is_error = exit_code != 0 or not envelope.get("ok", False)
        if not isinstance(envelope, dict):
            envelope = {
                "ok": False, "format_version": 1, "command": tool["path"],
                "error": {"code": errors.SERVER_ERROR,
                          "message": "CLI produced no JSON envelope",
                          "category": "operation"},
            }
            is_error = True
        text = json.dumps(envelope, ensure_ascii=False, sort_keys=True)
        return {
            "content": [{"type": "text", "text": text}],
            "structuredContent": envelope,
            "isError": is_error,
            "_meta": {"exit_code": exit_code, "command": tool["path"]},
        }

    @staticmethod
    def _envelope(result):
        streams = []
        for name in ("stdout", "stderr", "output"):
            try:
                value = getattr(result, name, None)
            except Exception:
                value = None
            if isinstance(value, str) and value:
                streams.append(value)
        for text in streams:
            try:
                value = json.loads(text)
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError:
                decoder = json.JSONDecoder()
                for index, char in enumerate(text):
                    if char != "{":
                        continue
                    try:
                        value, _ = decoder.raw_decode(text[index:])
                    except json.JSONDecodeError:
                        continue
                    if isinstance(value, dict) and "ok" in value:
                        return value
        return None

    @staticmethod
    def _error(request_id, code, message):
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": code, "message": message}}

    @staticmethod
    def _result(request_id, result):
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def handle(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "invalid JSON-RPC request")
        request_id = message.get("id")
        method = message.get("method")
        if not isinstance(method, str):
            return self._error(request_id, -32600, "invalid method")
        if "id" not in message:
            return None
        try:
            if method == "initialize":
                requested = (message.get("params") or {}).get("protocolVersion")
                version = requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
                return self._result(request_id, {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "sap-watt-adt", "version": get_version()},
                    "instructions": "Read-only SAP evidence through the existing Watt CLI. "
                                    "SAP authorization and profile policy remain enforced.",
                })
            if method == "ping":
                return self._result(request_id, {})
            if method == "tools/list":
                return self._result(request_id, {
                    "tools": [tool["definition"] for tool in self.tools.values()]})
            if method == "tools/call":
                params = message.get("params") or {}
                name = params.get("name")
                if not isinstance(name, str):
                    raise InvalidParams("tool name is required")
                return self._result(request_id, self.call_tool(name, params.get("arguments", {})))
            return self._error(request_id, -32601, "method not found")
        except InvalidParams as exc:
            return self._error(request_id, -32602, str(exc))

    def handle_raw(self, raw):
        try:
            message = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._error(None, -32700, "parse error")
        return self.handle(message)


def serve(server, stdin=None, stdout=None):
    """Serve newline-delimited JSON-RPC on stdio; stdout carries no logs."""
    input_stream = stdin or sys.stdin.buffer
    output_stream = stdout or sys.stdout.buffer
    while True:
        line = input_stream.readline(MAX_MESSAGE_BYTES + 1)
        if not line:
            break
        if len(line) > MAX_MESSAGE_BYTES:
            response = server._error(None, -32600, "message exceeds 1 MiB")
            if not line.endswith(b"\n"):
                while True:
                    rest = input_stream.readline(MAX_MESSAGE_BYTES + 1)
                    if not rest or rest.endswith(b"\n"):
                        break
        elif not line.strip():
            continue
        else:
            response = server.handle_raw(line)
        if response is not None:
            payload = (json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            output_stream.write(payload)
            output_stream.flush()
