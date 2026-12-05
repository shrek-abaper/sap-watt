"""Bounded read-only SQL Monitor, trace-state and Cross Trace evidence."""
from __future__ import annotations

import re
from urllib.parse import quote

from . import client, handlers
from .parsers.common import localname, parse_xml


def _flat(node):
    return {key.rsplit("}", 1)[-1]: value for key, value in node.attrib.items()}


def _value(node):
    record = _flat(node)
    for child in node:
        name = localname(child.tag)
        if len(child):
            record[name] = _value(child)
        else:
            record[name] = (child.text or "").strip()
    return record


def _get(path, *, accept, params=None, timeout=60):
    response = client.make_adt_request(
        handlers._base() + "/sap/bc/adt/" + path,
        params=params, extra_headers={"Accept": accept}, timeout=timeout,
        retry_csrf=False, allow_redirects=False)
    return response


def _result(data, object_type, name, raw, *, meta=None):
    return handlers.AdtResult(kind="scalar", data=data,
                              object=handlers._obj(object_type, name), raw=raw,
                              meta=meta)


def sqlm(source_name, object_type="PROG", *, max_markers=100):
    try:
        source_name = source_name.upper()
        if not re.fullmatch(r"[A-Za-z0-9_/*-]{1,128}", source_name):
            raise ValueError("source_name contains unsupported characters")
        if not re.fullmatch(r"[A-Za-z0-9_/]{1,30}", object_type):
            raise ValueError("object_type contains unsupported characters")
        response = _get("sqlm/data",
                        accept="application/vnd.sap.bc.adt.tools.sqlm.marker.v1+xml",
                        params={"object_type": object_type, "source_name": source_name},
                        timeout=120)
        root = parse_xml(response.content)
        markers = []
        total = 0
        for node in root.iter():
            if localname(node.tag) not in ("sqlmAggregateMarkers", "sqlmNonAggregateMarkers"):
                continue
            total += 1
            if len(markers) < max_markers:
                markers.append(_flat(node))
        gaps = []
        if total > len(markers):
            gaps.append(f"returned first {len(markers)} of {total} SQLM markers")
        data = {"source_name": source_name, "object_type": object_type,
                "markers": markers, "returned": len(markers),
                "total_markers": total, "evidence_gaps": gaps}
        return _result(data, "sqlm", source_name, response.text,
                       meta={"partial": bool(gaps), "row_count": len(markers)})
    except Exception as exc:
        return handlers._err(exc)


def abap_traces():
    try:
        response = _get("runtime/traces/abaptraces",
                        accept="application/atom+xml;type=feed")
        from .parsers import scalar
        data = scalar.parse(response.content)
        data["evidence_gaps"] = []
        return _result(data, "abap-traces", "requests", response.text,
                       meta={"row_count": len(data["entries"])})
    except Exception as exc:
        return handlers._err(exc)


def abap_trace_requests(user=None):
    try:
        params = {"user": user.upper()} if user else None
        response = _get("runtime/traces/abaptraces/requests",
                        accept="application/atom+xml;type=feed", params=params)
        from .parsers import scalar
        data = scalar.parse(response.content)
        data["user"] = user.upper() if user else None
        return _result(data, "abap-trace-requests", user or "current", response.text,
                       meta={"row_count": len(data["entries"])})
    except Exception as exc:
        return handlers._err(exc)


def trace_detail(trace_id, part="hitlist", *, with_system_events=False,
                 max_chars=100000):
    try:
        if not re.fullmatch(r"[A-Za-z0-9_.:,-]{1,128}", trace_id):
            raise ValueError("trace_id must be an opaque ABAP trace identifier")
        if part not in ("hitlist", "statements"):
            raise ValueError("part must be hitlist or statements")
        if not 1 <= max_chars <= 500000:
            raise ValueError("max_chars must be between 1 and 500000")
        accept = ("application/vnd.sap.adt.runtime.traces.abaptraces.aggcalltree+xml, "
                  "application/xml") if part == "statements" else "application/xml, application/*"
        params = {"withSystemEvents": "true"} if with_system_events and part == "hitlist" else None
        response = _get(f"runtime/traces/abaptraces/{quote(trace_id, safe='')}/{part}",
                        accept=accept, params=params, timeout=120)
        truncated = len(response.text) > max_chars
        data = {"trace_id": trace_id, "part": part,
                "xml": response.text[:max_chars], "truncated": truncated,
                "evidence_gaps": ["trace XML truncated at max_chars"] if truncated else []}
        return _result(data, "abap-trace", trace_id, response.text,
                       meta={"partial": truncated})
    except Exception as exc:
        return handlers._err(exc)


def st05(aspect):
    resources = {
        "directory": ("st05/trace/directory",
                      "application/vnd.sap.adt.perf.trace.directory.v1+xml"),
        "state": ("st05/trace/state",
                  "application/vnd.sap.adt.perf.trace.state.v1+xml"),
    }
    try:
        path, accept = resources[aspect]
        response = _get(path, accept=accept)
        root = parse_xml(response.content)
        if aspect == "directory":
            data = {"uri": next((e.text or "").strip() for e in root.iter()
                                if localname(e.tag) == "uri")}
        else:
            instances = [_value(e) for e in root
                         if localname(e.tag) == "traceStateInstance"]
            data = {"instances": instances, "returned": len(instances)}
        return _result(data, "st05", aspect, response.text)
    except Exception as exc:
        return handlers._err(exc)


def cross_trace(aspect):
    resources = {
        "traces": ("crosstrace/traces",
                   "application/vnd.sap.adt.crosstrace.traces.v1+xml"),
        "activations": ("crosstrace/activations",
                        "application/vnd.sap.adt.crosstrace.activations.v1+xml"),
        "components": ("crosstrace/components", "application/xml"),
        "request-types": ("crosstrace/request_types", "application/xml"),
    }
    try:
        path, accept = resources[aspect]
        response = _get(path, accept=accept)
        root = parse_xml(response.content)
        items = [_value(e) for e in root if localname(e.tag) not in ("totalItemCount",)]
        data = {"aspect": aspect, "items": items, "returned": len(items),
                "evidence_gaps": []}
        if aspect in ("traces", "activations"):
            data["catalog_scope"] = "list_only; detail endpoints are separate commands"
        return _result(data, "cross-trace", aspect, response.text,
                       meta={"row_count": len(items)})
    except Exception as exc:
        return handlers._err(exc)
