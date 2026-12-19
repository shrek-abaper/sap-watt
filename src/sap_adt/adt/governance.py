"""Read-only API release-state and ATC governance catalog evidence."""
from __future__ import annotations

from urllib.parse import quote, urlsplit

from . import client, handlers
from .parsers import findings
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


def _get(path, *, accept, params=None, headers=None, timeout=60):
    all_headers = {"Accept": accept}
    all_headers.update(headers or {})
    response = client.make_adt_request(
        handlers._base() + "/sap/bc/adt/" + path,
        params=params, extra_headers=all_headers, timeout=timeout,
        retry_csrf=False, allow_redirects=False)
    return response


def _named_items(root):
    return [_value(node) for node in root if localname(node.tag) == "namedItem"]


def atc_variants(pattern="*", max_items=1000):
    try:
        response = _get("atc/variants",
                        accept="application/vnd.sap.adt.nameditems.v1+xml",
                        params={"name": pattern, "maxItemCount": max_items})
        root = parse_xml(response.content)
        variants = _named_items(root)
        total_node = next((node for node in root
                           if localname(node.tag) == "totalItemCount"), None)
        total = int((total_node.text or "").strip()) if total_node is not None else None
        truncated = total is not None and total > len(variants)
        gaps = [f"variant catalog truncated: returned {len(variants)} of {total}"] if truncated else []
        data = {"variants": variants, "returned": len(variants),
                "total": total, "truncated": truncated, "evidence_gaps": gaps}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("atc-variants", pattern),
                                  raw=response.text,
                                  meta={"row_count": len(variants), "partial": truncated})
    except Exception as exc:
        return handlers._err(exc)


def release_states():
    try:
        response = _get("repository/informationsystem/releasestates",
                        accept="application/vnd.sap.adt.nameditems.v1+xml")
        root = parse_xml(response.content)
        items = _named_items(root)
        data = {"release_states": items, "returned": len(items)}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("release-states", "catalog"),
                                  raw=response.text,
                                  meta={"row_count": len(items)})
    except Exception as exc:
        return handlers._err(exc)


def api_release(object_uri):
    try:
        parsed = urlsplit(object_uri)
        if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment
                or not parsed.path.startswith("/sap/bc/adt/")):
            raise ValueError("object_uri must be a relative ADT path without query or fragment")
        encoded = quote(parsed.path, safe="")
        response = _get("apireleases/" + encoded,
                        accept="application/vnd.sap.adt.apirelease.v6+xml")
        root = parse_xml(response.content)
        status = next((_flat(node) for node in root.iter()
                       if localname(node.tag) == "status"), {})
        data = {"object_uri": parsed.path,
                "release_state": status.get("state"),
                "state_description": status.get("stateDescription"),
                "status": status, "xml": response.text}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("api-release", parsed.path),
                                  raw=response.text)
    except Exception as exc:
        return handlers._err(exc)


def atc_results(*, created_by="*", age_max=3650, display_id=None):
    try:
        if display_id:
            path = "atc/results/" + quote(display_id, safe="")
            params = None
        else:
            path = "atc/results"
            params = {"createdBy": created_by, "ageMax": age_max}
        response = _get(path, accept="application/xml", params=params, timeout=120)
        root = parse_xml(response.content)
        results = [_value(node) for node in root if localname(node.tag) == "result"]
        if not results and localname(root.tag) == "result":
            results = [_value(root)]
        data = {"results": results, "returned": len(results),
                "display_id": display_id}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("atc-results", display_id or created_by),
                                  raw=response.text,
                                  meta={"row_count": len(results)})
    except Exception as exc:
        return handlers._err(exc)


def atc_worklist(worklist_id, *, include_exempted=False):
    try:
        if not worklist_id or len(worklist_id) > 128:
            raise ValueError("worklist_id is required and must be at most 128 characters")
        params = {"includeExemptedFindings": "true"} if include_exempted else None
        response = _get("atc/worklists/" + quote(worklist_id, safe=""),
                        accept="application/atc.worklist.v1+xml", params=params,
                        timeout=120)
        parsed = findings.parse_atc(response.content)
        meta = parsed.pop("_meta")
        meta["worklist_id"] = worklist_id
        return handlers.AdtResult(kind="findings", data=parsed,
                                  object=handlers._obj("atc-worklist", worklist_id),
                                  raw=response.text, meta=meta)
    except Exception as exc:
        return handlers._err(exc)


def atc_failure_log(worklist_id, display_id):
    try:
        for value in (worklist_id, display_id):
            if not value or len(value) > 128:
                raise ValueError("worklist_id and display_id are required")
        response = _get(
            "atc/checkfailures/" + quote(worklist_id, safe=""),
            accept="application/vnd.sap.adt.logs+xml",
            params={"displayId": display_id},
            headers={"X-sap-adt-relation":
                     "http://www.sap.com/adt/atc/relations/checkfailures"},
            timeout=120)
        data = {"worklist_id": worklist_id, "display_id": display_id,
                "available": False, "xml": response.text,
                "log_type": None, "log_name": None, "evidence_gaps": []}
        detail_count = 0
        if response.text.strip():
            root = parse_xml(response.content)
            for child in root:
                name = localname(child.tag)
                if name == "type":
                    data["log_type"] = (child.text or "").strip() or None
                elif name == "name":
                    data["log_name"] = (child.text or "").strip() or None
                elif name != "link":
                    detail_count += 1
        data["available"] = bool(data["log_type"] or data["log_name"] or detail_count)
        if not data["available"]:
            data["evidence_gaps"].append("no failure-log details returned; empty log shell is not complete evidence")
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("atc-failure-log", display_id),
                                  raw=response.text,
                                  meta={"partial": not data["available"]})
    except Exception as exc:
        return handlers._err(exc)


def atc_exemptions(*, requested_by=None, assessed_by=None, state=None,
                   aggregates_only=False):
    try:
        params = {}
        if aggregates_only:
            params["aggregatesOnly"] = "true"
        if requested_by:
            params["requestedBy"] = requested_by
        if assessed_by:
            params["assessedBy"] = assessed_by
        if state:
            params["exemptionState"] = state
        response = _get(
            "atc/checkexemptionsview", accept="*/*", params=params or None,
            headers={"X-sap-adt-relation":
                     "http://www.sap.com/adt/atc/relations/checkexemptionsview"},
            timeout=120)
        data = {"filters": params, "xml": response.text,
                "available": bool(response.text.strip()),
                "evidence_gaps": [] if response.text.strip() else [
                    "empty response does not establish exemption details"]}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("atc-exemptions", "view"),
                                  raw=response.text)
    except Exception as exc:
        return handlers._err(exc)


ATC_OBJECTS = {
    "variant": ("atc/checkvariants", "application/vnd.sap.adt.chkvv2+xml"),
    "check": ("atc/checks", "application/vnd.sap.adt.chkov1+xml"),
    "category": ("atc/checkcategories", "application/vnd.sap.adt.chkcv1+xml"),
    "exemption": ("atc/checkexemptions", "application/vnd.sap.adt.chkev2+xml"),
}


def atc_object(kind, name):
    try:
        path, accept = ATC_OBJECTS[kind]
        response = _get(path + "/" + quote(name.lower(), safe=""), accept=accept)
        data = {"kind": kind, "name": name.upper(), "xml": response.text}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("atc-" + kind, name),
                                  raw=response.text)
    except Exception as exc:
        result = handlers._err(exc)
        if kind == "variant" and name.startswith("/") and result.http_status == 404:
            catalog = atc_variants(name.upper(), max_items=10)
            if not catalog.is_error and any(
                item.get("name", "").upper() == name.upper()
                for item in catalog.data["variants"]
            ):
                result.hint = (
                    "The ATC variant is listed in the catalog, but its ADT detail "
                    "endpoint returned 404. This does not mean the variant is absent. "
                    "Inspect the variant in SAP Code Inspector (SCI)."
                )
        return result


def atc_variant_template(name):
    try:
        response = _get("atc/checkvariants/formtemplate", accept="application/xml",
                        params={"chkvName": name.upper()})
        data = {"name": name.upper(), "xml": response.text}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("atc-variant-template", name),
                                  raw=response.text)
    except Exception as exc:
        return handlers._err(exc)
