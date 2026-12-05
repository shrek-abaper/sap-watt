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


def get_program(program_name: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_base()}/sap/bc/adt/programs/programs/{_enc(program_name)}/source/main")
        return _source_result(resp, "program", program_name)
    except Exception as e:
        return _err(e)


def get_class(class_name: str, *, include_abap_doc: bool = False) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/oo/classes/{_enc(class_name)}/source/main",
            params={"withAbapDocFromShortTexts": "true"} if include_abap_doc else None)
        return _source_result(resp, "class", class_name)
    except Exception as e:
        return _err(e)


def get_function_group(function_group: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_base()}/sap/bc/adt/functions/groups/{_enc(function_group)}/source/main")
        return _source_result(resp, "function-group", function_group)
    except Exception as e:
        return _err(e)


def get_function(function_name: str, function_group: str) -> AdtResult:
    try:
        url = (
            f"{_base()}/sap/bc/adt/functions/groups/{_enc(function_group)}"
            f"/fmodules/{_enc(function_name)}/source/main"
        )
        return _source_result(make_adt_request(url), "function", function_name)
    except Exception as e:
        return _err(e)


def _fields_result(resp: requests.Response, obj_type: str, name: str) -> AdtResult:
    parsed = parse_fields.parse(resp.content)
    unparsed = parsed.pop("unparsed_types", [])
    meta = {"unparsed_types": unparsed} if unparsed else None
    return _structured("fields", parsed, _obj(obj_type, name), raw=resp.text, meta=meta)


def get_structure(structure_name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/ddic/structures/{_enc(structure_name)}/source/main"
        )
        return _fields_result(resp, "structure", structure_name)
    except Exception as e:
        return _err(e)


def get_table(table_name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/ddic/tables/{_enc(table_name)}/source/main"
        )
        return _fields_result(resp, "table", table_name)
    except Exception as e:
        return _err(e)


def get_package(package_name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/repository/nodestructure",
            method="POST",
            params={
                "parent_type": "DEVC/K",
                "parent_name": package_name,
                "withShortDescriptions": "true",
            },
        )
        data = parse_objects.parse(resp.content)
        return _structured("objects", data, _obj("package", package_name), raw=resp.text)
    except Exception as e:
        return _err(e)


SYSTEM_RESOURCES = {
    "information": "system/information",
    "components": "system/components",
    "clients": "system/clients",
    "landscape": "system/landscape/servers",
}


def repository_types(object_type: Optional[str] = None, max_results: int = 500) -> AdtResult:
    """Read the ADT object-type catalog returned by repository/typestructure."""
    try:
        if not 1 <= max_results <= 5000:
            raise ValueError("max_results must be between 1 and 5000")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/repository/typestructure", method="POST", data=b"",
            extra_headers={"Content-Type": "application/*", "Accept": "application/*"},
            timeout=120, retry_csrf=False, allow_redirects=False)
        root = ET.fromstring(resp.content)
        descriptors = []
        for node in root.iter():
            if _tag_local(node) != "SEU_ADT_OBJECT_TYPE_DESCRIPTOR":
                continue
            descriptor = {_tag_local(child): (child.text or "").strip()
                          for child in node if not len(child)}
            descriptors.append(descriptor)
        matched = [d for d in descriptors
                   if not object_type or d.get("OBJECT_TYPE", "").upper() == object_type.upper()]
        selected = matched[:max_results]
        data = {"total": len(descriptors), "matched": len(matched),
                "returned": len(selected), "types": selected,
                "truncated": len(matched) > len(selected),
                "evidence_gaps": ["catalog response truncated by max_results"]
                if len(matched) > len(selected) else []}
        return _structured("scalar", data, _obj("repository-types", object_type or "catalog"),
                           raw=resp.text,
                           meta={"row_count": len(selected),
                                 "partial": len(matched) > len(selected)})
    except Exception as e:
        return _err(e)


def system_info(aspect: str = "information") -> AdtResult:
    """Read one advertised Atom system feed without enumerating user data."""
    try:
        resource = SYSTEM_RESOURCES[aspect]
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/{resource}",
            extra_headers={"Accept": "application/atom+xml;type=feed"},
        )
        data = parse_scalar.parse(resp.content)
        data["aspect"] = aspect
        return _structured("scalar", data, _obj("system", aspect), raw=resp.text,
                           meta={"row_count": len(data["entries"])})
    except Exception as e:
        return _err(e)


def _element_info_node(node) -> dict:
    attrs = _flat_attribs(node)
    data = {
        "name": attrs.get("name"),
        "type": attrs.get("type"),
        "uri": attrs.get("uri"),
        "properties": {},
        "documentation": None,
        "elements": [],
    }
    for child in node:
        tag = _tag_local(child)
        if tag == "properties":
            for entry in child:
                if _tag_local(entry) != "entry":
                    continue
                key = _flat_attribs(entry).get("key")
                if not key:
                    continue
                value = (entry.text or "").strip()
                if key in data["properties"]:
                    previous = data["properties"][key]
                    if not isinstance(previous, list):
                        previous = [previous]
                    previous.append(value)
                    data["properties"][key] = previous
                else:
                    data["properties"][key] = value
        elif tag == "documentation" and data["documentation"] is None:
            data["documentation"] = (child.text or "").strip()
        elif tag == "elementInfo":
            data["elements"].append(_element_info_node(child))
    return data


def _element_info_result(resp, obj_type: str, name: str, *, meta=None) -> AdtResult:
    root = ET.fromstring(resp.content)
    if _tag_local(root) != "elementInfo":
        raise ParseError("expected an abapsource elementInfo document")
    data = _element_info_node(root)
    return _structured("scalar", data, _obj(obj_type, name), raw=resp.text, meta=meta)


def inspect_element(path: str, object_type: str) -> AdtResult:
    """Resolve repository element properties and nested element metadata."""
    try:
        if not path or not object_type:
            raise ValueError("path and type are required")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/repository/informationsystem/elementinfo",
            params={"path": path, "type": object_type},
            extra_headers={"Accept": "application/vnd.sap.adt.elementinfo+xml, application/xml"},
        )
        return _element_info_result(resp, "element", path)
    except Exception as e:
        return _err(e)


def cds_dependencies(source_name: str, *, add_metrics: bool = False,
                     related: bool = False) -> AdtResult:
    """Read CDS dependency metrics or related-object folders."""
    try:
        source_name = source_name.upper()
        if related:
            url = (f"{_base()}/sap/bc/adt/ddic/ddl/relatedObjects/entity/"
                   f"{_enc(source_name.lower())}")
            params = None
            accept = "application/vnd.sap.adt.ddl.relatedObjects.v1+xml"
        else:
            url = f"{_base()}/sap/bc/adt/ddic/ddl/dependencies/graphdata"
            params = {"ddlsourceName": source_name,
                      "addMetrics": "true" if add_metrics else "false"}
            accept = "application/vnd.sap.adt.ddl.SQLDependencyModel.v2+xml"
        resp = make_adt_request(
            url, params=params, extra_headers={"Accept": accept}, timeout=120,
        )
        result = _element_info_result(resp, "cds", source_name,
                                     meta={"add_metrics": add_metrics, "related": related})
        result.data["source_name"] = source_name
        result.data["limitations"] = [
            "dependency graph is bounded by the ADT response; dynamic references are not proven absent"]
        return result
    except Exception as e:
        return _err(e)


def cds_test_dependencies(source_name: str, *, level: int = 1,
                          with_associations: bool = False,
                          context_package: Optional[str] = None) -> AdtResult:
    """Read ABAP Unit CDS DB-test-double dependency evidence."""
    try:
        source_name = source_name.upper()
        params = {"ddlsourceName": source_name, "dependencyLevel": str(level),
                  "withAssociations": "true" if with_associations else "false"}
        if context_package:
            params["contextPackage"] = context_package.upper()
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/aunit/dbtestdoubles/cds/dependencies",
            params=params,
            extra_headers={"Accept": "application/vnd.sap.adt.aunit.cds.dependencymodel.v1+xml"},
            timeout=120,
        )
        result = _element_info_result(resp, "cds", source_name)
        result.data["source_name"] = source_name

        def check_errors(node):
            if node["name"] == "CDSFRWK_ERRORS" or "CDSFRWK_ERRORS" in node["properties"]:
                if node["properties"]:
                    raise ValueError(str(node["properties"]))
                raise ValueError("CDS dependency service reported CDSFRWK_ERRORS")
            for child in node["elements"]:
                check_errors(child)

        check_errors(result.data)
        return result
    except Exception as e:
        return _err(e)


def cds_test_double_data(source_name: str) -> AdtResult:
    """Read generated CDS test-double input data without generating ABAP."""
    try:
        source_name = source_name.upper()
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/testcodegen/dependencies/doubledata",
            params={"ddlsourceName": source_name},
            extra_headers={"Accept": "application/vnd.sap.adt.codegen.data.v1+xml"},
            timeout=120,
        )
        root = ET.fromstring(resp.content)
        doubles = []
        methods = []
        for node in root.iter():
            if _tag_local(node) == "double":
                attrs = _flat_attribs(node)
                doubles.append({"name": attrs.get("double_name"),
                                "type": attrs.get("double_type")})
            elif _tag_local(node) == "testmethod":
                attrs = _flat_attribs(node)
                methods.append({"name": attrs.get("name"),
                                "text": (node.text or "").strip() or None})
        data = {"source_name": source_name, "doubles": doubles,
                "test_methods": methods, "xml": resp.text, "evidence_gaps": []}
        return _structured("scalar", data, _obj("cds-test-double", source_name),
                           raw=resp.text, meta={"row_count": len(doubles)})
    except Exception as e:
        return _err(e)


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


def get_text_elements(object_type: str, object_name: str,
                     max_chars: int = 100000) -> AdtResult:
    """Read advertised text-element subobjects and their plain-text sources."""
    try:
        resource = {
            "program": "programs",
            "class": "classes",
            "function-group": "functiongroups",
        }[object_type]
        if not 1 <= max_chars <= 200000:
            raise ValueError("max_chars must be between 1 and 200000")
        root_url = (f"{_base()}/sap/bc/adt/textelements/{resource}/"
                    f"{_enc(object_name.lower())}")
        resp = make_adt_request(
            root_url,
            extra_headers={"Accept": "application/vnd.sap.adt.textelements.v1+xml"},
        )
        root = ET.fromstring(resp.content)
        root_attrs = _flat_attribs(root)
        data = {
            "name": root_attrs.get("name") or object_name.upper(),
            "adt_type": root_attrs.get("type"),
            "description": root_attrs.get("description"),
            "parts": [],
            "evidence_gaps": [],
        }
        for node in root.iter():
            if _tag_local(node) != "subobject":
                continue
            attrs = _flat_attribs(node)
            part_name = attrs.get("name") or ""
            if not re.fullmatch(r"[A-Za-z0-9_-]+", part_name):
                data["evidence_gaps"].append(
                    f"skipped text-element part with invalid name {part_name!r}")
                continue
            accept = "*/*"
            for link in node:
                if _tag_local(link) == "link":
                    link_type = _flat_attribs(link).get("type")
                    if link_type and link_type != "text/html":
                        accept = link_type
                        break
            try:
                part_resp = make_adt_request(
                    f"{root_url}/source/{_enc(part_name)}",
                    extra_headers={"Accept": accept},
                )
                source = part_resp.text
                truncated = len(source) > max_chars
                data["parts"].append({
                    "name": part_name,
                    "source": source[:max_chars],
                    "truncated": truncated,
                })
                if truncated:
                    data["evidence_gaps"].append(
                        f"{part_name}: source truncated at {max_chars} characters")
            except Exception as exc:
                error = _err(exc)
                data["parts"].append({"name": part_name, "source": None,
                                       "truncated": False})
                data["evidence_gaps"].append(f"{part_name}: {error.text}")
        return _structured("scalar", data, _obj(object_type, object_name), raw=resp.text,
                           meta={"partial": bool(data["evidence_gaps"]),
                                 "row_count": len(data["parts"])})
    except Exception as e:
        return _err(e)


def get_type_info(type_name: str) -> AdtResult:
    # Domain metadata resource is /ddic/domains/{name} (v2); the old
    # .../source/main path 404s on modern releases. Fall back to the data
    # element only for a genuine 404; the parser reports resolved_as.
    try:
        resp = make_adt_request(f"{_base()}/sap/bc/adt/ddic/domains/{_enc(type_name)}")
        data = parse_scalar.parse(resp.content)
        return _structured("scalar", data, _obj("type", type_name), raw=resp.text)
    except AdtHttpError as e:
        if e.status != 404:
            return _err(e)
    except Exception as e:
        return _err(e)
    try:
        resp = make_adt_request(f"{_base()}/sap/bc/adt/ddic/dataelements/{_enc(type_name)}")
        data = parse_scalar.parse(resp.content)
        return _structured("scalar", data, _obj("type", type_name), raw=resp.text)
    except Exception as e:
        return _err(e)


def get_include(include_name: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_base()}/sap/bc/adt/programs/includes/{_enc(include_name)}/source/main")
        return _source_result(resp, "include", include_name)
    except Exception as e:
        return _err(e)


def get_interface(interface_name: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_base()}/sap/bc/adt/oo/interfaces/{_enc(interface_name)}/source/main")
        return _source_result(resp, "interface", interface_name)
    except Exception as e:
        return _err(e)


def get_transaction(transaction_name: str) -> AdtResult:
    try:
        url = (
            f"{_base()}/sap/bc/adt/repository/informationsystem/objectproperties/values"
            f"?uri=%2Fsap%2Fbc%2Fadt%2Fvit%2Fwb%2Fobject_type%2Ftrant%2Fobject_name%2F{_enc(transaction_name)}"
            f"&facet=package&facet=appl"
        )
        resp = make_adt_request(url)
        data = parse_scalar.parse(resp.content)
        return _structured("scalar", data, _obj("transaction", transaction_name), raw=resp.text)
    except Exception as e:
        return _err(e)


def search_object(query: str, max_results: int = 100) -> AdtResult:
    try:
        url = (
            f"{_base()}/sap/bc/adt/repository/informationsystem/search"
            f"?operation=quickSearch&query={_enc(query)}&maxResults={max_results}"
        )
        resp = make_adt_request(url)
        data = parse_objects.parse(resp.content)
        return _structured("objects", data, _obj("search", query), raw=resp.text)
    except Exception as e:
        return _err(e)


def discovery() -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/discovery",
            extra_headers={"Accept": "application/atomsvc+xml, application/*"},
        )
        data = parse_capabilities.parse(resp.content)
        return _structured("capabilities", data,
                           {"type": "discovery", "name": None}, raw=resp.text)
    except Exception as e:
        return _err(e)


def coverage() -> AdtResult:
    """Coverage report (raw text for the CLI; structured data in .data)."""
    result = discovery()
    if result.is_error:
        return result
    report = coverage_lib.compute_coverage(result.data["collections"])
    return AdtResult(
        kind="raw",
        data=report,
        text=coverage_lib.render_text(report),
    )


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


def get_cds_view(name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/ddic/ddl/sources/{_enc(name)}/source/main"
        )
        return _source_result(resp, "cds-view", name)
    except Exception as e:
        return _err(e)


def get_type_group(name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/ddic/typegroups/{_enc(name)}/source/main"
        )
        return _source_result(resp, "type-group", name)
    except Exception as e:
        return _err(e)


def where_used(
    object_type: str,
    object_name: str,
    max_results: int = 50,
    group: Optional[str] = None,
    *, object_uri: Optional[str] = None,
) -> AdtResult:
    # New POST-only usageReferences resource. Per the abap-adt-api reference
    # implementation the uri query parameter is the RELATIVE, lower-case
    # object URI and both content types are application/*.
    usage_body = (
        '<?xml version="1.0" encoding="ASCII"?>'
        '<usagereferences:usageReferenceRequest '
        'xmlns:usagereferences="http://www.sap.com/adt/ris/usageReferences">'
        '<usagereferences:affectedObjects/>'
        '</usagereferences:usageReferenceRequest>'
    ).encode("utf-8")
    try:
        uri = (_adt_uri(object_uri) if object_uri else
               get_object_uri(object_type, object_name, group=group)).lower()
        try:
            resp = make_adt_request(
                f"{_base()}/sap/bc/adt/repository/informationsystem/usageReferences",
                method="POST",
                params={"uri": uri},
                data=usage_body,
                extra_headers={"Content-Type": "application/*", "Accept": "application/*"},
                timeout=120,
            )
        except AdtHttpError as e:
            # Older releases: the legacy GET whereused resource.
            if e.status not in (404, 405):
                raise
            resp = make_adt_request(
                f"{_base()}/sap/bc/adt/repository/informationsystem/whereused",
                params={"uri": f"{_base()}{uri}", "maxResults": max_results},
                extra_headers={
                    "Accept": (
                        "application/vnd.sap.adt.repository.informationsystem.whereused+xml"
                    )
                },
            )
        data = parse_objects.parse(resp.content)
        count = len(data["objects"])
        data["objects"] = data["objects"][:max_results]
        return _structured("objects", data, _obj(object_type, object_name), raw=resp.text,
                           meta={"limit": max_results, "limit_reached": count >= max_results,
                                 "truncated": count > max_results})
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


def type_hierarchy(source_uri: str, source: str, *, line: int, column: int,
                   super_types: bool = False) -> AdtResult:
    """Calculate subtypes/supertypes at one source position without saving."""
    try:
        parsed = urlsplit(source_uri)
        if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment
                or not parsed.path.startswith("/sap/bc/adt/")):
            raise ValueError("source_uri must be a relative ADT source path without query/fragment")
        if line < 1 or column < 0 or not source or len(source) > 2_000_000:
            raise ValueError("line >= 1, column >= 0 and a non-empty bounded source are required")
        direction = "superTypes" if super_types else "subTypes"
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/abapsource/typehierarchy", method="POST",
            params={"uri": f"{parsed.path}#start={line},{column}", "type": direction},
            data=source.encode("utf-8"),
            extra_headers={"Content-Type": "text/plain; charset=utf-8",
                           "Accept": "application/*"},
            timeout=120, retry_csrf=False, allow_redirects=False)
        entries = []
        if resp.text.strip():
            root = ET.fromstring(resp.content)
            entries = [_flat_attribs(node) for node in root.iter()
                       if _tag_local(node) == "entry"]
        data = {"uri": parsed.path, "line": line, "column": column,
                "direction": direction, "entries": entries, "xml": resp.text,
                "empty_response": not resp.text.strip(),
                "limitations": ["hierarchy evidence is limited to the selected source position"]}
        return _structured("scalar", data, _obj("type-hierarchy", parsed.path), raw=resp.text,
                           meta={"row_count": len(entries)})
    except Exception as e:
        return _err(e)


def format_source(source: str, *, with_diff: bool = False) -> AdtResult:
    """Ask SAP to format a source buffer; no object lock, save or activation."""
    try:
        if not source.strip():
            raise ValueError("source must not be empty")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/abapsource/prettyprinter",
            method="POST", data=source.encode("utf-8"),
            extra_headers={"Content-Type": "text/plain; charset=utf-8",
                           "Accept": "text/plain"},
            timeout=60, retry_csrf=False, allow_redirects=False,
        )
        data = parse_source.parse(resp.content)
        if with_diff:
            formatted = data["source"]
            changed = formatted != source
            patch = "".join(difflib.unified_diff(
                source.splitlines(True), formatted.splitlines(True),
                fromfile="original", tofile="formatted"))
            diff_data = {
                "comparison": {"from": "original", "to": "formatted"},
                "diffs": [{"from_uri": "original", "to_uri": "formatted",
                            "changed": changed, "diff": patch}],
                "evidence_gaps": [],
            }
            return _structured("diff", diff_data, _obj("formatted-source", "buffer"),
                               raw=resp.text)
        return _structured("source", data, _obj("formatted-source", "buffer"))
    except Exception as e:
        return _err(e)


def formatter_settings() -> AdtResult:
    """Read the configured ABAP Pretty Printer settings."""
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/abapsource/prettyprinter/settings",
            extra_headers={"Accept": "application/vnd.sap.adt.ppsettings.v4+xml, application/xml"},
        )
        root = ET.fromstring(resp.content)
        return _structured("scalar", _flat_attribs(root),
                           _obj("formatter-settings", "current"), raw=resp.text)
    except Exception as e:
        return _err(e)


def preview_metadata(kind: str, object_name: str) -> AdtResult:
    """Read CDS/DDIC preview column and parameter metadata without fetching rows."""
    try:
        if kind not in ("cds", "ddic"):
            raise ValueError("preview kind must be cds or ddic")
        name = object_name.upper()
        if not re.fullmatch(r"(?:/[A-Z0-9_]+/)?[A-Z][A-Z0-9_]*", name):
            raise ValueError("object name must be a plain ABAP/CDS identifier")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/datapreview/{kind}/{_enc(name)}/metadata",
            extra_headers={"Accept": "application/vnd.sap.adt.datapreview.table.v1+xml"},
            timeout=60)
        root = ET.fromstring(resp.content)
        columns = []
        parameters = []
        for node in root.iter():
            if _tag_local(node) == "columns":
                metadata = next((child for child in node if _tag_local(child) == "metadata"), None)
                if metadata is not None:
                    columns.append(_flat_attribs(metadata))
            elif _tag_local(node) == "parameters":
                values = {_tag_local(child): (child.text or "").strip()
                          for child in node if not len(child)}
                if values:
                    parameters.append({
                        "name": values.get("paramName"),
                        "camel_case_name": values.get("paramCamelCaseName"),
                        "type": values.get("paramType"),
                        "value": values.get("paramValue"),
                        "native_type": values.get("paramNativeType"),
                        "length": values.get("paramLength"),
                    })
        simple = {_tag_local(child): (child.text or "").strip()
                  for child in root if not len(child)}
        data = {"name": simple.get("name"), "cds_entity_name": simple.get("cdsEntityName"),
                "total_rows": simple.get("totalRows"), "columns": columns,
                "parameters": parameters, "xml": resp.text}
        return _structured("scalar", data, _obj(kind + "-preview-metadata", name),
                           raw=resp.text, meta={"row_count": len(columns)})
    except Exception as e:
        return _err(e)


def preview_data(kind: str, object_name: str, *, top: int = 20,
                 parameters: Optional[dict] = None) -> AdtResult:
    """Preview one validated CDS/DDIC object through bounded SELECT-only SQL."""
    try:
        if kind not in ("cds", "ddic"):
            raise ValueError("preview kind must be cds or ddic")
        if not 1 <= top <= 100:
            raise ValueError("top must be between 1 and 100")
        name = object_name.upper()
        if not re.fullmatch(r"(?:/[A-Z0-9_]+/)?[A-Z][A-Z0-9_]*", name):
            raise ValueError("object name must be a plain ABAP/CDS identifier")
        parameters = parameters or {}
        if parameters and kind != "cds":
            raise ValueError("parameters are supported only for CDS previews")
        assignments = []
        for param, value in parameters.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", param):
                raise ValueError("CDS parameter name must be a plain SQL identifier")
            value = str(value)
            if len(value) > 256 or any(ord(ch) < 32 for ch in value):
                raise ValueError("CDS parameter values must be bounded single-line literals")
            literal = value.replace("'", "''")
            assignments.append(f"{param.upper()} = '{literal}'")
        sql = f"SELECT * FROM {name}"
        if assignments:
            sql += "( " + ", ".join(assignments) + " )"
        result = run_sql(sql, max_rows=top)
        if not result.is_error:
            result.object = _obj(kind, name)
            result.meta = {**(result.meta or {}), "preview_kind": kind,
                           "parameter_names": sorted(parameters)}
        return result
    except Exception as e:
        return _err(e)


def list_transports(user: str = "", status: str = "D") -> AdtResult:
    # New transport-organizer tree resource (the legacy /cts/transports
    # worklist document returns 406 on modern releases).
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/cts/transportrequests",
            extra_headers={
                "Accept": "application/vnd.sap.adt.transportorganizertree.v1+xml"
            },
        )
        data = parse_records.parse(resp.content)
        records = data["transports"]
        # --user/--status stay supported via client-side filtering.
        if user:
            records = [t for t in records if (t.get("owner") or "").upper() == user.upper()]
        if status:
            records = [t for t in records if (t.get("status") or "").upper() == status.upper()]
        return _structured("records", {"transports": records}, None, raw=resp.text)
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


def _dump_uri(value: str) -> str:
    if "/" in value:
        target = _adt_uri(_navigation_target(value))
        parsed = urlsplit(target)
        match = re.fullmatch(r"/sap/bc/adt/runtime/dump/([^/]+)(?:/formatted|/summary)?",
                             parsed.path)
        if not match or parsed.query:
            raise ValueError("Expected a dump ID or same-system runtime dump URI")
        identifier = unquote(match[1])
    else:
        identifier = unquote(value)
    if (not identifier or len(identifier) > 512 or identifier in (".", "..")
            or not re.fullmatch(r"[A-Za-z0-9_ .:-]+", identifier)):
        raise ValueError("Invalid runtime dump ID")
    return "/sap/bc/adt/runtime/dump/" + _enc(identifier)


def get_dump(identifier: str, max_chars: int = 20000) -> AdtResult:
    """GET one dump's metadata and formatted evidence, with explicit ST22 fallback."""
    try:
        _limit(max_chars, 200000)
        uri = _dump_uri(identifier)
        data = {
            "id": unquote(uri.rsplit("/", 1)[1]), "uri": uri,
            "detail_available": False, "fallback": "ST22", "header": {},
            "termination": {"uri": None, "line": None},
            "sections": [], "text": None, "source": [], "stack": [],
            "evidence_gaps": [],
        }
        raw = None
        try:
            resp = _read_adt(uri, extra_headers={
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
                resp = _read_adt(uri + "/formatted",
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
        return _structured("dumps", data, {"type": "dump", "uri": uri}, raw=raw, meta={
            "partial": bool(data["evidence_gaps"]), "max_chars": max_chars,
        })
    except Exception as e:
        return _err(e)


def _limit(value: int, maximum: int = 500) -> None:
    if not 1 <= value <= maximum:
        raise ValueError(f"Limit must be between 1 and {maximum}")


def list_feeds() -> AdtResult:
    """GET /feeds: catalog with advertised FQL schemas and variants."""
    try:
        resp = _read_adt("/sap/bc/adt/feeds",
                         extra_headers={"Accept": "application/atom+xml;type=feed"})
        return _structured("feeds", parse_feeds.parse(resp.content), None, raw=resp.text)
    except Exception as e:
        return _err(e)


def query_feed(uri: str, query: str = "", max_results: int = 20,
               page_uri: Optional[str] = None) -> AdtResult:
    """GET an advertised feed, one bounded page; never evaluate feed content."""
    try:
        _limit(max_results)
        catalog = list_feeds()
        if catalog.is_error:
            return catalog
        uri = _adt_uri(uri)
        entry = next(
            (e for e in catalog.data["entries"]
             if _adt_uri(e["content_uri"] or e["id"]) == uri), None
        )
        if entry is None:
            raise ValueError("Feed URI must be advertised by list-feeds")
        if entry.get("schema", {}).get("query_required") and not (query or page_uri):
            raise ValueError("This feed requires --query (see list-feeds schema)")
        target = _adt_uri(page_uri) if page_uri else uri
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
        resp = _read_adt(target, params=params,
                         extra_headers={"Accept": "application/atom+xml;type=feed"})
        data = parse_feeds.parse(resp.content)
        received = len(data["entries"])
        data["entries"] = data["entries"][:max_results]
        # Some feeds exceed $top when timestamps tie. Advancing their cursor
        # after clipping could skip unseen entries, so require a larger retry.
        if received > max_results:
            data["next_uri"] = None
        elif data["next_uri"]:
            data["next_uri"] = _adt_uri(data["next_uri"], target)
        return _structured("feeds", data, None, raw=resp.text, meta={
            "limit": max_results, "received": received,
            "truncated": received > max_results,
            "has_more": bool(data["next_uri"]) or received > max_results,
            "continuation_may_overlap": bool(page_uri),
            **({"hint": "Server exceeded the limit; rerun this page with a larger --max-results before advancing"}
               if received > max_results else {}),
        })
    except Exception as e:
        return _err(e)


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
        return (f"/sap/bc/adt/functions/groups/{_enc(group.lower())}"
                f"/fmodules/{_enc(name.lower())}")
    if object_type not in roots:
        raise ValueError(f"Unsupported history object type: {object_type}")
    return f"/sap/bc/adt/{roots[object_type]}/{_enc(name.lower())}"


def _version_streams(uri: str) -> list[dict]:
    """Discover each include's versions and corresponding current source."""
    root = parse_xml(_read_adt(uri).content)
    streams = []
    seen = set()
    for container in root.iter():
        children = list(container)
        for link in children:
            if (localname(link.tag) != "link"
                    or attr(link, "rel") != "http://www.sap.com/adt/relations/versions"):
                continue
            history = _adt_uri(attr(link, "href") or "", uri.rstrip("/") + "/")
            if history in seen:
                continue
            source = next(
                (n for n in children if localname(n.tag) == "link"
                 and attr(n, "rel") == "http://www.sap.com/adt/relations/source"
                 and attr(n, "type") == "text/plain"), None
            )
            # DDIC objects expose versions on the metadata representation.
            source_uri = (_adt_uri(attr(source, "href"), uri.rstrip("/") + "/")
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
    streams = _version_streams(uri)
    for stream in streams:
        try:
            resp = _read_adt(stream["history_uri"],
                             extra_headers={"Accept": "application/atom+xml;type=feed"})
            data = parse_versions.parse(resp.content)
            if data["next_uri"] or len(data["versions"]) > max_results:
                gaps.append({**stream, "reason": "History is incomplete (pagination or limit)"})
            for version in data["versions"][:max_results]:
                if not version["content_uri"]:
                    raise ParseError("Historical version has no content URI")
                version["content_uri"] = _adt_uri(
                    version["content_uri"], stream["history_uri"]
                )
                versions.append({**version, **stream})
        except Exception as e:
            result = _err(e)
            gaps.append({**stream, "reason": result.text, "code": result.error_code})
    return {"versions": versions, "streams": streams, "evidence_gaps": gaps}


def get_versions(object_type: str, name: str, group: Optional[str] = None,
                 max_results: int = 100) -> AdtResult:
    """Read advertised per-part Atom version lists; never infer empty history."""
    try:
        _limit(max_results)
        uri = _history_object_uri(object_type, name, group)
        data = _history_for_uri(uri, max_results)
        return _structured("versions", data, _obj(object_type, name),
                           meta={"partial": bool(data["evidence_gaps"]),
                                 "limit_per_part": max_results})
    except Exception as e:
        return _err(e)


def _version_content_uri(uri: str) -> str:
    uri = _adt_uri(uri)
    parsed = urlsplit(uri)
    if parsed.query or not re.fullmatch(
        r"/sap/bc/adt/.+/versions/[^/]+/[^/]+/content", parsed.path
    ):
        raise ValueError("Use an opaque content_uri returned by get-versions")
    return uri


def get_version_source(uri: str) -> AdtResult:
    """GET a historical content URI returned by get-versions."""
    try:
        uri = _version_content_uri(uri)
        resp = _read_adt(uri)
        return _source_result(resp, "version", uri)
    except Exception as e:
        return _err(e)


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
        from_uri, to_uri = _version_content_uri(from_uri), _version_content_uri(to_uri)
        before = _read_adt(from_uri).text
        after = _read_adt(to_uri).text
        return _structured("diff", {
            "diffs": [_source_diff(before, after, from_uri, to_uri, context)],
            "evidence_gaps": [], "comparison": "explicit-version-content",
        }, None)
    except Exception as e:
        return _err(e)


def _transport_detail(trkorr: str) -> tuple[requests.Response, dict]:
    if not _valid_trkorr(trkorr):
        raise ValueError("Invalid transport number")
    try:
        resp = _read_adt(f"/sap/bc/adt/cts/transportrequests/{_enc(trkorr.upper())}",
                         extra_headers={"Accept": "application/vnd.sap.adt.transportorganizer.v1+xml"})
    except AdtHttpError as e:
        if e.status == 400 and "does not exist in system" in str(e).lower():
            raise AdtHttpError(str(e), status=404) from None
        raise
    data = parse_records.parse_single_request(resp.content)
    root = parse_xml(resp.content)
    if not any(localname(n.tag) in ("all_objects", "abap_object") for n in root.iter()):
        raise ParseError("Transport response has no recognized object collection")
    objects, seen = [], set()
    for node in root.iter():
        if localname(node.tag) != "abap_object" or attr(node, "pgmid") == "CORR":
            continue
        pgmid, typ, name = (attr(node, k) for k in ("pgmid", "type", "name"))
        if not all((pgmid, typ, name)):
            raise ParseError("Transport object lacks pgmid/type/name")
        key = (pgmid, typ, name)
        if key in seen:
            continue
        seen.add(key)
        objects.append({"pgmid": pgmid, "type": typ, "name": name,
                        "wbtype": attr(node, "wbtype")})
    data["objects"] = objects
    return resp, data


def get_transport(trkorr: str) -> AdtResult:
    """Read a request/task and its object entries from Transport Organizer."""
    try:
        resp, data = _transport_detail(trkorr)
        return _structured("records", data, _obj("transport", trkorr), raw=resp.text)
    except Exception as e:
        return _err(e)


def diff_transport(trkorr: str, max_objects: int = 50, context: int = 3) -> AdtResult:
    """Diff request objects without substituting active code for released snapshots."""
    try:
        _limit(max_objects)
        if not 0 <= context <= 100:
            raise ValueError("Context must be between 0 and 100")
        _, detail = _transport_detail(trkorr)
        request = detail["transport"]
        if request["status"] not in ("D", "R"):
            raise ValueError("Only modifiable (D) or released (R) requests are supported")
        related = {trkorr.upper()} | {t["trkorr"] for t in request["tasks"]}
        diffs, gaps = [], []
        objects = detail["objects"]
        if len(objects) > max_objects:
            gaps.append({"reason": "Object limit reached", "omitted": len(objects) - max_objects})
        seen_uris = set()
        for obj in objects[:max_objects]:
            try:
                ref = _read_adt("/sap/bc/adt/cts/transportrequests/reference", params={
                    "tr_number": trkorr.upper(), "pgmid": obj["pgmid"],
                    "obj_name": obj["name"], "obj_wbtype": obj["type"],
                })
                link = next(
                    (n for n in parse_xml(ref.content).iter()
                     if attr(n, "rel") == "http://www.sap.com/cts/relations/objecturi"), None
                )
                if link is None or not attr(link, "href"):
                    raise ParseError("Transport object has no readable ADT object URI")
                reference = urlsplit(attr(link, "href"))
                # Method references carry source positions; class source views
                # share the parent object's per-include history.
                if re.fullmatch(r"/sap/bc/adt/oo/(classes|interfaces)/[^/]+/source/main",
                                reference.path):
                    uri = _adt_uri(reference.path.removesuffix("/source/main"))
                else:
                    uri = _adt_uri(attr(link, "href"))
                if uri in seen_uris:
                    continue
                seen_uris.add(uri)
                history = _history_for_uri(uri, 500)
                for gap in history["evidence_gaps"]:
                    gaps.append({"object": obj, **gap})
                incomplete = {g["history_uri"] for g in history["evidence_gaps"]}
                for stream in history["streams"]:
                    if stream["history_uri"] in incomplete:
                        continue
                    versions = [v for v in history["versions"]
                                if v["history_uri"] == stream["history_uri"]]
                    stored = [v for v in versions if not v["is_active"]]
                    target = None
                    if request["status"] == "R":
                        target = next(
                            (v for v in stored if related.intersection(v["transports"])), None
                        )
                        if target is None:
                            gaps.append({"object": obj, "part": stream["part"],
                                         "reason": "No stored version attributable to this released request; active 00000 is not a snapshot"})
                            continue
                        stored = stored[stored.index(target) + 1:]
                    baseline = next(
                        (v for v in stored if not related.intersection(v["transports"])), None
                    )
                    if baseline is None:
                        gaps.append({"object": obj, "part": stream["part"],
                                     "reason": "No previous stored baseline; cannot infer a new object or unchanged source"})
                        continue
                    before_uri = _version_content_uri(baseline["content_uri"])
                    active = next((v for v in versions if v["is_active"]), None)
                    if target:
                        after_uri = _version_content_uri(target["content_uri"])
                    elif active:
                        after_uri = _version_content_uri(active["content_uri"])
                    else:
                        after_uri = stream["source_uri"]
                    diff = _source_diff(
                        _read_adt(before_uri).text, _read_adt(after_uri).text,
                        before_uri, after_uri, context,
                    )
                    diffs.append({**diff, "object": obj, "part": stream["part"],
                                  "baseline_version": baseline["version"],
                                  "target_version": target["version"] if target else "active"})
            except Exception as e:
                result = _err(e)
                gaps.append({"object": obj, "reason": result.text, "code": result.error_code})
        return _structured("diff", {
            "transport": request,
            "comparison": ("released-request-vs-previous-stored-version"
                           if request["status"] == "R"
                           else "current-active-vs-previous-stored-version (not an exact transport snapshot)"),
            "objects": objects, "diffs": diffs, "evidence_gaps": gaps,
        }, _obj("transport", trkorr), meta={
            "partial": bool(gaps), "total_objects": len(objects),
            "objects_attempted": min(len(objects), max_objects),
            "changed_parts": sum(d["changed"] for d in diffs),
        })
    except Exception as e:
        return _err(e)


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


def create_transport(
    package: str,
    description: str,
    ref: str,
) -> AdtResult:
    # Verified 2026-09-17 on S/4HANA 2021 / Basis 7.56: request creation is
    # the ABAP-serialized CreateCorrectionRequest (ASX body of
    # DEVCLASS/REQUEST_TEXT/REF/OPERATION), not a CTS resource document.
    # The legacy cts:transportRequest+xml shape returns 400
    # ExceptionDataTypeNotFound ("No data type found in content type").
    # DEVCLASS + REF is the only measured working combination (both
    # required); "$TMP" creates a local, non-releasable request; the body
    # is text/plain "/com.sap.cts/object_record/<TRKORR>".
    try:
        package = (package or "").strip()
        description = (description or "").strip()
        ref = (ref or "").strip()
        if not package or not description or not ref:
            raise ValueError(
                "create-transport requires --package, --description and --ref"
            )
        if not ref.startswith("/sap/bc/adt/"):
            raise ValueError(
                f"--ref must be a relative ADT object URI (got {ref!r})"
            )
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<asx:abap xmlns:asx="http://www.sap.com/abapxml" version="1.0">'
            "<asx:values><DATA>"
            f"<DEVCLASS>{_xattr(package)}</DEVCLASS>"
            f"<REQUEST_TEXT>{_xattr(description)}</REQUEST_TEXT>"
            f"<REF>{_xattr(ref)}</REF>"
            "<OPERATION>I</OPERATION>"
            "</DATA></asx:values>"
            "</asx:abap>"
        ).encode("utf-8")
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/cts/transports",
            method="POST",
            data=body,
            extra_headers={
                "Accept": "text/plain",
                "Content-Type": (
                    "application/vnd.sap.as+xml; charset=UTF-8; "
                    "dataname=com.sap.adt.CreateCorrectionRequest"
                ),
            },
        )
        trkorr = (resp.text or "").strip().rstrip("/").rsplit("/", 1)[-1]
        if not _valid_trkorr(trkorr):
            return _err(ValueError(
                f"Transport creation returned an unreadable TRKORR: "
                f"{(resp.text or '').strip()[:120]!r}"
            ))
        return AdtResult(text=f"Created transport: {trkorr}")
    except Exception as e:
        return _err(e)


def _valid_trkorr(trkorr: str) -> bool:
    t = (trkorr or "").upper()
    return bool(re.fullmatch(r"[A-Z][A-Z0-9_]{9}", t))


_TRANSPORT_MEDIA_TYPE = "application/vnd.sap.adt.transportorganizer.v1+xml"


def _read_transport_resource(trkorr: str):
    if not _valid_trkorr(trkorr):
        raise ValueError(f"Invalid transport number: {trkorr}")
    number = trkorr.upper()
    resp = make_adt_request(
        f"{_base()}/sap/bc/adt/cts/transportrequests/{_enc(number)}",
        extra_headers={"Accept": _TRANSPORT_MEDIA_TYPE},
    )
    return resp, parse_records.parse_transport_resource(resp.content, number)


def _transport_save_xml(current: dict, *, description: str,
                        long_description: str) -> bytes:
    tag = "task" if current["kind"] == "task" else "request"
    lines = long_description.split("\n") if long_description else []
    line_xml = "".join(
        f'<tm:long_desc_line tm:long_desc_text="{_xattr(line)}" />'
        for line in lines
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm">'
        f'<tm:{tag} tm:number="{_xattr(current["trkorr"])}" '
        f'tm:desc="{_xattr(description)}" '
        f'tm:target="{_xattr(current["target"])}" '
        f'tm:cts_project="{_xattr(current["cts_project"])}">'
        f'<tm:long_desc>{line_xml}</tm:long_desc>'
        f'</tm:{tag}></tm:root>'
    ).encode("utf-8")


def _transport_update_incomplete(number: str, detail: str) -> AdtResult:
    return AdtResult(
        text=f"Transport {number} update outcome is unverified: {detail}",
        is_error=True, error_code=errors.WRITE_INCOMPLETE,
        hint="Inspect the request in SE09/SE10 before repeating the update; "
             "do not retry blindly.",
    )


def update_transport(trkorr: str, *, description: Optional[str] = None,
                     long_description: Optional[str] = None,
                     owner: Optional[str] = None,
                     target: Optional[str] = None,
                     cts_project: Optional[str] = None,
                     dry_run: bool = False) -> AdtResult:
    try:
        if description is not None and not description.strip():
            raise ValueError("Transport description cannot be empty")
        if owner is not None and not owner.strip():
            raise ValueError("Transport owner cannot be empty")
        if all(v is None for v in (description, long_description, owner,
                                   target, cts_project)):
            raise ValueError("Specify at least one transport field to update")
        action_groups = sum((
            description is not None or long_description is not None,
            owner is not None,
            target is not None,
            cts_project is not None,
        ))
        if action_groups > 1:
            raise ValueError(
                "Description/long-description, owner, target and CTS project "
                "are separate update actions; specify only one group per call"
            )

        try:
            resp, current = _read_transport_resource(trkorr)
        except AdtHttpError as e:
            if _transport_absent_error(e):
                return _transport_not_found(e)
            raise
        if current["kind"] == "task" and (target is not None or cts_project is not None):
            raise ValueError("Target and CTS project can only be changed on a request")
        changes = {}
        if description is not None:
            changes["description"] = description
        if long_description is not None:
            changes["long_description"] = long_description
        if owner is not None:
            changes["owner"] = owner.strip().upper()
        if target is not None:
            changes["target"] = target
        if cts_project is not None:
            changes["cts_project"] = cts_project

        if dry_run:
            return _structured(
                "records", {"transport": current},
                {"type": "transport", "name": current["trkorr"]},
                raw=resp.text,
                meta={"dry_run": True, "action": "update",
                      "changes": changes},
            )

        expected = dict(current)
        expected.update(changes)
        if owner is not None:
            body = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" '
                f'tm:number="{_xattr(current["trkorr"])}" '
                f'tm:targetuser="{_xattr(expected["owner"])}" '
                'tm:useraction="changeowner"/>'
            ).encode("utf-8")
        elif target is not None:
            body = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" '
                f'tm:number="{_xattr(current["trkorr"])}" '
                'tm:useraction="changetarget">'
                f'<tm:request tm:number="{_xattr(current["trkorr"])}" '
                f'tm:target="{_xattr(expected["target"])}"/>'
                '</tm:root>'
            ).encode("utf-8")
        elif cts_project is not None:
            body = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" '
                f'tm:number="{_xattr(current["trkorr"])}" '
                'tm:useraction="changeproject">'
                f'<tm:request tm:number="{_xattr(current["trkorr"])}" '
                f'tm:cts_project="{_xattr(expected["cts_project"])}"/>'
                '</tm:root>'
            ).encode("utf-8")
        else:
            body = _transport_save_xml(
                current,
                description=expected["description"],
                long_description=expected["long_description"],
            )
        headers = {"Accept": _TRANSPORT_MEDIA_TYPE,
                   "Content-Type": _TRANSPORT_MEDIA_TYPE}
        if resp.headers.get("ETag"):
            headers["If-Match"] = resp.headers["ETag"]
        # A failed PUT is not proof that nothing changed (the save branch
        # updates several fields in sequence). Always read back once; the
        # readback decides between "SAP rejected, nothing changed" and an
        # unverified/partial outcome.
        put_error = None
        try:
            make_adt_request(
                f"{_base()}/sap/bc/adt/cts/transportrequests/"
                f"{_enc(current['trkorr'])}",
                method="PUT", data=body, extra_headers=headers,
            )
        except Exception as e:
            put_error = e

        try:
            read_resp, after = _read_transport_resource(current["trkorr"])
        except Exception as e:
            return _transport_update_incomplete(
                current["trkorr"],
                f"{put_error or 'write'}; readback failed: {e}")
        fully_applied = all(
            after.get(field) == expected[field] for field in changes)
        if fully_applied:
            # Readback confirms every requested value even if the PUT errored.
            return _structured(
                "records", {"transport": after},
                {"type": "transport", "name": after["trkorr"]},
                raw=read_resp.text,
                meta={"dry_run": False, "action": "update",
                      "changed_fields": sorted(changes), "verified": True,
                      **({"put_error": str(put_error)} if put_error is not None else {})},
            )
        nothing_changed = all(
            after.get(field) == current.get(field) for field in changes)
        if put_error is not None and nothing_changed:
            # Readback proves the rejected call changed nothing.
            return _err(put_error)
        return _transport_update_incomplete(
            current["trkorr"],
            f"{put_error or 'write accepted'}; readback shows "
            f"{'no' if nothing_changed else 'partial'} change")
    except Exception as e:
        return _err(e)


def _object_position_key(position: str) -> str:
    value = (position or "").strip()
    return str(int(value)) if value.isdigit() else value.upper()


def _select_transport_objects(current: dict, specs) -> list[dict]:
    if not specs:
        raise ValueError("Specify at least one --object PGMID:TYPE:NAME[:POSITION]")
    selected = []
    seen = set()
    for spec in specs:
        parts = (spec or "").split(":")
        if len(parts) not in (3, 4) or not all(p.strip() for p in parts[:3]):
            raise ValueError(
                f"Invalid object spec {spec!r}; expected PGMID:TYPE:NAME[:POSITION]")
        pgmid, obj_type, name = (p.strip().upper() for p in parts[:3])
        position = parts[3].strip() if len(parts) == 4 else None
        matches = [
            obj for obj in current["objects"]
            if (obj["pgmid"].upper(), obj["type"].upper(), obj["name"].upper())
            == (pgmid, obj_type, name)
        ]
        if position is not None:
            wanted_position = _object_position_key(position)
            matches = [obj for obj in matches
                       if _object_position_key(obj["position"]) == wanted_position]
        if not matches:
            where = f" at position {position}" if position else ""
            task_hint = (
                " If the entry belongs to a task inside this request, rerun "
                "with that task number."
                if current["kind"] == "request" else ""
            )
            raise ValueError(
                f"Object {pgmid}:{obj_type}:{name}{where} is not assigned "
                f"to {current['trkorr']}.{task_hint}")
        if len(matches) > 1:
            raise ValueError(
                f"Object {pgmid}:{obj_type}:{name} has multiple entries; "
                "specify the required :POSITION")
        obj = matches[0]
        identity = (obj["pgmid"], obj["type"], obj["name"], obj["position"])
        if identity in seen:
            raise ValueError(f"Duplicate object selection: {spec}")
        seen.add(identity)
        selected.append(obj)
    return selected


def _transport_remove_body(trkorr: str, objects: list[dict]) -> bytes:
    entries = "".join(
        '<tm:abap_object '
        f'tm:pgmid="{_xattr(o["pgmid"])}" '
        f'tm:type="{_xattr(o["type"])}" '
        f'tm:name="{_xattr(o["name"])}" '
        f'tm:position="{_xattr(o["position"])}"/>'
        for o in objects
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" '
        f'tm:number="{_xattr(trkorr)}" tm:useraction="removeobject">'
        f'<tm:request>{entries}</tm:request></tm:root>'
    ).encode("utf-8")


def remove_transport_objects(trkorr: str, object_specs, *,
                             dry_run: bool = False) -> AdtResult:
    try:
        try:
            resp, current = _read_transport_resource(trkorr)
        except AdtHttpError as e:
            if _transport_absent_error(e):
                return _transport_not_found(e)
            raise
        selected = _select_transport_objects(current, object_specs)
    except Exception as e:
        return _err(e)

    number = current["trkorr"]
    if dry_run:
        return _structured(
            "records", {"transport": current, "remove_objects": selected},
            {"type": "transport", "name": number}, raw=resp.text,
            meta={"dry_run": True, "action": "remove-object"},
        )

    headers = {"Accept": _TRANSPORT_MEDIA_TYPE,
               "Content-Type": _TRANSPORT_MEDIA_TYPE}
    if resp.headers.get("ETag"):
        headers["If-Match"] = resp.headers["ETag"]
    put_error = None
    try:
        make_adt_request(
            f"{_base()}/sap/bc/adt/cts/transportrequests/{_enc(number)}",
            method="PUT", data=_transport_remove_body(number, selected),
            extra_headers=headers,
        )
    except Exception as e:
        put_error = e

    try:
        _, after = _read_transport_resource(number)
    except Exception as e:
        return AdtResult(
            text=f"Object removal readback failed for {number}: {e}",
            is_error=True, error_code=errors.WRITE_INCOMPLETE,
            data={"trkorr": number, "requested": selected,
                  "deleted": None, "remaining": None},
            hint="Deletion state is unknown. Read the request in SE09/SE10 "
                 "before retrying; do not repeat the whole list blindly.",
        )

    remaining = []
    deleted = []
    for obj in selected:
        still_present = any(
            (now["pgmid"], now["type"], now["name"], now["position"])
            == (obj["pgmid"], obj["type"], obj["name"], obj["position"])
            for now in after["objects"]
        )
        (remaining if still_present else deleted).append(obj)

    data = {"trkorr": number, "deleted": deleted, "remaining": remaining}
    if not remaining:
        return _structured(
            "scalar", data, {"type": "transport", "name": number},
            meta={"action": "remove-object", "verified": True,
                  **({"put_error": str(put_error)} if put_error else {})},
        )
    if not deleted and put_error is not None:
        decision = errors.classify(put_error)
        return AdtResult(
            text=decision.message, is_error=True, error_code=decision.code,
            http_status=decision.http_status, hint=decision.hint, data=data,
        )
    return AdtResult(
        text=f"Partial or unverified object removal for {number}: "
             f"{len(deleted)} removed, {len(remaining)} remain",
        is_error=True, error_code=errors.WRITE_INCOMPLETE, data=data,
        hint="Some object records may have been removed. Inspect "
             "data.deleted/data.remaining and SE09/SE10 before retrying only "
             "the remaining entries.",
    )


def _transport_absent_error(exc: AdtHttpError) -> bool:
    return exc.status == 404 or (
        exc.status == 400 and "does not exist in system" in str(exc).lower()
    )


def _transport_not_found(exc: AdtHttpError) -> AdtResult:
    return AdtResult(
        text=str(exc), is_error=True, error_code=errors.OBJECT_NOT_FOUND,
        http_status=404, hint=errors.DEFAULT_HINTS[errors.OBJECT_NOT_FOUND],
    )


def delete_transport(trkorr: str, *, dry_run: bool = False) -> AdtResult:
    try:
        resp, current = _read_transport_resource(trkorr)
    except AdtHttpError as e:
        return _transport_not_found(e) if _transport_absent_error(e) else _err(e)
    except Exception as e:
        return _err(e)

    number = current["trkorr"]
    if dry_run:
        return _structured(
            "records", {"transport": current},
            {"type": "transport", "name": number}, raw=resp.text,
            meta={"dry_run": True, "action": "delete"},
        )

    try:
        make_adt_request(
            f"{_base()}/sap/bc/adt/cts/transportrequests/{_enc(number)}",
            method="DELETE", extra_headers={"Accept": "application/*"},
        )
    except Exception as e:
        return AdtResult(
            text=f"Delete outcome for transport {number} is unknown: {e}",
            is_error=True, error_code=errors.WRITE_INCOMPLETE,
            hint="The delete request may have reached SAP. Verify the request "
                 "in SE09/SE10 before retrying; do not delete it again blindly.",
        )

    try:
        _read_transport_resource(number)
    except AdtHttpError as e:
        if _transport_absent_error(e):
            return _structured(
                "scalar", {"trkorr": number, "deleted": True},
                {"type": "transport", "name": number},
                meta={"action": "delete", "verified": True},
            )
        return AdtResult(
            text=f"Delete readback for transport {number} failed: {e}",
            is_error=True, error_code=errors.WRITE_INCOMPLETE,
            hint="The delete response was accepted but absence could not be "
                 "verified. Inspect SE09/SE10; do not retry blindly.",
        )
    except Exception as e:
        return AdtResult(
            text=f"Delete readback for transport {number} failed: {e}",
            is_error=True, error_code=errors.WRITE_INCOMPLETE,
            hint="The delete response was accepted but absence could not be "
                 "verified. Inspect SE09/SE10; do not retry blindly.",
        )

    return AdtResult(
        text=f"Transport {number} still exists after DELETE",
        is_error=True, error_code=errors.WRITE_INCOMPLETE,
        hint="Deletion was not verified. Inspect the request and SAP CTS "
             "messages in SE09/SE10; do not retry blindly.",
    )


def transport_check_source(trkorr: str) -> str:
    """Build a read-only TR_READ_REQUEST + TR_CHECK_REQUEST execution snippet."""
    if not _valid_trkorr(trkorr):
        raise ValueError("invalid transport number")
    trkorr = trkorr.upper()
    return f"""DATA ls_request TYPE trwbo_request.
DATA lt_messages TYPE ctsgerrmsgs.
CALL FUNCTION 'TR_READ_REQUEST'
  EXPORTING
    iv_read_e070 = 'X'
    iv_read_e07t = 'X'
    iv_read_e070c = 'X'
    iv_read_e070m = 'X'
    iv_read_objs_keys = 'X'
    iv_read_attributes = 'X'
    iv_trkorr = '{trkorr}'
  CHANGING
    cs_request = ls_request
  EXCEPTIONS
    error_occured = 1
    no_authorization = 2
    others = 3.
IF sy-subrc <> 0.
  out->write( |TR_READ_RC={{ sy-subrc }}| ).
  RETURN.
ENDIF.
CALL FUNCTION 'TR_CHECK_REQUEST'
  EXPORTING
    is_request = ls_request
    iv_check_lockability = ' '
    iv_collect_mode = 'X'
  IMPORTING
    et_messages = lt_messages
  EXCEPTIONS
    header_error = 1
    attribute_error = 2
    obj_or_key_error = 3
    others = 4.
DATA(lv_check_rc) = sy-subrc.
out->write( |TR_CHECK_RC={{ lv_check_rc }} MESSAGES={{ lines( lt_messages ) }}| ).
LOOP AT lt_messages INTO DATA(ls_message).
  out->write( |{{ ls_message-msgty }} {{ ls_message-msgid }} {{ ls_message-msgno }} {{ ls_message-msgv1 }} {{ ls_message-msgv2 }}| ).
ENDLOOP.
"""


def validate_transport_check_result(result: AdtResult) -> AdtResult:
    """Bind TR_READ/TR_CHECK return markers to the CLI execution result."""
    data = result.data or {}
    text = (data.get("output") or {}).get("text") or ""
    read_rc = re.search(r"^TR_READ_RC=(\d+)\s*$", text, re.MULTILINE)
    check_rc = re.search(r"^TR_CHECK_RC=(\d+)\s+MESSAGES=(\d+)\s*$", text, re.MULTILINE)
    failure = None
    if read_rc and read_rc.group(1) != "0":
        failure = f"TR_READ_REQUEST returned {read_rc.group(1)}; transport check did not run"
    elif check_rc and check_rc.group(1) != "0":
        failure = f"TR_CHECK_REQUEST returned {check_rc.group(1)}"
    elif check_rc and re.search(r"^E\s", text, re.MULTILINE):
        failure = "TR_CHECK_REQUEST returned error messages"
    elif not read_rc and not check_rc:
        result.is_error = True
        result.error_code = errors.EXECUTION_INCOMPLETE
        result.text = "Transport check output is missing its return-code marker"
        data.setdefault("evidence_gaps", []).append(result.text)
        return result
    if failure:
        result.is_error = True
        result.error_code = errors.EXECUTION_FAILED
        result.text = failure
        data.setdefault("evidence_gaps", []).append(failure)
    return result


def transport_preflight(trkorr: str) -> tuple[AdtResult, dict | None]:
    """Read a single request: existence, owner, current status."""
    if not _valid_trkorr(trkorr):
        return _err(ValueError(f"Invalid transport number: {trkorr}")), None
    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/cts/transportrequests/{_enc(trkorr.upper())}",
            extra_headers={"Accept":
                           "application/vnd.sap.adt.transportorganizer.v1+xml"},
        )
        parsed = parse_records.parse_single_request(resp.content)
        return _structured("records", parsed, {"type": "transport", "name": trkorr.upper()},
                           raw=resp.text), parsed["transport"]
    except AdtHttpError as e:
        # The transport organizer reports a missing request as HTTP 400
        # ADT_TM_COMMON_EXCEPTION "... does not exist in system".
        if e.status == 400 and "does not exist in system" in str(e).lower():
            return AdtResult(text=str(e), is_error=True,
                             error_code=errors.OBJECT_NOT_FOUND,
                             http_status=404, hint=errors.DEFAULT_HINTS[errors.OBJECT_NOT_FOUND]), None
        return _err(e), None
    except Exception as e:
        return _err(e), None


def release_transport(trkorr: str, *, dry_run: bool = False, progress=None,
                      poll_interval: float = 2.0, timeout: float = 120.0,
                      sleep=None) -> AdtResult:
    """Release a request (newreleasejobs) and verify TRSTATUS readback.

    Preflight → POST release jobs → poll the single-request resource until
    status R. D after the timeout is a definite rejection; an unknown final
    state is UNVERIFIED (never re-release automatically).
    """
    import time as _time
    sleep = sleep or _time.sleep
    pre, request = transport_preflight(trkorr)
    if pre.is_error:
        return pre
    if dry_run:
        pre.meta = {
            "dry_run": True,
            "release_possible": request["status"] == "D",
            "checks": {
                "exists": True,
                "owner": request["owner"],
                "status": request["status"],
                "modifiable": request["status"] == "D",
            },
        }
        return pre

    if request["status"] == "R":
        pre.meta = {"released": True, "already_released": True}
        return pre

    try:
        resp = make_adt_request(
            f"{_base()}/sap/bc/adt/cts/transportrequests/"
            f"{_enc(trkorr.upper())}/newreleasejobs",
            method="POST",
            extra_headers={"Accept": "application/*"},
            timeout=300,
        )
        report = parse_records.parse_release_report(resp.content)
        failed_reports = [
            r for r in report["release_reports"]
            if (r.get("status") or "").lower() in ("abortrelapifail", "aborted")
            or any((m.get("severity") or "").upper() == "E" for m in r.get("messages", []))
        ]
        if failed_reports:
            msgs = "; ".join(
                m["text"] for r in failed_reports for m in r["messages"] if m.get("text")
            )
            return AdtResult(
                text=f"Transport {trkorr.upper()} release rejected: {msgs or 'check failure'}",
                is_error=True, error_code=errors.RELEASE_REJECTED,
            )
    except Exception as e:
        return _err(e)

    # Release jobs run asynchronously: read back TRSTATUS with a hard timeout.
    deadline = _time.monotonic() + timeout
    attempt = 0
    last_status = request["status"]
    while _time.monotonic() < deadline:
        attempt += 1
        if progress:
            progress(f"Release job submitted; reading status (attempt {attempt})…")
        sleep(poll_interval)
        check, current = transport_preflight(trkorr)
        if check.is_error:
            # Readback failed: the release itself may still be running.
            return AdtResult(
                text=(f"Transport {trkorr.upper()} release requested, but status "
                      f"readback failed after {attempt} attempts; status unknown."),
                is_error=True, error_code=errors.RELEASE_UNVERIFIED,
            )
        last_status = current["status"]
        if last_status == "R":
            check.meta = {"released": True, "poll_attempts": attempt}
            return check
    if last_status == "D":
        return AdtResult(
            text=f"Transport {trkorr.upper()} is still modifiable (D) after {timeout:.0f}s.",
            is_error=True, error_code=errors.RELEASE_REJECTED,
        )
    return AdtResult(
        text=(f"Transport {trkorr.upper()} release requested; final status "
              f"{last_status or 'unknown'} after {timeout:.0f}s."),
        is_error=True, error_code=errors.RELEASE_UNVERIFIED,
    )
