"""Relation Explorer reads: object dependency network and components."""
from __future__ import annotations

from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from . import client, handlers
from .parsers.common import localname, parse_xml

REQUEST_TYPE = "application/vnd.sap.adt.objectrelations.request.v1+xml"
RESPONSE_TYPES = {
    "network": "application/vnd.sap.adt.objectrelations.response.network.v1+xml",
    "components": "application/vnd.sap.adt.objectrelations.response.components.v2+xml",
}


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


def _escape(value):
    return escape(value, {'"': "&quot;", "'": "&apos;"})


def request_body(uri, object_type, name, context="ENV"):
    uri = _escape(uri)
    object_type = _escape(object_type)
    name = _escape(name)
    context = _escape(context)
    desired = ""
    if context in ("ENV", "WUL"):
        desired = ("<oro:desiredContexts><oro:contextId>ENV</oro:contextId>"
                   "<oro:contextId>WUL</oro:contextId></oro:desiredContexts>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<oro:request xmlns:oro="http://www.sap.com/adt/objectrelations" '
        'xmlns:adtcore="http://www.sap.com/adt/core">'
        f'<oro:reference adtcore:uri="{uri}" adtcore:type="{object_type}" '
        f'adtcore:name="{name}"/>'
        f'<oro:preferredContext>{context}</oro:preferredContext>{desired}'
        '</oro:request>'
    ).encode("utf-8")


def read(aspect, uri, object_type, name, context="ENV"):
    try:
        parsed = urlsplit(uri)
        if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment
                or not parsed.path.startswith("/sap/bc/adt/")):
            raise ValueError("uri must be a relative ADT object path")
        if context not in ("ENV", "WUL"):
            raise ValueError("context must be ENV (used) or WUL (using)")
        response = client.make_adt_request(
            handlers._base() + "/sap/bc/adt/objectrelations/" + aspect,
            method="POST", data=request_body(parsed.path, object_type, name, context),
            extra_headers={"Content-Type": REQUEST_TYPE,
                           "Accept": RESPONSE_TYPES[aspect]},
            timeout=120, retry_csrf=False, allow_redirects=False)
        root = parse_xml(response.content)
        if aspect == "components":
            components = [_value(node) for node in root.iter()
                          if localname(node.tag) == "component"]
            data = {"components": components, "returned": len(components),
                    "context": context, "evidence_gaps": []}
        else:
            contexts = [_value(node) for node in root.iter()
                        if localname(node.tag) == "context"]
            objects = [_value(node) for node in root.iter()
                       if localname(node.tag) == "objectReference"]
            relations = []
            for node in root.iter():
                if localname(node.tag) != "relation":
                    continue
                relation = _value(node)
                relation["from"] = relation.pop("object1", None)
                relation["to"] = relation.pop("object2", None)
                relations.append(relation)
            active = next(((node.text or "").strip() for node in root
                           if localname(node.tag) == "activeContext"), context)
            data = {"active_context": active, "contexts": contexts,
                    "objects": objects, "relations": relations,
                    "evidence_gaps": ["dynamic references are not proven absent"]}
        return handlers.AdtResult(
            kind="scalar", data=data, object=handlers._obj("object-relations", name),
            raw=response.text,
            meta={"row_count": len(data.get("objects", data.get("components", [])))})
    except Exception as exc:
        return handlers._err(exc)
