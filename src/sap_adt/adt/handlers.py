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


@dataclass
class AdtResult:
    text: str = ""
    is_error: bool = False
    # Structured-output fields (kind != "raw" when the command is normalized).
    kind: str = "raw"
    data: Optional[dict] = None
    object: Optional[dict] = None
    meta: Optional[dict] = None
    # Original ADT payload kept for --format xml passthrough.
    raw: Optional[str] = None
    # Classified error fields (is_error=True), produced via lib.errors.
    error_code: Optional[str] = None
    http_status: Optional[int] = None
    hint: Optional[str] = None


def _base() -> str:
    # Transport collection injects its connection explicitly; otherwise the
    # module-level resolver (patchable in tests) chooses the profile.
    cfg = config_override()
    return (cfg if cfg is not None else get_config()).base_url()


def _enc(name: str) -> str:
    return quote(name, safe="")


def fiori_result(operation, **options) -> AdtResult:
    """Keep Fiori operations on the shared result and error contract."""
    try:
        result = operation(**options)
        if isinstance(result, AdtResult):
            return result
        return AdtResult(kind="scalar", data=result,
                         meta={"partial": bool(result.get("evidence_gaps"))})
    except Exception as exc:
        return _err(exc)


def _err(exc: Exception) -> AdtResult:
    # Single classification point lives in lib.errors; AdtHttpError
    # messages are pre-sanitized (no Authorization headers).
    d = errors.classify(exc)
    return AdtResult(
        text=d.message,
        is_error=True,
        error_code=d.code,
        http_status=d.http_status,
        hint=d.hint,
    )


def _obj(obj_type: str, name: str) -> dict:
    return {"type": obj_type, "name": (name or "").upper()}


def _structured(kind: str, data: dict, obj: dict, raw: Optional[str] = None,
                meta: Optional[dict] = None) -> AdtResult:
    return AdtResult(kind=kind, data=data, object=obj, raw=raw, meta=meta)


def _source_result(resp: requests.Response, obj_type: str, name: str) -> AdtResult:
    data = parse_source.parse(resp.content)
    return _structured("source", data, _obj(obj_type, name), raw=None)


def _xattr(s: str) -> str:
    """Escape a string for safe embedding inside a double-quoted XML attribute value."""
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def prepare_execution(kind, name, code, target, timeout=30, max_chars=100000):
    from . import execution
    try:
        plan, problem = execution.prepare(kind, name, code, target, timeout, max_chars)
        if problem:
            return problem
        return _structured("execution", {"plan": plan}, _obj(kind, name))
    except Exception as exc:
        return _err(exc)


def execute_prepared(plan, code=None):
    from . import execution
    data, code_error = execution.run(plan, code)
    result = _structured("execution", data, _obj(plan["mode"], plan["name"]),
                         meta={"partial": bool(data["evidence_gaps"])})
    if code_error:
        result.is_error = True
        result.error_code = code_error
        result.text = data.get("failure", {}).get("message", "Execution lifecycle incomplete")
    return result


def list_inactive_objects() -> AdtResult:
    """List objects with inactive versions; an empty list is valid evidence."""
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/activation/inactiveobjects",
            extra_headers={"Accept": "application/vnd.sap.adt.inactivectsobjects.v1+xml"},
        )
        root = ET.fromstring(resp.content)
        objects = []
        seen = set()
        for node in root.iter():
            if node is root or _tag_local(node) not in ("object", "inactiveobject", "ref"):
                continue
            attrs = _flat_attribs(node)
            if not attrs.get("name") and not attrs.get("uri"):
                continue
            identity = (attrs.get("uri"), attrs.get("type"), attrs.get("name"))
            if identity in seen:
                continue
            seen.add(identity)
            package = next((_flat_attribs(child).get("name") for child in node
                            if _tag_local(child) == "packageRef"), None)
            objects.append({
                "name": attrs.get("name"),
                "type": attrs.get("type"),
                "uri": attrs.get("uri"),
                "description": attrs.get("description"),
                "package": package,
            })
        return _structured("objects", {"objects": objects}, _obj("activation", "inactive"),
                           raw=resp.text, meta={"row_count": len(objects)})
    except Exception as e:
        return _err(e)


def get_activation_result(result_id: str) -> AdtResult:
    """Read one opaque activation result; no retry or activation replay."""
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", result_id):
            raise ValueError("result_id must be an ADT activation result identifier")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/activation/results/{_enc(result_id)}",
            extra_headers={"Accept": "application/xml"},
        )
        parsed = parse_activation_response(resp.text)
        data = {"result_id": result_id, "xml": resp.text, **parsed}
        gaps = ["activation result XML could not be parsed"] if parsed["unparsed"] else []
        data["evidence_gaps"] = gaps
        return _structured("scalar", data, _obj("activation-result", result_id),
                           raw=resp.text, meta={"partial": bool(gaps)})
    except Exception as e:
        return _err(e)


def activation_graph(object_name: str, object_type: str, log_name: str) -> AdtResult:
    """Read a DDIC activation graph for one explicitly identified activation log."""
    try:
        if not all((object_name, object_type, log_name)):
            raise ValueError("object_name, object_type and log_name are required")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/ddic/logs/activationgraph",
            params={"objectName": object_name.upper(), "objectType": object_type,
                    "logName": log_name},
            extra_headers={"Accept": "application/xml, application/*"}, timeout=120)
        root = ET.fromstring(resp.content)
        logname = next(((node.text or "").strip() for node in root.iter()
                        if _tag_local(node) == "logname"), None)
        nodes = []
        for node in root.iter():
            if _tag_local(node) != "node":
                continue
            attrs = _flat_attribs(node)
            properties = {}
            for prop in node.iter():
                if _tag_local(prop) == "property":
                    prop_attrs = _flat_attribs(prop)
                    if prop_attrs.get("name"):
                        properties[prop_attrs["name"]] = prop_attrs.get("value")
            nodes.append({"id": attrs.get("id"), "uri": attrs.get("uri"),
                          "name": attrs.get("name"), "type": attrs.get("type"),
                          "properties": properties})
        data = {"object_name": object_name.upper(), "object_type": object_type,
                "log_name": log_name, "logname": logname, "nodes": nodes,
                "connections": sum(1 for node in root.iter()
                                    if _tag_local(node) == "connection"),
                "xml": resp.text}
        return _structured("scalar", data, _obj("activation-graph", object_name),
                           raw=resp.text)
    except Exception as e:
        return _err(e)


AUNIT_VERSIONS = ("v4", "v3", "v2", "v1")


def _unit_uri(object_type: str, object_name: str, group: Optional[str]) -> str:
    """Semantic, lower-case object URI for AUnit (class tested directly)."""
    t = object_type.lower()
    name = (object_name or "").lower()
    if t == "class":
        return f"/sap/bc/adt/oo/classes/{_enc(name)}"
    if t == "interface":
        return f"/sap/bc/adt/oo/interfaces/{_enc(name)}"
    if t == "include":
        return f"/sap/bc/adt/programs/includes/{_enc(name)}"
    if t == "program":
        return f"/sap/bc/adt/programs/programs/{_enc(name)}"
    if t == "function":
        if not group:
            raise ValueError("--group is required when OBJECT_TYPE is 'function'")
        return f"/sap/bc/adt/functions/groups/{_enc(group.lower())}/fmodules/{_enc(name)}"
    if t == "function-group":
        return f"/sap/bc/adt/functions/groups/{_enc(name)}"
    raise ValueError(
        f"Unsupported type: {object_type!r}. "
        "program / class / interface / include / function"
    )


def _unit_body(uri: str, *, harmless: bool, dangerous: bool, critical: bool,
               duration: str) -> bytes:
    durations = {duration} if isinstance(duration, str) else set(duration)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<aunit:runConfiguration xmlns:aunit="http://www.sap.com/adt/aunit">
<options>
<uriType value="semantic"/>
<testDeterminationStrategy sameProgram="true" assignedTests="false"/>
<testRiskLevels harmless="{str(harmless).lower()}" dangerous="{str(dangerous).lower()}" critical="{str(critical).lower()}"/>
<testDurations short="{str('short' in durations).lower()}" medium="{str('medium' in durations).lower()}" long="{str('long' in durations).lower()}"/>
<withNavigationUri enabled="true"/>
</options>
<adtcore:objectSets xmlns:adtcore="http://www.sap.com/adt/core">
<objectSet kind="inclusive"><adtcore:objectReferences>
<adtcore:objectReference adtcore:uri="{uri}"/>
</adtcore:objectReferences></objectSet>
</adtcore:objectSets>
</aunit:runConfiguration>'''.encode("utf-8")


AUNIT_CONFIG_V4 = "application/vnd.sap.adt.abapunit.testruns.config.v4+xml"
AUNIT_ACCEPT = (
    "application/vnd.sap.adt.abapunit.testruns.result.v2+xml, application/*"
)


def run_unit_test(object_type: str, object_name: str, group: Optional[str] = None,
                  risk_level: str = "harmless", duration: str = "short") -> AdtResult:
    risks_selected = {risk_level} if isinstance(risk_level, str) else set(risk_level)
    durations = {duration} if isinstance(duration, str) else set(duration)
    if not risks_selected or not risks_selected <= {"harmless", "dangerous", "critical"}:
        return _err(ValueError(
            "risk-level must be harmless, dangerous or critical"
        ))
    if not durations or not durations <= {"short", "medium", "long"}:
        return _err(ValueError("duration must be short, medium or long"))
    try:
        uri = _unit_uri(object_type, object_name, group)
        risks = tuple(r in risks_selected for r in ("harmless", "dangerous", "critical"))
        body = _unit_body(uri, harmless=risks[0], dangerous=risks[1],
                          critical=risks[2], duration=duration)
        url = f"{_base()}/sap/bc/adt/abapunit/testruns"
        config_version = "v4"
        resp = make_adt_request(
            url, method="POST", data=body, timeout=300,
            extra_headers={"Content-Type": AUNIT_CONFIG_V4, "Accept": AUNIT_ACCEPT},
            retry_csrf=False, allow_redirects=False,
        )
        parsed = parse_findings.parse_unit(resp.content)
        meta = parsed.pop("_meta")
        meta["risk_level"] = risk_level
        meta["config_version"] = config_version
        return _structured("findings", parsed, _obj(object_type, object_name),
                           raw=resp.text, meta=meta)
    except ValueError as e:
        return _err(e)
    except Exception as e:
        return _err(e)


def run_atc(object_type: str, object_name: str, group: Optional[str] = None,
            variant: str = "STANDARD", max_results: int = 100) -> AdtResult:
    """Run ATC checks (static, no gate): worklist -> run -> worklist GET."""
    try:
        uri = _unit_uri(object_type, object_name, group)
        # 1) create a worklist for the variant -> plain-text GUID
        wl = make_adt_request(
            f"{_base()}/sap/bc/adt/atc/worklists",
            method="POST",
            params={"checkVariant": variant},
            extra_headers={"Accept": "text/plain"},
            timeout=120,
        )
        worklist_id = wl.text.strip()
        # 2) trigger the run (synchronous on this release; returns worklistRun)
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<atc:run maximumVerdicts="{max_results}" xmlns:atc="http://www.sap.com/adt/atc">'
            '<objectSets xmlns:adtcore="http://www.sap.com/adt/core">'
            '<objectSet kind="inclusive"><adtcore:objectReferences>'
            f'<adtcore:objectReference adtcore:uri="{uri}"/>'
            '</adtcore:objectReferences></objectSet>'
            '</objectSets></atc:run>'
        ).encode("utf-8")
        make_adt_request(
            f"{_base()}/sap/bc/adt/atc/runs",
            method="POST",
            params={"worklistId": worklist_id},
            data=body,
            extra_headers={"Accept": "application/xml",
                           "Content-Type": "application/xml"},
            timeout=300,
        )
        # 3) fetch the populated worklist
        def fetch():
            return make_adt_request(
                f"{_base()}/sap/bc/adt/atc/worklists/{worklist_id}",
                extra_headers={"Accept": "application/atc.worklist.v1+xml"},
                timeout=120,
            )
        resp = fetch()
        parsed = parse_findings.parse_atc(resp.content)
        meta = parsed.pop("_meta")
        if meta.get("result_incomplete"):
            # Object set not fully evaluated yet: re-fetch exactly once (no
            # poll loop); if still incomplete the flag stays in meta and the
            # caller sees result_incomplete:true plus the smaller-set advice.
            resp = fetch()
            parsed = parse_findings.parse_atc(resp.content)
            meta = parsed.pop("_meta")
        meta["worklist_id"] = worklist_id
        return _structured("findings", parsed, _obj(object_type, object_name),
                           raw=resp.text, meta=meta)
    except ValueError as e:
        return _err(e)
    except Exception as e:
        return _err(e)


def get_object_uri(object_type: str, object_name: str, group: Optional[str] = None) -> str:
    t = object_type.lower()
    if t == "program":
        return f"/sap/bc/adt/programs/programs/{_enc(object_name)}"
    elif t == "class":
        return f"/sap/bc/adt/oo/classes/{_enc(object_name)}"
    elif t == "interface":
        return f"/sap/bc/adt/oo/interfaces/{_enc(object_name)}"
    elif t == "include":
        return f"/sap/bc/adt/programs/includes/{_enc(object_name)}"
    elif t == "function":
        if not group:
            raise ValueError("--group is required for object type 'function'")
        return f"/sap/bc/adt/functions/groups/{_enc(group)}/fmodules/{_enc(object_name)}"
    else:
        from .development import SPECS, object_uri
        if t in SPECS:
            return object_uri(t, object_name, group)
        raise ValueError(f"Unknown object type: {object_type!r}")


def _flat_attribs(elem) -> dict:
    return {(k.split("}")[-1] if "}" in k else k): v for k, v in elem.attrib.items()}


def _tag_local(elem) -> str:
    return elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag


def _extract_lock_handle(resp: requests.Response) -> str:
    # Modern protocol (verified S/4HANA 2021 / Basis 7.56, 2026-09-16):
    # POST ?_action=LOCK returns an ABAP-serialized payload
    # (application/vnd.sap.as+xml; dataname=com.sap.adt.lock.result):
    # asx:abap/asx:values/DATA/LOCK_HANDLE.
    if resp.text:
        try:
            root = ET.fromstring(resp.text)
            for elem in root.iter():
                if _tag_local(elem) == "LOCK_HANDLE" and elem.text:
                    return elem.text.strip()
        except ET.ParseError:
            pass
    # Legacy shape: handle in response header, or <handle>/<lockHandle> XML.
    handle = resp.headers.get("com.sap.adt.lock.handle", "")
    if handle:
        return handle
    if resp.text:
        try:
            root = ET.fromstring(resp.text)
            for elem in root.iter():
                for k, v in elem.attrib.items():
                    kl = k.split("}")[-1] if "}" in k else k
                    if kl in ("handle", "lockHandle", "lock"):
                        return v
                tl = _tag_local(elem)
                if tl in ("handle", "lockHandle") and elem.text:
                    return elem.text.strip()
        except ET.ParseError:
            return resp.text.strip()
    return ""


_ACTIVATION_ERROR_TYPES = ("E", "A", "X")


def parse_activation_response(xml_text: str) -> dict:
    """Parse an activation reply into messages and still-inactive objects.

    Failure bodies use ``chkl:messages/msg`` (``type`` E/A/X = error, W =
    warning, I/S = info; text in ``shortText/txt``) and/or
    ``ioc:inactiveObjects`` entries listing objects that stayed inactive.
    The legacy ``error/message/checkResult`` attribute shape is kept.
    Unparseable non-empty bodies are reported, never treated as success.
    """
    out = {"messages": [], "inactive_objects": [], "unparsed": False,
           "activation_executed": None}
    if not xml_text or not xml_text.strip():
        return out
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        out["unparsed"] = True
        return out
    for elem in root.iter():
        tl = _tag_local(elem)
        flat = _flat_attribs(elem)
        if tl == "properties" and "activationExecuted" in flat:
            out["activation_executed"] = flat["activationExecuted"].lower() == "true"
        elif tl == "msg":
            # Measured on 7.56: the ``line`` attribute is not the source line;
            # the position is in ``href`` (``...#start=<line>,<col>``).
            m = re.search(r"#start=(\d+)", flat.get("href") or "")
            txt = " ".join(
                (t.text or "").strip() for t in elem.iter()
                if _tag_local(t) == "txt" and (t.text or "").strip()
            ) or flat.get("shortText", "")
            out["messages"].append({
                "type": (flat.get("type") or "").upper(),
                "text": txt,
                "line": m.group(1) if m else flat.get("line"),
                "object": flat.get("objDescr"),
            })
        elif tl in ("error", "message", "checkResult"):
            text = flat.get("text", "") or flat.get("description", "") or flat.get("shortText", "")
            if text:
                sev = (flat.get("severity") or "error").lower()
                out["messages"].append({
                    "type": {"error": "E", "warning": "W"}.get(sev, "I"),
                    "text": text, "line": flat.get("line"), "object": None,
                })
        elif tl == "ref" and flat.get("uri"):
            out["inactive_objects"].append(
                {"uri": flat.get("uri"), "name": flat.get("name")})
    return out


def activation_errors(parsed: dict) -> list:
    return [m for m in parsed["messages"] if m["type"] in _ACTIVATION_ERROR_TYPES]


def _format_messages(messages: list) -> str:
    return "\n".join(
        f"[{m['type'] or '?'}]"
        + (f" line {m['line']}" if m.get("line") else "")
        + f" {m['text']}"
        for m in messages
    )


def syntax_check(
    object_type: str,
    object_name: str,
    group: Optional[str] = None,
) -> AdtResult:
    try:
        uri = get_object_uri(object_type, object_name, group=group)
        name = _xattr(object_name.upper())
        # New check-run resource (the legacy /abapsource/syntaxcheck returns
        # 404 on modern releases): checkObjectList request, checkmessages reply.
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<chk:checkObjectList xmlns:chk="http://www.sap.com/adt/checkrun" '
            'xmlns:adtcore="http://www.sap.com/adt/core">'
            f'<chk:checkObject adtcore:uri="{_xattr(uri)}" adtcore:name="{name}">'
            '<chk:reporter chk:name="abapCheckRun"/>'
            '</chk:checkObject>'
            '</chk:checkObjectList>'
        ).encode("utf-8")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/checkruns",
            method="POST",
            data=body,
            extra_headers={
                "Content-Type": "application/vnd.sap.adt.checkobjects+xml",
                "Accept": "application/vnd.sap.adt.checkmessages+xml",
            },
        )
        data = parse_findings.parse(resp.content)
        return _structured("findings", data, _obj(object_type, object_name), raw=resp.text)
    except ValueError as e:
        return _err(e)
    except Exception as e:
        return _err(e)


def run_sql(sql: str, max_rows: int = 100) -> AdtResult:
    url = f"{_base()}/sap/bc/adt/datapreview/freestyle"
    # Modern releases accept the SQL only as a POST body (GET -> 405);
    # older releases took sqlCommand as a GET query parameter. Try POST
    # first and fall back to GET on 405 for those systems. DML is rejected
    # earlier, in the CLI before any request is sent.
    try:
        try:
            resp = make_adt_request(
                url,
                method="POST",
                params={"rowNumber": max_rows},
                data=sql.encode("utf-8"),
                extra_headers={
                    "Content-Type": "text/plain; charset=utf-8",
                    "Accept": "application/vnd.sap.adt.datapreview.table.v1+xml",
                },
                timeout=60,
            )
        except AdtHttpError as e:
            if e.status != 405:
                raise
            resp = make_adt_request(
                url,
                params={"rowNumber": max_rows, "sqlCommand": sql},
                extra_headers={
                    "Accept": "application/vnd.sap.adt.datapreview.table.v1+xml"
                },
            )
        data = parse_rows.parse(resp.content)
        # The Data Preview rowNumber parameter (--max-rows) is the hard cap;
        # verified 2026-09-16: an SQL "UP TO N ROWS" clause is IGNORED when
        # rowNumber is present (tests: UP TO 5/100 -> 100 rows, UP TO 200/10
        # -> 10 rows, no UP TO/7 -> 7 rows). Surface this instead of letting
        # the SQL clause silently mislead callers.
        meta = {"row_limit_applied": max_rows, "row_limit_source": "rowNumber"}
        m = re.search(r"\bUP\s+TO\s+(\d+)\s+ROWS?\b", sql, re.IGNORECASE)
        if m:
            meta["sql_up_to"] = int(m.group(1))
            if m and meta["sql_up_to"] != max_rows:
                meta["row_limit_conflict"] = True
        return _structured("rows", data, {"type": "run-sql", "name": None},
                           raw=resp.text, meta=meta)
    except Exception as e:
        return _err(e)


def _adt_uri(href: str, resource: str = "/sap/bc/adt/", base: Optional[str] = None) -> str:
    """Resolve ADT links without allowing authenticated reads off-system."""
    base = (base or _base()).rstrip("/")
    origin = urlsplit(base)
    target = urlsplit(urljoin(base + resource, href))
    decoded = unquote(unquote(target.path))
    if (
        (target.scheme, target.netloc) != (origin.scheme, origin.netloc)
        or target.fragment or target.username or target.password
        or not decoded.startswith("/sap/bc/adt/")
        or "\\" in decoded
        or any(p in (".", "..") for p in decoded.split("/"))
        # Encoded namespace delimiters may decode to doubled slashes.
        or posixpath.normpath(decoded) != re.sub(r"/+", "/", decoded).rstrip("/")
        or posixpath.normpath(target.path) != target.path.rstrip("/")
    ):
        raise ValueError("Expected a same-system ADT URI without traversal or fragment")
    return urlunsplit(("", "", target.path, target.query, ""))


def _read_adt(uri: str, **kwargs) -> requests.Response:
    return make_adt_request(_base().rstrip("/") + _adt_uri(uri), **kwargs)


def _navigation_target(uri: str) -> str:
    """ADT navigation names a logical system; network I/O stays on the profile."""
    parsed = urlsplit(uri)
    if parsed.scheme == "adt":
        if not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("Invalid ADT navigation URI")
        parsed = parsed._replace(scheme="", netloc="")
    return urlunsplit(parsed)


def source_uri(uri: str, base: Optional[str] = None) -> str:
    """Validate a source target without reading it (also used for breakpoints)."""
    parsed = urlsplit(_navigation_target(uri))
    target = _adt_uri(urlunsplit(parsed._replace(fragment="")), base=base)
    if urlsplit(target).query:
        raise ValueError("Source URI must not contain query parameters")
    roots = (
        r"oo/(?:classes|interfaces)/[^/]+/(?:source/main|includes/(?:testclasses|definitions|implementations|macros))",
        r"programs/(?:programs|includes)/[^/]+/source/main",
        r"functions/groups/[^/]+/(?:source/main|(?:fmodules|includes)/[^/]+/source/main)",
        r"ddic/(?:ddl/sources|srvd/sources|typegroups|structures|tables)/[^/]+/source/main",
        r"(?:acm/dcl/sources|bo/behaviordefinitions)/[^/]+/source/main",
    )
    if not re.fullmatch(r"/sap/bc/adt/(?:" + "|".join(roots) + ")", urlsplit(target).path):
        raise ValueError("Expected a repository source URI returned by SAP")
    return target


def debug_result(data: dict) -> AdtResult:
    return _structured("debug", data, None, meta={
        "partial": bool(data.get("evidence_gaps")) or bool(data.get("truncated")),
    })


def debug_operation(config, session: str, operation: str, arguments: dict,
                    discard: bool = False) -> AdtResult:
    try:
        from ..debugger.owner import rpc
        data = rpc(config, session, operation, arguments, discard=discard)
        if isinstance(data, errors.ErrorDecision):
            return AdtResult(is_error=True, error_code=data.code, text=data.message,
                             hint=data.hint, http_status=data.http_status)
        return debug_result(data)
    except Exception as exc:
        result = _err(exc)
        result.hint = (
            "Do not replay debugger control actions. Inspect the owner and selected profile; "
            "use ADT/Basis if remote state is unknown. Local discard is not remote cleanup."
        )
        return result


def get_source(uri: str, start_line: int = 1,
               end_line: Optional[int] = None) -> AdtResult:
    """GET a repository source link, including test includes; slice locally."""
    try:
        if start_line < 1 or (end_line is not None and end_line < start_line):
            raise ValueError("Expected 1 <= start-line <= end-line")
        target = source_uri(uri)
        resp = _read_adt(target, extra_headers={"Accept": "text/plain"}, allow_redirects=False)
        if getattr(resp, "status_code", 200) != 200:
            raise ParseError("Source request did not return HTTP 200")
        data = parse_source.parse(resp.content)
        lines = data["source"].splitlines(keepends=True)
        if start_line > max(1, len(lines)):
            raise ValueError("start-line is beyond the source document")
        end = min(end_line if end_line is not None else len(lines), len(lines))
        data.update({
            "source": "".join(lines[start_line - 1:end]),
            "line_count": max(0, end - start_line + 1),
            "uri": target, "start_line": start_line, "end_line": end,
            "total_lines": len(lines),
        })
        return _structured("source", data, {"type": "source", "uri": target})
    except Exception as e:
        return _err(e)


def _limit(value: int, maximum: int = 500) -> None:
    if not 1 <= value <= maximum:
        raise ValueError(f"Limit must be between 1 and {maximum}")


def lock_object(object_uri: str) -> AdtResult:
    # Verified 2026-09-16 on S/4HANA 2021 / Basis 7.56: enqueue is
    # POST <object>?_action=LOCK&accessMode=MODIFY with the stateful session
    # header and the lock.result ASX accept type; the handle comes back as
    # LOCK_HANDLE in the ASX body (the legacy ?method=lock form is rejected
    # with 400 "Content type missing" / 415 on this release).
    try:
        resp = make_adt_request(
            f"{_base()}{object_uri}",
            method="POST",
            params={"_action": "LOCK", "accessMode": "MODIFY"},
            extra_headers={
                "X-sap-adt-sessiontype": "stateful",
                "Accept": (
                    "application/*,application/vnd.sap.as+xml;charset=UTF-8;"
                    "dataname=com.sap.adt.lock.result"
                ),
            },
            retry_csrf=False, allow_redirects=False,
        )
        handle = _extract_lock_handle(resp)
        if not handle:
            return AdtResult(text="Lock succeeded but no handle returned by SAP — cannot proceed with write.", is_error=True)
        return AdtResult(text=handle, meta={"corrnr": _lock_field(resp, "CORRNR")})
    except Exception as e:
        return _err(e)


def _lock_field(resp: requests.Response, field: str) -> str:
    try:
        for elem in ET.fromstring(resp.text or "").iter():
            if _tag_local(elem) == field:
                return (elem.text or "").strip()
    except ET.ParseError:
        pass
    return ""


def read_source_main(object_uri: str, *, stateful: bool = False,
                     version: Optional[str] = None, part: str = "main") -> AdtResult:
    """GET <object>/source/main as text (``result.text``).

    Without ``version`` ADT returns the working (inactive, if any) version,
    i.e. what a PUT replaces; ``version="active"`` returns the active one.
    ``stateful`` keeps the read inside the stateful session owning a lock.
    """
    try:
        from .source_parts import source_path
        resp = make_adt_request(
            f"{_base()}{source_path(object_uri, part)}",
            params={"version": version} if version else None,
            extra_headers=({"X-sap-adt-sessiontype": "stateful"}
                           if stateful else None),
        )
        try:
            text = resp.content.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ParseError(f"source is not valid UTF-8: {e}") from None
        return AdtResult(text=text)
    except Exception as e:
        return _err(e)


def object_version(object_uri: str) -> AdtResult:
    """Return the object's ``adtcore:version`` (active/inactive) as text."""
    try:
        resp = make_adt_request(f"{_base()}{object_uri}")
        root = ET.fromstring(resp.text)
        for k, v in root.attrib.items():
            if k.split("}")[-1] == "version":
                return AdtResult(text=v)
        raise ParseError("object metadata carries no adtcore:version")
    except ET.ParseError as e:
        return _err(ParseError(f"object metadata is not XML: {e}"))
    except Exception as e:
        return _err(e)


def put_source(
    object_uri: str,
    content: str,
    lock_handle: str,
    transport: Optional[str] = None,
    *,
    part: str = "main",
) -> AdtResult:
    # Verified 2026-09-16 on Basis 7.56: the lock handle travels as the
    # ?lockHandle= QUERY parameter (not the X-sap-adt-lock-handle header),
    # and a chosen transport is ?corrNr= (legacy name sap-cts-request is
    # ignored). The PUT is part of the stateful session that owns the lock.
    try:
        from .source_parts import source_path
        params: dict = {"lockHandle": lock_handle}
        if transport:
            params["corrNr"] = transport
        make_adt_request(
            f"{_base()}{source_path(object_uri, part)}",
            method="PUT",
            data=content.encode("utf-8"),
            params=params,
            extra_headers={
                "Content-Type": "text/plain; charset=utf-8",
                "X-sap-adt-sessiontype": "stateful",
            },
            retry_csrf=False, allow_redirects=False,
        )
        return AdtResult(text="OK")
    except Exception as e:
        return _err(e)


def unlock_object(object_uri: str, lock_handle: str) -> AdtResult:
    # Verified 2026-09-16/17 on Basis 7.56: dequeue is
    # POST <object>?_action=UNLOCK&lockHandle=<handle>. A 200 empty body is
    # NOT proof of release: from a foreign stateful context (no original
    # cookie) it is a measured silent no-op. The normal write-source flow
    # calls this in `finally` within the owning session, and real release
    # was confirmed by an independent fresh-process re-lock 200.
    # Failures are returned (never swallowed); callers report them separately
    # from the primary operation's result.
    try:
        make_adt_request(
            f"{_base()}{object_uri}",
            method="POST",
            params={"_action": "UNLOCK", "lockHandle": lock_handle},
            extra_headers={"X-sap-adt-sessiontype": "stateful"},
            retry_csrf=False, allow_redirects=False,
        )
        return AdtResult(text="OK")
    except Exception as e:
        return _err(e)


def activate_object(
    object_type: str,
    object_name: str,
    group: Optional[str] = None,
) -> AdtResult:
    result = activate_objects([{"type": object_type, "name": object_name, "group": group}])
    if not result.is_error:
        result.text = f"Activated {object_type.upper()} {object_name.upper()}."
    return result


def activate_objects(objects: list[dict]) -> AdtResult:
    """Request combined activation once; callers must verify every active object."""
    try:
        if not objects or len(objects) > 500:
            raise ValueError("combined activation requires 1-500 explicit objects")
        for obj in objects:
            if obj["type"].lower() == "table":
                from .development import table_is_new
                uri = get_object_uri("table", obj["name"])
                if not table_is_new(uri):
                    raise ValueError("activation of existing/uncertain table schema changes is excluded")
        references = "".join(
            f'<adtcore:objectReference adtcore:uri="{_xattr(get_object_uri(o["type"], o["name"], group=o.get("group")))}" '
            f'adtcore:name="{_xattr(o["name"].upper())}"/>'
            for o in objects)
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<adtcore:objectReferences xmlns:adtcore="http://www.sap.com/adt/core">'
            f'{references}'
            '</adtcore:objectReferences>'
        ).encode("utf-8")
        # Verified 2026-09-16 on Basis 7.56: activation REQUIRES the
        # ?method=activate query parameter (bare POST /activation -> 400
        # ExceptionParameterNotFound "Parameter method could not be found").
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/activation",
            method="POST",
            params={"method": "activate", "preauditRequested": "true"},
            data=body,
            extra_headers={
                "Content-Type": (
                    "application/vnd.sap.adt.activation.request+xml; charset=utf-8"
                )
            },
            retry_csrf=False, allow_redirects=False,
        )
        parsed = parse_activation_response(resp.text)
        headers = getattr(resp, "headers", {})
        result_uri = headers.get("Location") or headers.get("Content-Location")
        if result_uri:
            parsed["result_uri"] = result_uri
        failed = activation_errors(parsed)
        # Listed inactive objects alone are kept in meta, not judged here:
        # callers verify the active version (2xx is "accepted" only).
        if failed or parsed["unparsed"] or parsed["activation_executed"] is False:
            detail = (_format_messages(failed)
                      or ("activation reply could not be parsed" if parsed["unparsed"]
                          else "SAP reported activationExecuted=false"))
            return AdtResult(text=detail, is_error=True,
                             error_code=errors.ACTIVATION_FAILED, meta=parsed)
        return AdtResult(text="Activation accepted; active versions require readback.",
                         meta=parsed)
    except ValueError as e:
        return _err(e)
    except Exception as e:
        return _err(e)


# Domain implementations live beside this facade; shared helpers stay here.
from .transport_requests import (_TRANSPORT_MEDIA_TYPE, _object_position_key, _read_transport_resource, _select_transport_objects, _transport_absent_error, _transport_detail, _transport_not_found, _transport_remove_body, _transport_save_xml, _transport_update_incomplete, _valid_trkorr, create_transport, delete_transport, diff_transport, get_transport, list_transports, release_transport, remove_transport_objects, transport_check_source, transport_preflight, update_transport, validate_transport_check_result)  # noqa: E402,F401

from .diagnostics import (_dump_uri, _history_for_uri, _history_object_uri, _source_diff, _version_content_uri, _version_streams, diff_versions, get_dump, get_version_source, get_versions, list_feeds, query_feed)  # noqa: E402,F401

from .repository import (SYSTEM_RESOURCES, _element_info_node, _element_info_result, _fields_result, cds_dependencies, cds_test_dependencies, cds_test_double_data, coverage, discovery, format_source, formatter_settings, get_cds_view, get_class, get_function, get_function_group, get_include, get_interface, get_package, get_program, get_structure, get_table, get_text_elements, get_transaction, get_type_group, get_type_info, inspect_element, preview_data, preview_metadata, repository_types, search_object, system_info, type_hierarchy, where_used)  # noqa: E402,F401
