"""Normalize EDMX declarations without dereferencing external resources."""
from urllib.parse import urlsplit

from ..adt.parsers.common import ParseError, localname, parse_xml
from ..adt.rap import EDM_LEGACY, EDM_V4


def _children(node, name):
    return [item for item in node if localname(item.tag) == name]


def _declarations(node, name):
    return [dict(item.attrib) for item in _children(node, name)]


def describe(raw, service_url):
    root = parse_xml(raw)
    version = {
        "{http://docs.oasis-open.org/odata/ns/edmx}Edmx": "V4",
        "{http://schemas.microsoft.com/ado/2007/06/edmx}Edmx": "V2",
    }.get(root.tag)
    if not version:
        raise ParseError("Expected an EDMX document")
    edm = {EDM_V4} if version == "V4" else EDM_LEGACY
    schema_tags = {f"{{{ns}}}Schema" for ns in edm}
    schemas = [schema for data in _children(root, "DataServices")
               for schema in _children(data, "Schema") if schema.get("Namespace")
               and schema.tag in schema_tags]
    if not schemas:
        raise ParseError("No EDMX schema declared")
    types = {}
    entities, operations, associations, annotations, gaps = [], [], [], [], []
    for schema in schemas:
        namespace = schema.get("Namespace")
        for node in _children(schema, "EntityType"):
            name = node.get("Name")
            if not name:
                raise ParseError("EntityType without Name")
            for prefix in {namespace, schema.get("Alias")} - {None}:
                types[f"{prefix}.{name}"] = node
        for node in schema.iter():
            tag = localname(node.tag)
            if tag in ("FunctionImport", "ActionImport", "Action", "Function"):
                operations.append({"kind": tag, "namespace": namespace, **node.attrib,
                                   "parameters": _declarations(node, "Parameter")})
            elif tag == "Association":
                associations.append({"namespace": namespace, **node.attrib,
                                     "ends": _declarations(node, "End")})
            for term in _children(node, "Annotation"):
                annotations.append({"target": node.get("Target") or node.get("Name"),
                                    "namespace": namespace, **term.attrib})
    for schema in schemas:
        for container in _children(schema, "EntityContainer"):
            for item in _children(container, "EntitySet"):
                name, ref = item.get("Name"), item.get("EntityType")
                if not name or not ref:
                    raise ParseError("Incomplete EntitySet declaration")
                entity = {"name": name, "type": ref, "attributes": dict(item.attrib),
                          "bindings": _declarations(item, "NavigationPropertyBinding")}
                entities.append(entity)
                node = types.get(ref)
                if node is None:
                    gaps.append(f"Unresolved entity type: {ref}")
                    continue
                entity.update(keys=[p.get("Name") for key in _children(node, "Key")
                                    for p in _children(key, "PropertyRef")],
                              properties=_declarations(node, "Property"),
                              navigation=_declarations(node, "NavigationProperty"),
                              base_type=node.get("BaseType"))
    return {"schema_version": 1, "service": {"path": urlsplit(service_url).path,
                                             "protocol": version},
            "entities": entities, "operations": operations, "associations": associations,
            "annotations": annotations, "external_references": len(_children(root, "Reference")),
            "scope": "declared_metadata_only", "evidence_gaps": gaps}
