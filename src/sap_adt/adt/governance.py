"""Read-only API release-state and ATC governance catalog evidence."""
from __future__ import annotations

from urllib.parse import quote, urlsplit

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
        data = {"variants": variants, "returned": len(variants)}
        return handlers.AdtResult(kind="scalar", data=data,
                                  object=handlers._obj("atc-variants", pattern),
                                  raw=response.text,
                                  meta={"row_count": len(variants)})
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
        return handlers._err(exc)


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
