"""Bounded source understanding primitives; no whole-system index claims."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET

from . import handlers
from .source_parts import source_path

MAX_OBJECTS = 20
MAX_BATCH = 50
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_BATCH_BYTES = 8 * 1024 * 1024
MAX_MATCHES = 200


def _version_value(version):
    if version not in (None, "working", "active"):
        raise ValueError("version must be working or active")
    return "active" if version == "active" else None


def _source_digest(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _read_object(uri, *, part="main", version=None):
    result = handlers.read_source_main(uri, part=part, version=_version_value(version))
    if result.is_error:
        return result, None
    source = result.text or ""
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        return handlers.AdtResult(is_error=True, error_code="SOURCE_TOO_LARGE",
                                  text="source exceeds 2 MiB"), None
    return result, source


def _gap(target, result, code="OBJECT_READ_FAILED"):
    return {"code": code, "target": target,
            "error_code": result.error_code or "SOURCE_READ_FAILED"}


def search_source(term, *, object_names=(), object_type="class", group=None,
                  package=None, version="working", context_lines=2,
                  max_objects=MAX_OBJECTS, max_matches=100):
    if not isinstance(term, str) or not term.strip() or len(term) > 200:
        raise ValueError("search term must contain 1..200 characters")
    if not 0 <= context_lines <= 5:
        raise ValueError("context_lines must be between 0 and 5")
    if not 1 <= max_objects <= MAX_OBJECTS or not 1 <= max_matches <= MAX_MATCHES:
        raise ValueError("object/match limits are outside their bounded ranges")
    if object_names and package:
        raise ValueError("choose explicit objects or one package, not both")
    if len(object_names) > max_objects:
        raise ValueError("at most 20 explicit objects are allowed")

    selected = []
    gaps = []
    if package:
        package_result = handlers.get_package(package.upper())
        if package_result.is_error:
            return package_result
        allowed_types = {
            "class": {"CLAS"}, "program": {"PROG/P", "PROG"},
            "interface": {"INTF/OI", "INTF"},
        }
        wanted = allowed_types.get(object_type)
        if wanted is None:
            raise ValueError("package search supports class, program or interface")
        for entry in package_result.data.get("objects", []):
            adt_type = (entry.get("type") or "").upper()
            if adt_type not in wanted:
                continue
            selected.append({"name": entry.get("name"), "type": object_type,
                             "uri": entry.get("uri"), "group": None})
        if len(selected) > max_objects:
            selected = selected[:max_objects]
            gaps.append({"code": "PACKAGE_OBJECT_LIMIT", "max_objects": max_objects})
    else:
        if not object_names:
            raise ValueError("specify --object or --package")
        for raw_name in object_names:
            name = raw_name.upper()
            if not re.fullmatch(r"[A-Za-z0-9_/$.\-]{1,120}", name) or "*" in name:
                raise ValueError("object selection requires exact names, not broad wildcards")
            uri = handlers.get_object_uri(object_type, name, group=group).lower()
            selected.append({"name": name, "type": object_type, "uri": uri, "group": group})

    matches, objects, truncated = [], [], False
    needle = term.casefold()
    for item in selected:
        uri = item["uri"]
        result, source = _read_object(uri, version=version)
        if result.is_error:
            gaps.append(_gap(item["name"], result))
            continue
        lines = source.splitlines()
        objects.append({"name": item["name"], "type": item["type"], "uri": uri,
                        "line_count": len(lines), "sha256": _source_digest(source),
                        "version": version or "working"})
        for index, line in enumerate(lines):
            column = line.casefold().find(needle)
            if column < 0:
                continue
            if len(matches) >= max_matches:
                truncated = True
                break
            lo, hi = max(0, index - context_lines), min(len(lines), index + context_lines + 1)
            matches.append({
                "object": {"name": item["name"], "type": item["type"], "uri": uri},
                "line": index + 1, "column": column,
                "text": line[:1000],
                "context": [{"line": n + 1, "text": lines[n][:1000]}
                            for n in range(lo, hi)],
            })
        if truncated:
            break
    data = {"query": term, "mode": "literal_case_insensitive", "version": version,
            "scope": {"package": package.upper() if package else None,
                      "object_type": object_type, "selected": len(selected)},
            "objects": objects, "matches": matches, "truncated": truncated,
            "evidence_gaps": gaps,
            "limitations": ["local search over bounded current sources; not SAP full-text index or proof of all references"]}
    return handlers.AdtResult(kind="scalar", data=data,
        meta={"partial": bool(gaps), "truncated": truncated, "row_count": len(matches)})


def source_batch(*, uris=(), objects=(), object_type="class", group=None,
                 part="main", version="working"):
    if len(uris) + len(objects) > MAX_BATCH:
        raise ValueError("at most 50 URI/object sources per batch")
    if not uris and not objects:
        raise ValueError("specify at least one --uri or --object")
    selected = []
    for uri in uris:
        selected.append({"kind": "uri", "target": uri})
    for value in objects:
        parts = value.split(":")
        if len(parts) not in (2, 3):
            raise ValueError("--object requires TYPE:NAME or TYPE:NAME:GROUP")
        kind, name = parts[0], parts[1].upper()
        object_group = parts[2] if len(parts) == 3 else group
        uri = handlers.get_object_uri(kind, name, group=object_group).lower()
        selected.append({"kind": "object", "target": name, "name": name,
                         "object_type": kind, "uri": uri, "group": object_group})

    sources, gaps, unattempted = [], [], []
    total_bytes = 0
    for index, item in enumerate(selected):
        if total_bytes >= MAX_BATCH_BYTES:
            unattempted.extend(i["target"] for i in selected[index:])
            gaps.append({"code": "BATCH_BYTE_BUDGET_EXHAUSTED", "max_bytes": MAX_BATCH_BYTES})
            break
        if item["kind"] == "uri":
            result = handlers.get_source(item["target"])
            if result.is_error:
                gaps.append(_gap(item["target"], result))
                continue
            source = result.data.get("source") or ""
            uri = result.data.get("uri") or item["uri"]
            line_count = result.data.get("line_count")
        else:
            result, source = _read_object(item["uri"], part=part, version=version)
            if result.is_error:
                gaps.append(_gap(item["target"], result))
                continue
            uri = source_path(item["uri"], part)
            line_count = len(source.splitlines())
        size = len(source.encode("utf-8"))
        if size > MAX_SOURCE_BYTES or total_bytes + size > MAX_BATCH_BYTES:
            gaps.append({"code": "SOURCE_BYTE_BUDGET_EXCEEDED", "target": item["target"]})
            continue
        total_bytes += size
        sources.append({"target": item["target"], "uri": uri,
                        "object": item.get("name"), "source": source,
                        "line_count": line_count, "sha256": _source_digest(source),
                        "bytes": size, "version": version if item["kind"] == "object" else "uri_default"})
    data = {"sources": sources, "evidence_gaps": gaps, "unattempted": unattempted,
            "returned": len(sources), "bytes": total_bytes,
            "max_sources": MAX_BATCH, "max_bytes": MAX_BATCH_BYTES}
    return handlers.AdtResult(kind="scalar", data=data,
        meta={"partial": bool(gaps or unattempted), "row_count": len(sources)})


def _token_character(char):
    return char.isalnum() or char in ("_", "/")


def goto_definition(object_type, name, *, line, column, group=None,
                    part="main", implementation=False):
    if line < 1 or column < 0:
        raise ValueError("line >= 1 and column >= 0 are required")
    object_uri = handlers.get_object_uri(object_type, name, group=group).lower()
    source_uri = source_path(object_uri, part)
    result, source = _read_object(object_uri, part=part)
    if result.is_error:
        return result
    lines = source.splitlines()
    if line > len(lines):
        raise ValueError("line is beyond the current source")
    text = lines[line - 1]
    if column > len(text):
        raise ValueError("column is beyond the selected line")
    start = column
    while start < len(text) and not _token_character(text[start]):
        start += 1
    if start == len(text):
        raise ValueError("column does not identify an ABAP token")
    while start > 0 and _token_character(text[start - 1]):
        start -= 1
    end = start
    while end < len(text) and _token_character(text[end]):
        end += 1
    fragment = f"#start={line},{start};end={line},{end}"
    response = handlers.make_adt_request(
        f"{handlers._base()}/sap/bc/adt/navigation/target", method="POST",
        params={"uri": source_uri + fragment,
                "filter": "implementation" if implementation else "definition"},
        data=source.encode("utf-8"),
        extra_headers={"Content-Type": "text/plain; charset=utf-8", "Accept": "application/*"},
        timeout=120, retry_csrf=False, allow_redirects=False)
    target = None
    root = ET.fromstring(response.content) if response.content.strip() else None
    if root is not None:
        for element in root.iter():
            for key, value in element.attrib.items():
                if key == "uri" or key.endswith("}uri"):
                    target = value
                    break
            if target:
                break
    location = {"line": None, "column": None, "end_line": None, "end_column": None}
    object_target = None
    if target:
        object_target, _, fragment_text = target.partition("#")
        match = re.search(r"start=(\d+),(\d+)(?:;end=(\d+),(\d+))?", fragment_text)
        if match:
            location = {"line": int(match.group(1)), "column": int(match.group(2)),
                        "end_line": int(match.group(3)) if match.group(3) else None,
                        "end_column": int(match.group(4)) if match.group(4) else None}
        if not object_target.startswith("/sap/bc/adt/"):
            raise ValueError("navigation returned a non-ADT target URI")
    data = {"found": bool(target), "object_uri": object_target,
            "target_uri": target, **location,
            "filter": "implementation" if implementation else "definition",
            "source": {"uri": source_uri, "line": line, "column": start, "end_column": end},
            "evidence_gaps": [] if target else ["no objectReference returned for this position"]}
    return handlers.AdtResult(kind="scalar", data=data, meta={"row_count": 1 if target else 0})
