"""Compare local UI references with local or profile-selected EDMX."""
from pathlib import Path

from ..adt import rap
from ..adt.parsers.common import localname, parse_xml
from ..evidence.artifacts import read_json
from .contract import describe
from .project import inspect, local_file, service_path
from .services import MAX_BYTES


def local_xml(root, name):
    with local_file(root, name).open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Local XML exceeds 2 MiB")
    return data


def annotations(project):
    info = inspect(project)
    root = Path(info["webapp"])
    sources = read_json(root / "manifest.json")["sap.app"]["dataSources"]
    names = sources[info["data_source"]].get("settings", {}).get("annotations", [])
    terms, gaps = [], []
    for name in names:
        source = sources.get(name, {})
        path = source.get("settings", {}).get("localUri") or source.get("uri")
        if not path or path.startswith("/") or ":" in path:
            gaps.append(f"No local annotation source: {name}")
            continue
        document = parse_xml(local_xml(root, path))
        for group in document.iter():
            if localname(group.tag) != "Annotations":
                continue
            for term in group:
                if localname(term.tag) != "Annotation":
                    continue
                paths = set()
                for node in term.iter():
                    for key in ("Path", "PropertyPath", "NavigationPropertyPath"):
                        value = node.get(key) or (node.text if localname(node.tag) == key else None)
                        if value:
                            paths.add(value.strip())
                terms.append({"file": path, "target": group.get("Target", ""),
                              "term": term.get("Term"), "paths": sorted(paths)})
    return {"terms": terms, "evidence_gaps": gaps}


def compare(project, info, contract):
    findings = []
    indexed = {item["name"]: item for item in contract["entities"]}
    if not info["odata_version"].startswith(contract["service"]["protocol"][1] + "."):
        findings.append("Manifest and EDMX protocol mismatch")
    for name in info["entities"]:
        if name not in indexed:
            findings.append(f"Missing entity set: {name}")
    local = annotations(project)
    gaps = contract["evidence_gaps"] + local["evidence_gaps"]
    if not info["entities"]:
        gaps.append("No static page entity binding found")
    types = {e["type"]: e for e in indexed.values()}
    for term in local["terms"]:
        target = term["target"].split("/")[0]
        if target not in types:
            gaps.append(f"Unresolved annotation target: {target}")
            continue
        entity = types[target]
        fields = {p["Name"] for key in ("properties", "navigation") for p in entity.get(key, [])}
        for path in term["paths"]:
            if "/" in path or entity.get("base_type"):
                gaps.append(f"Unresolved annotation path: {target}/{path}")
            elif path not in fields:
                findings.append(f"Missing annotation field: {target}/{path}")
    return {"app_id": info["app_id"], "service": info["service"], "entities": info["entities"],
            "annotations": local["terms"], "findings": findings, "evidence_gaps": gaps,
            "status": "failed" if findings else "partial" if gaps else "passed"}


def check(project, live=False):
    info = inspect(project)
    uri = service_path(info["service"])
    if live:
        result = rap.read_odata(uri)
        if result.is_error:
            return result
        raw = result.raw
    else:
        raw = local_xml(Path(info["webapp"]), info["metadata"])
    return {**compare(project, info, describe(raw, uri)), "source": "live" if live else "local"}
