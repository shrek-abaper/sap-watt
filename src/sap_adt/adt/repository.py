""" repository domain; shared handler globals resolve through the facade."""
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

def get_program(program_name: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_h._base()}/sap/bc/adt/programs/programs/{_h._enc(program_name)}/source/main")
        return _h._source_result(resp, "program", program_name)
    except Exception as e:
        return _h._err(e)


def get_class(class_name: str, *, include_abap_doc: bool = False) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/oo/classes/{_h._enc(class_name)}/source/main",
            params={"withAbapDocFromShortTexts": "true"} if include_abap_doc else None)
        return _h._source_result(resp, "class", class_name)
    except Exception as e:
        return _h._err(e)


def get_function_group(function_group: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_h._base()}/sap/bc/adt/functions/groups/{_h._enc(function_group)}/source/main")
        return _h._source_result(resp, "function-group", function_group)
    except Exception as e:
        return _h._err(e)


def get_function(function_name: str, function_group: str) -> AdtResult:
    try:
        url = (
            f"{_h._base()}/sap/bc/adt/functions/groups/{_h._enc(function_group)}"
            f"/fmodules/{_h._enc(function_name)}/source/main"
        )
        return _h._source_result(make_adt_request(url), "function", function_name)
    except Exception as e:
        return _h._err(e)


def _fields_result(resp: requests.Response, obj_type: str, name: str) -> AdtResult:
    parsed = parse_fields.parse(resp.content)
    unparsed = parsed.pop("unparsed_types", [])
    meta = {"unparsed_types": unparsed} if unparsed else None
    return _h._structured("fields", parsed, _h._obj(obj_type, name), raw=resp.text, meta=meta)


def get_structure(structure_name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/ddic/structures/{_h._enc(structure_name)}/source/main"
        )
        return _h._fields_result(resp, "structure", structure_name)
    except Exception as e:
        return _h._err(e)


def get_table(table_name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/ddic/tables/{_h._enc(table_name)}/source/main"
        )
        return _h._fields_result(resp, "table", table_name)
    except Exception as e:
        return _h._err(e)


def get_package(package_name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/repository/nodestructure",
            method="POST",
            params={
                "parent_type": "DEVC/K",
                "parent_name": package_name,
                "withShortDescriptions": "true",
            },
        )
        data = parse_objects.parse(resp.content)
        return _h._structured("objects", data, _h._obj("package", package_name), raw=resp.text)
    except Exception as e:
        return _h._err(e)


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
            f"{_h._base()}/sap/bc/adt/repository/typestructure", method="POST", data=b"",
            extra_headers={"Content-Type": "application/*", "Accept": "application/*"},
            timeout=120, retry_csrf=False, allow_redirects=False)
        root = ET.fromstring(resp.content)
        descriptors = []
        for node in root.iter():
            if _h._tag_local(node) != "SEU_ADT_OBJECT_TYPE_DESCRIPTOR":
                continue
            descriptor = {_h._tag_local(child): (child.text or "").strip()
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
        return _h._structured("scalar", data, _h._obj("repository-types", object_type or "catalog"),
                           raw=resp.text,
                           meta={"row_count": len(selected),
                                 "partial": len(matched) > len(selected)})
    except Exception as e:
        return _h._err(e)


def system_info(aspect: str = "information") -> AdtResult:
    """Read one advertised Atom system feed without enumerating user data."""
    try:
        resource = _h.SYSTEM_RESOURCES[aspect]
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/{resource}",
            extra_headers={"Accept": "application/atom+xml;type=feed"},
        )
        data = parse_scalar.parse(resp.content)
        data["aspect"] = aspect
        return _h._structured("scalar", data, _h._obj("system", aspect), raw=resp.text,
                           meta={"row_count": len(data["entries"])})
    except Exception as e:
        return _h._err(e)


def _element_info_node(node) -> dict:
    attrs = _h._flat_attribs(node)
    data = {
        "name": attrs.get("name"),
        "type": attrs.get("type"),
        "uri": attrs.get("uri"),
        "properties": {},
        "documentation": None,
        "elements": [],
    }
    for child in node:
        tag = _h._tag_local(child)
        if tag == "properties":
            for entry in child:
                if _h._tag_local(entry) != "entry":
                    continue
                key = _h._flat_attribs(entry).get("key")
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
            data["elements"].append(_h._element_info_node(child))
    return data


def _element_info_result(resp, obj_type: str, name: str, *, meta=None) -> AdtResult:
    root = ET.fromstring(resp.content)
    if _h._tag_local(root) != "elementInfo":
        raise ParseError("expected an abapsource elementInfo document")
    data = _h._element_info_node(root)
    return _h._structured("scalar", data, _h._obj(obj_type, name), raw=resp.text, meta=meta)


def inspect_element(path: str, object_type: str) -> AdtResult:
    """Resolve repository element properties and nested element metadata."""
    try:
        if not path or not object_type:
            raise ValueError("path and type are required")
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/repository/informationsystem/elementinfo",
            params={"path": path, "type": object_type},
            extra_headers={"Accept": "application/vnd.sap.adt.elementinfo+xml, application/xml"},
        )
        return _h._element_info_result(resp, "element", path)
    except Exception as e:
        return _h._err(e)


def cds_dependencies(source_name: str, *, add_metrics: bool = False,
                     related: bool = False) -> AdtResult:
    """Read CDS dependency metrics or related-object folders."""
    try:
        source_name = source_name.upper()
        if related:
            url = (f"{_h._base()}/sap/bc/adt/ddic/ddl/relatedObjects/entity/"
                   f"{_h._enc(source_name.lower())}")
            params = None
            accept = "application/vnd.sap.adt.ddl.relatedObjects.v1+xml"
        else:
            url = f"{_h._base()}/sap/bc/adt/ddic/ddl/dependencies/graphdata"
            params = {"ddlsourceName": source_name,
                      "addMetrics": "true" if add_metrics else "false"}
            accept = "application/vnd.sap.adt.ddl.SQLDependencyModel.v2+xml"
        resp = make_adt_request(
            url, params=params, extra_headers={"Accept": accept}, timeout=120,
        )
        result = _h._element_info_result(resp, "cds", source_name,
                                     meta={"add_metrics": add_metrics, "related": related})
        result.data["source_name"] = source_name
        result.data["limitations"] = [
            "dependency graph is bounded by the ADT response; dynamic references are not proven absent"]
        return result
    except Exception as e:
        return _h._err(e)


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
            f"{_h._base()}/sap/bc/adt/aunit/dbtestdoubles/cds/dependencies",
            params=params,
            extra_headers={"Accept": "application/vnd.sap.adt.aunit.cds.dependencymodel.v1+xml"},
            timeout=120,
        )
        result = _h._element_info_result(resp, "cds", source_name)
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
        return _h._err(e)


def cds_test_double_data(source_name: str) -> AdtResult:
    """Read generated CDS test-double input data without generating ABAP."""
    try:
        source_name = source_name.upper()
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/testcodegen/dependencies/doubledata",
            params={"ddlsourceName": source_name},
            extra_headers={"Accept": "application/vnd.sap.adt.codegen.data.v1+xml"},
            timeout=120,
        )
        root = ET.fromstring(resp.content)
        doubles = []
        methods = []
        for node in root.iter():
            if _h._tag_local(node) == "double":
                attrs = _h._flat_attribs(node)
                doubles.append({"name": attrs.get("double_name"),
                                "type": attrs.get("double_type")})
            elif _h._tag_local(node) == "testmethod":
                attrs = _h._flat_attribs(node)
                methods.append({"name": attrs.get("name"),
                                "text": (node.text or "").strip() or None})
        data = {"source_name": source_name, "doubles": doubles,
                "test_methods": methods, "xml": resp.text, "evidence_gaps": []}
        return _h._structured("scalar", data, _h._obj("cds-test-double", source_name),
                           raw=resp.text, meta={"row_count": len(doubles)})
    except Exception as e:
        return _h._err(e)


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
        root_url = (f"{_h._base()}/sap/bc/adt/textelements/{resource}/"
                    f"{_h._enc(object_name.lower())}")
        resp = make_adt_request(
            root_url,
            extra_headers={"Accept": "application/vnd.sap.adt.textelements.v1+xml"},
        )
        root = ET.fromstring(resp.content)
        root_attrs = _h._flat_attribs(root)
        data = {
            "name": root_attrs.get("name") or object_name.upper(),
            "adt_type": root_attrs.get("type"),
            "description": root_attrs.get("description"),
            "parts": [],
            "evidence_gaps": [],
        }
        for node in root.iter():
            if _h._tag_local(node) != "subobject":
                continue
            attrs = _h._flat_attribs(node)
            part_name = attrs.get("name") or ""
            if not re.fullmatch(r"[A-Za-z0-9_-]+", part_name):
                data["evidence_gaps"].append(
                    f"skipped text-element part with invalid name {part_name!r}")
                continue
            accept = "*/*"
            for link in node:
                if _h._tag_local(link) == "link":
                    link_type = _h._flat_attribs(link).get("type")
                    if link_type and link_type != "text/html":
                        accept = link_type
                        break
            try:
                part_resp = make_adt_request(
                    f"{root_url}/source/{_h._enc(part_name)}",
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
                error = _h._err(exc)
                data["parts"].append({"name": part_name, "source": None,
                                       "truncated": False})
                data["evidence_gaps"].append(f"{part_name}: {error.text}")
        return _h._structured("scalar", data, _h._obj(object_type, object_name), raw=resp.text,
                           meta={"partial": bool(data["evidence_gaps"]),
                                 "row_count": len(data["parts"])})
    except Exception as e:
        return _h._err(e)


def get_type_info(type_name: str) -> AdtResult:
    # Domain metadata resource is /ddic/domains/{name} (v2); the old
    # .../source/main path 404s on modern releases. Fall back to the data
    # element only for a genuine 404; the parser reports resolved_as.
    try:
        resp = make_adt_request(f"{_h._base()}/sap/bc/adt/ddic/domains/{_h._enc(type_name)}")
        data = parse_scalar.parse(resp.content)
        return _h._structured("scalar", data, _h._obj("type", type_name), raw=resp.text)
    except AdtHttpError as e:
        if e.status != 404:
            return _h._err(e)
    except Exception as e:
        return _h._err(e)
    try:
        resp = make_adt_request(f"{_h._base()}/sap/bc/adt/ddic/dataelements/{_h._enc(type_name)}")
        data = parse_scalar.parse(resp.content)
        return _h._structured("scalar", data, _h._obj("type", type_name), raw=resp.text)
    except Exception as e:
        return _h._err(e)


def get_include(include_name: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_h._base()}/sap/bc/adt/programs/includes/{_h._enc(include_name)}/source/main")
        return _h._source_result(resp, "include", include_name)
    except Exception as e:
        return _h._err(e)


def get_interface(interface_name: str) -> AdtResult:
    try:
        resp = make_adt_request(f"{_h._base()}/sap/bc/adt/oo/interfaces/{_h._enc(interface_name)}/source/main")
        return _h._source_result(resp, "interface", interface_name)
    except Exception as e:
        return _h._err(e)


def get_transaction(transaction_name: str) -> AdtResult:
    try:
        url = (
            f"{_h._base()}/sap/bc/adt/repository/informationsystem/objectproperties/values"
            f"?uri=%2Fsap%2Fbc%2Fadt%2Fvit%2Fwb%2Fobject_type%2Ftrant%2Fobject_name%2F{_h._enc(transaction_name)}"
            f"&facet=package&facet=appl"
        )
        resp = make_adt_request(url)
        data = parse_scalar.parse(resp.content)
        return _h._structured("scalar", data, _h._obj("transaction", transaction_name), raw=resp.text)
    except Exception as e:
        return _h._err(e)


def search_object(query: str, max_results: int = 100) -> AdtResult:
    try:
        url = (
            f"{_h._base()}/sap/bc/adt/repository/informationsystem/search"
            f"?operation=quickSearch&query={_h._enc(query)}&maxResults={max_results}"
        )
        resp = make_adt_request(url)
        data = parse_objects.parse(resp.content)
        return _h._structured("objects", data, _h._obj("search", query), raw=resp.text)
    except Exception as e:
        return _h._err(e)


def discovery() -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/discovery",
            extra_headers={"Accept": "application/atomsvc+xml, application/*"},
        )
        data = parse_capabilities.parse(resp.content)
        return _h._structured("capabilities", data,
                           {"type": "discovery", "name": None}, raw=resp.text)
    except Exception as e:
        return _h._err(e)


def coverage() -> AdtResult:
    """Coverage report (raw text for the CLI; structured data in .data)."""
    result = _h.discovery()
    if result.is_error:
        return result
    report = coverage_lib.compute_coverage(result.data["collections"])
    return _h.AdtResult(
        kind="raw",
        data=report,
        text=coverage_lib.render_text(report),
    )


def get_cds_view(name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/ddic/ddl/sources/{_h._enc(name)}/source/main"
        )
        return _h._source_result(resp, "cds-view", name)
    except Exception as e:
        return _h._err(e)


def get_type_group(name: str) -> AdtResult:
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/ddic/typegroups/{_h._enc(name)}/source/main"
        )
        return _h._source_result(resp, "type-group", name)
    except Exception as e:
        return _h._err(e)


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
        uri = (_h._adt_uri(object_uri) if object_uri else
               _h.get_object_uri(object_type, object_name, group=group)).lower()
        try:
            resp = make_adt_request(
                f"{_h._base()}/sap/bc/adt/repository/informationsystem/usageReferences",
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
                f"{_h._base()}/sap/bc/adt/repository/informationsystem/whereused",
                params={"uri": f"{_h._base()}{uri}", "maxResults": max_results},
                extra_headers={
                    "Accept": (
                        "application/vnd.sap.adt.repository.informationsystem.whereused+xml"
                    )
                },
            )
        data = parse_objects.parse(resp.content)
        count = len(data["objects"])
        data["objects"] = data["objects"][:max_results]
        return _h._structured("objects", data, _h._obj(object_type, object_name), raw=resp.text,
                           meta={"limit": max_results, "limit_reached": count >= max_results,
                                 "truncated": count > max_results})
    except ValueError as e:
        return _h._err(e)
    except Exception as e:
        return _h._err(e)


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
            f"{_h._base()}/sap/bc/adt/abapsource/typehierarchy", method="POST",
            params={"uri": f"{parsed.path}#start={line},{column}", "type": direction},
            data=source.encode("utf-8"),
            extra_headers={"Content-Type": "text/plain; charset=utf-8",
                           "Accept": "application/*"},
            timeout=120, retry_csrf=False, allow_redirects=False)
        entries = []
        if resp.text.strip():
            root = ET.fromstring(resp.content)
            entries = [_h._flat_attribs(node) for node in root.iter()
                       if _h._tag_local(node) == "entry"]
        data = {"uri": parsed.path, "line": line, "column": column,
                "direction": direction, "entries": entries, "xml": resp.text,
                "empty_response": not resp.text.strip(),
                "limitations": ["hierarchy evidence is limited to the selected source position"]}
        return _h._structured("scalar", data, _h._obj("type-hierarchy", parsed.path), raw=resp.text,
                           meta={"row_count": len(entries)})
    except Exception as e:
        return _h._err(e)


def format_source(source: str, *, with_diff: bool = False) -> AdtResult:
    """Ask SAP to format a source buffer; no object lock, save or activation."""
    try:
        if not source.strip():
            raise ValueError("source must not be empty")
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/abapsource/prettyprinter",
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
            return _h._structured("diff", diff_data, _h._obj("formatted-source", "buffer"),
                               raw=resp.text)
        return _h._structured("source", data, _h._obj("formatted-source", "buffer"))
    except Exception as e:
        return _h._err(e)


def formatter_settings() -> AdtResult:
    """Read the configured ABAP Pretty Printer settings."""
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/abapsource/prettyprinter/settings",
            extra_headers={"Accept": "application/vnd.sap.adt.ppsettings.v4+xml, application/xml"},
        )
        root = ET.fromstring(resp.content)
        return _h._structured("scalar", _h._flat_attribs(root),
                           _h._obj("formatter-settings", "current"), raw=resp.text)
    except Exception as e:
        return _h._err(e)


def preview_metadata(kind: str, object_name: str) -> AdtResult:
    """Read CDS/DDIC preview column and parameter metadata without fetching rows."""
    try:
        if kind not in ("cds", "ddic"):
            raise ValueError("preview kind must be cds or ddic")
        name = object_name.upper()
        if not re.fullmatch(r"(?:/[A-Z0-9_]+/)?[A-Z][A-Z0-9_]*", name):
            raise ValueError("object name must be a plain ABAP/CDS identifier")
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/datapreview/{kind}/{_h._enc(name)}/metadata",
            extra_headers={"Accept": "application/vnd.sap.adt.datapreview.table.v1+xml"},
            timeout=60)
        root = ET.fromstring(resp.content)
        columns = []
        parameters = []
        for node in root.iter():
            if _h._tag_local(node) == "columns":
                metadata = next((child for child in node if _h._tag_local(child) == "metadata"), None)
                if metadata is not None:
                    columns.append(_h._flat_attribs(metadata))
            elif _h._tag_local(node) == "parameters":
                values = {_h._tag_local(child): (child.text or "").strip()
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
        simple = {_h._tag_local(child): (child.text or "").strip()
                  for child in root if not len(child)}
        data = {"name": simple.get("name"), "cds_entity_name": simple.get("cdsEntityName"),
                "total_rows": simple.get("totalRows"), "columns": columns,
                "parameters": parameters, "xml": resp.text}
        return _h._structured("scalar", data, _h._obj(kind + "-preview-metadata", name),
                           raw=resp.text, meta={"row_count": len(columns)})
    except Exception as e:
        return _h._err(e)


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
        result = _h.run_sql(sql, max_rows=top)
        if not result.is_error:
            result.object = _h._obj(kind, name)
            result.meta = {**(result.meta or {}), "preview_kind": kind,
                           "parameter_names": sorted(parameters)}
        return result
    except Exception as e:
        return _h._err(e)
