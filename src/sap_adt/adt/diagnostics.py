""" diagnostics domain; shared handler globals resolve through the facade."""
from __future__ import annotations

import json
import difflib
import posixpath
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

import requests

from . import coverage as coverage_lib
from .client import AdtHttpError, config_override, make_adt_request
from .parsers import capabilities as parse_capabilities
from .parsers import dumps as parse_dumps
from .parsers import fields as parse_fields
from .parsers import feeds as parse_feeds
from .parsers import findings as parse_findings
from .parsers import objects as parse_objects
from .parsers import records as parse_records
from .parsers import rows as parse_rows
from .parsers import scalar as parse_scalar
from .parsers import source as parse_source
from .parsers import versions as parse_versions
from .parsers.common import ParseError, attr, localname, parse_xml
from .. import errors
from ..config import get_config


from . import handlers as _h

def make_adt_request(*args, **kwargs):
    return _h.make_adt_request(*args, **kwargs)

def get_config(*args, **kwargs):
    return _h.get_config(*args, **kwargs)

def _dump_uri(value: str) -> str:
    if "/" in value:
        target = _h._adt_uri(_h._navigation_target(value))
        parsed = urlsplit(target)
        match = re.fullmatch(r"/sap/bc/adt/runtime/dump/([^/]+)(?:/formatted|/summary)?",
                             parsed.path)
        if not match:
            match = re.fullmatch(r"/sap/bc/adt/vit/runtime/dumps/([^/]+)", parsed.path)
        if not match or parsed.query:
            raise ValueError("Expected a dump ID or same-system runtime dump URI")
        identifier = unquote(match[1])
    else:
        identifier = unquote(value)
    if (not identifier or len(identifier) > 512 or identifier in (".", "..")
            or not re.fullmatch(r"[A-Za-z0-9_ .:-]+", identifier)):
        raise ValueError("Invalid runtime dump ID")
    return "/sap/bc/adt/runtime/dump/" + _h._enc(identifier)


def get_dump(identifier: str, max_chars: int = 20000) -> AdtResult:
    """GET one dump's metadata and formatted evidence, with explicit ST22 fallback."""
    try:
        _h._limit(max_chars, 200000)
        uri = _h._dump_uri(identifier)
        data = {
            "id": unquote(uri.rsplit("/", 1)[1]), "uri": uri,
            "detail_available": False, "fallback": "ST22", "header": {},
            "termination": {"uri": None, "line": None},
            "sections": [], "text": None, "source": [], "stack": [],
            "evidence_gaps": [],
        }
        raw = None
        try:
            resp = _h._read_adt(uri, extra_headers={
                "Accept": "application/vnd.sap.adt.runtime.dump.v1+xml",
            })
            raw = resp.text
            metadata = parse_dumps.parse(resp.content)
        except AdtHttpError as e:
            if e.status not in (404, 405, 406, 415, 501):
                raise
            data["evidence_gaps"].append({
                "code": "DUMP_DETAIL_UNAVAILABLE", "http_status": e.status,
                "message": "Dump metadata is unavailable (unsupported endpoint or expired dump); inspect ST22.",
            })
        else:
            data["header"] = metadata["header"]
            data["termination"] = metadata["termination"]
            try:
                resp = _h._read_adt(uri + "/formatted",
                                 extra_headers={"Accept": "text/plain"})
                if not resp.text.strip():
                    raise ParseError("Empty formatted dump document")
                if resp.text.lstrip().lower().startswith(("<html", "<!doctype html")):
                    raise ParseError("Expected formatted dump text, received HTML")
                evidence = parse_dumps.evidence(metadata, resp.text, max_chars)
                data.update({k: v for k, v in evidence.items()
                             if k not in ("truncated", "chapter_layout_known", "unmapped_chapters")})
                data["detail_available"] = True
                data["fallback"] = None
                if evidence["truncated"]:
                    data["evidence_gaps"].append({
                        "code": "DUMP_TEXT_TRUNCATED", "message": "Diagnostic text exceeded --max-chars.",
                    })
                if not evidence["chapter_layout_known"]:
                    data["evidence_gaps"].append({
                        "code": "DUMP_LAYOUT_UNKNOWN",
                        "message": "Chapter layout could not be mapped; inspect the returned bounded text or ST22.",
                    })
                elif evidence["unmapped_chapters"]:
                    data["evidence_gaps"].append({
                        "code": "DUMP_CHAPTERS_UNMAPPED",
                        "chapters": evidence["unmapped_chapters"],
                        "message": "Some diagnostic chapter offsets are missing or outside the formatted document.",
                    })
            except AdtHttpError as e:
                if e.status not in (404, 405, 406, 415, 501):
                    raise
                data["evidence_gaps"].append({
                    "code": "DUMP_FORMATTED_UNAVAILABLE", "http_status": e.status,
                    "message": "Formatted dump is unavailable; metadata is retained. Inspect ST22.",
                })
            except ParseError as e:
                data["evidence_gaps"].append({
                    "code": "DUMP_FORMATTED_INVALID", "message": str(e),
                })
        return _h._structured("dumps", data, {"type": "dump", "uri": uri}, raw=raw, meta={
            "partial": bool(data["evidence_gaps"]), "max_chars": max_chars,
        })
    except Exception as e:
        return _h._err(e)


def list_feeds() -> AdtResult:
    """GET /feeds: catalog with advertised FQL schemas and variants."""
    try:
        resp = _h._read_adt("/sap/bc/adt/feeds",
                         extra_headers={"Accept": "application/atom+xml;type=feed"})
        return _h._structured("feeds", parse_feeds.parse(resp.content), None, raw=resp.text)
    except Exception as e:
        return _h._err(e)


def query_feed(uri: str, query: str = "", max_results: int = 20,
               page_uri: Optional[str] = None) -> AdtResult:
    """GET an advertised feed, one bounded page; never evaluate feed content."""
    try:
        _h._limit(max_results)
        catalog = _h.list_feeds()
        if catalog.is_error:
            return catalog
        uri = _h._adt_uri(uri)
        entry = next(
            (e for e in catalog.data["entries"]
             if _h._adt_uri(e["content_uri"] or e["id"]) == uri), None
        )
        if entry is None:
            raise ValueError("Feed URI must be advertised by list-feeds")
        if entry.get("schema", {}).get("query_required") and not (query or page_uri):
            raise ValueError("This feed requires --query (see list-feeds schema)")
        target = _h._adt_uri(page_uri) if page_uri else uri
        if urlsplit(target).path != urlsplit(uri).path:
            raise ValueError("Page URI must refer to the selected feed")
        if page_uri and query:
            raise ValueError("Use either --page-uri or --query, not both")
        # A continuation already includes $top; replace it rather than sending
        # duplicate parameters that different SAP releases interpret differently.
        parsed_target = urlsplit(target)
        target = urlunsplit(parsed_target._replace(query=urlencode([
            (k, v) for k, v in parse_qsl(parsed_target.query, keep_blank_values=True)
            if k not in ("$top", "sap-client")
        ])))
        # Basis 7.56 ignores size/maxNumber; FQL is $query, paging is $top.
        params = {"$top": max_results}
        if query:
            params["$query"] = query
        resp = _h._read_adt(target, params=params,
                         extra_headers={"Accept": "application/atom+xml;type=feed"})
        data = parse_feeds.parse(resp.content)
        received = len(data["entries"])
        data["entries"] = data["entries"][:max_results]
        # Some feeds exceed $top when timestamps tie. Advancing their cursor
        # after clipping could skip unseen entries, so require a larger retry.
        if received > max_results:
            data["next_uri"] = None
        elif data["next_uri"]:
            data["next_uri"] = _h._adt_uri(data["next_uri"], target)
        return _h._structured("feeds", data, None, raw=resp.text, meta={
            "limit": max_results, "received": received,
            "truncated": received > max_results,
            "has_more": bool(data["next_uri"]) or received > max_results,
            "continuation_may_overlap": bool(page_uri),
            **({"hint": "Server exceeded the limit; rerun this page with a larger --max-results before advancing"}
               if received > max_results else {}),
        })
    except Exception as e:
        return _h._err(e)


def _history_object_uri(object_type: str, name: str, group: Optional[str]) -> str:
    from .object_evidence import RESOURCES, object_uri
    if object_type in RESOURCES:
        return object_uri(object_type, name)
    roots = {
        "class": "oo/classes", "interface": "oo/interfaces",
        "program": "programs/programs", "include": "programs/includes",
        "function-group": "functions/groups", "table": "ddic/tables",
        "structure": "ddic/structures", "cds-view": "ddic/ddl/sources",
        "domain": "ddic/domains", "data-element": "ddic/dataelements",
        "type-group": "ddic/typegroups",
        "cds": "ddic/ddl/sources", "bdef": "bo/behaviordefinitions",
        "srvd": "ddic/srvd/sources", "srvb": "businessservices/bindings",
    }
    if object_type == "function":
        if not group:
            raise ValueError("--group is required for a function")
        return (f"/sap/bc/adt/functions/groups/{_h._enc(group.lower())}"
                f"/fmodules/{_h._enc(name.lower())}")
    if object_type not in roots:
        raise ValueError(f"Unsupported history object type: {object_type}")
    return f"/sap/bc/adt/{roots[object_type]}/{_h._enc(name.lower())}"


def _version_streams(uri: str) -> list[dict]:
    """Discover each include's versions and corresponding current source."""
    root = parse_xml(_h._read_adt(uri).content)
    streams = []
    seen = set()
    for container in root.iter():
        children = list(container)
        for link in children:
            if (localname(link.tag) != "link"
                    or attr(link, "rel") != "http://www.sap.com/adt/relations/versions"):
                continue
            history = _h._adt_uri(attr(link, "href") or "", uri.rstrip("/") + "/")
            if history in seen:
                continue
            source = next(
                (n for n in children if localname(n.tag) == "link"
                 and attr(n, "rel") == "http://www.sap.com/adt/relations/source"
                 and attr(n, "type") == "text/plain"), None
            )
            # DDIC objects expose versions on the metadata representation.
            source_uri = (_h._adt_uri(attr(source, "href"), uri.rstrip("/") + "/")
                          if source is not None else uri)
            seen.add(history)
            streams.append({
                "history_uri": history, "source_uri": source_uri,
                "part": attr(container, "name") or history.rsplit("/versions", 1)[0].rsplit("/", 1)[-1],
            })
    if not streams:
        raise ParseError("Object metadata advertises no historical version links")
    return streams


def _history_for_uri(uri: str, max_results: int) -> dict:
    versions, gaps = [], []
    streams = _h._version_streams(uri)
    for stream in streams:
        try:
            resp = _h._read_adt(stream["history_uri"],
                             extra_headers={"Accept": "application/atom+xml;type=feed"})
            data = parse_versions.parse(resp.content)
            if data["next_uri"] or len(data["versions"]) > max_results:
                gaps.append({**stream, "reason": "History is incomplete (pagination or limit)"})
            for version in data["versions"][:max_results]:
                if not version["content_uri"]:
                    raise ParseError("Historical version has no content URI")
                version["content_uri"] = _h._adt_uri(
                    version["content_uri"], stream["history_uri"]
                )
                versions.append({**version, **stream})
        except Exception as e:
            result = _h._err(e)
            gaps.append({**stream, "reason": result.text, "code": result.error_code})
    return {"versions": versions, "streams": streams, "evidence_gaps": gaps}


def get_versions(object_type: str, name: str, group: Optional[str] = None,
                 max_results: int = 100) -> AdtResult:
    """Read advertised per-part Atom version lists; never infer empty history."""
    try:
        _h._limit(max_results)
        uri = _h._history_object_uri(object_type, name, group)
        data = _h._history_for_uri(uri, max_results)
        return _h._structured("versions", data, _h._obj(object_type, name),
                           meta={"partial": bool(data["evidence_gaps"]),
                                 "limit_per_part": max_results})
    except Exception as e:
        return _h._err(e)


def _version_content_uri(uri: str) -> str:
    uri = _h._adt_uri(uri)
    parsed = urlsplit(uri)
    if parsed.query or not re.fullmatch(
        r"/sap/bc/adt/.+/versions/[^/]+/[^/]+/content", parsed.path
    ):
        raise ValueError("Use an opaque content_uri returned by get-versions")
    return uri


def get_version_source(uri: str) -> AdtResult:
    """GET a historical content URI returned by get-versions."""
    try:
        uri = _h._version_content_uri(uri)
        resp = _h._read_adt(uri)
        return _h._source_result(resp, "version", uri)
    except Exception as e:
        return _h._err(e)


def _source_diff(before: str, after: str, from_uri: str, to_uri: str,
                 context: int) -> dict:
    # Keep line endings, including missing EOF newlines, visible in the patch.
    lines = difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=from_uri, tofile=to_uri, n=context,
    )
    chunks = []
    for line in lines:
        chunks.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return {"from_uri": from_uri, "to_uri": to_uri,
            "changed": before != after, "diff": "".join(chunks)}


def diff_versions(from_uri: str, to_uri: str, context: int = 3) -> AdtResult:
    """Compare two explicit version content URIs locally (GET only)."""
    try:
        if not 0 <= context <= 100:
            raise ValueError("Context must be between 0 and 100")
        from_uri, to_uri = _h._version_content_uri(from_uri), _h._version_content_uri(to_uri)
        before = _h._read_adt(from_uri).text
        after = _h._read_adt(to_uri).text
        return _h._structured("diff", {
            "diffs": [_h._source_diff(before, after, from_uri, to_uri, context)],
            "evidence_gaps": [], "comparison": "explicit-version-content",
        }, None)
    except Exception as e:
        return _h._err(e)
