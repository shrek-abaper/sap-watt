# P1 Thin MCP Adapter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the existing deterministic SAP CLI to MCP clients over stdio without duplicating SAP access, authorization or JSON contracts.

**Architecture:** A dependency-free JSON-RPC 2.0 line server handles `initialize`, `ping`, `tools/list` and `tools/call`. Tool calls invoke the existing Click command in-process through `CliRunner`, forcing global JSON output and preserving every existing gate. The default catalog contains explicit read-only command paths; mutation tools are excluded from the first version rather than creating a second approval system.

**Tech Stack:** Python 3.10+, Click testing, JSON-RPC 2.0, MCP stdio framing, unittest.

**Spec:** `docs/superpowers/specs/2026-12-05-sap-watt-engineering-roadmap-design.md`

## Global Constraints

- No new SAP HTTP client, credential path or permission model.
- No `configure`, `credentials`, `profile`, `update`, `debug`, execution or source/transport mutation tools in the initial catalog.
- stdout is protocol-only; command output and diagnostics stay inside JSON-RPC results or stderr.
- Preserve `sap-watt`/`sap-adt` command parity and all closed error/exit contracts.
- Validate message size, request ID, tool name and arguments. Never execute shell commands.

---

### Task 1: Protocol and tool catalog

**Files:** create `src/sap_adt/mcp_server.py`, modify `src/sap_adt/cli.py`, create `tests/test_mcp_server.py`

- [ ] Test initialize protocol negotiation, notifications/initialized, ping, unknown method, malformed JSON and oversized messages.
- [ ] Generate tool schemas from explicit command paths and Click parameters; required arguments, choices, numeric ranges, booleans and repeatable options have deterministic JSON Schema.
- [ ] Register `mcp serve` and `mcp list-tools`; list output remains ordinary CLI JSON/text.

### Task 2: In-process execution and evidence parity

**Files:** `src/sap_adt/mcp_server.py`, `tests/test_mcp_server.py`

- [ ] Invoke the existing root Click group with `--format json`, explicit profile/target options and command arguments.
- [ ] Parse one JSON envelope from captured output; return `structuredContent`, JSON text content, `isError` and the original process exit tier semantics in `_meta`.
- [ ] Verify a mocked read command reaches the same handler and that configuration/error envelopes are not converted into successful MCP results.
- [ ] Verify stdout carries no non-protocol text and local writes such as `diagnose --output-file` are excluded unless separately reviewed.

### Task 3: Documentation and live verification

**Files:** `skills/sap-adt-cli/SKILL.md`, `skills/sap-adt-cli/references/mcp.md`, `README.md`, `CHANGELOG.md`, compatibility snapshots

- [ ] Document client launch command, supported protocol versions, read-only catalog, profile/env auth, error behavior and the fact that MCP does not grant SAP permissions.
- [ ] Run offline protocol tests and the full contract suite.
- [ ] Live `stg` handshake, tools/list and one bounded `search-object`/`system info` call through the stdio server; no mutation.
- [ ] Bump CLI 1.6.11 after P0 and verify dual Python entry points.
