"""Bounded SAP reads for Fiori discovery and private local exports."""
import json
import re
import shutil
from urllib.parse import urlsplit

from ..adt import handlers, rap
from ..adt.parsers import scalar
from ..adt.parsers.common import ParseError
from ..evidence.artifacts import write_package
from .contract import describe

CATALOG = "/sap/opu/odata/IWFND/CATALOGSERVICE;v=2/"
V4_CATALOG = "/sap/opu/odata4/iwfnd/config/default/iwfnd/catalog/0002/"
MAX_BYTES = 2 * 1024 * 1024


def doctor():
    return {"node": shutil.which("node"), "npm": shutil.which("npm"),
            "sap_connection_required": False, "scope": "local_executable_discovery"}


def capabilities():
    data = {"components": {"SAP_UI": None, "SAP_GWFND": None}, "catalogs": {},
            "ui5_version": None, "repository_deploy": "unknown", "evidence_gaps": []}
    try:
        raw = rap._read(handlers._base() + "/sap/bc/adt/system/components",
                        accept="application/atom+xml;type=feed", max_bytes=MAX_BYTES)
        entries = scalar.parse(raw).get("entries", [])
    except (ValueError, handlers.AdtHttpError):
        entries = []
    for entry in entries:
        if entry.get("id") in data["components"]:
            data["components"][entry["id"]] = (entry.get("title") or "").split(";")[0] or None
    for name, release in data["components"].items():
        if not release:
            data["evidence_gaps"].append(f"{name} release not reported")
    for version, path in (("V2", CATALOG), ("V4", V4_CATALOG)):
        result = rap.read_odata(path)
        if result.is_error:
            data["catalogs"][version] = {"metadata": "unknown", "code": result.error_code,
                                         "http_status": result.http_status}
            message = result.text.lower()
            if "service group" in message and "not published" in message:
                data["catalogs"][version]["reason"] = "service_group_not_published"
                data["evidence_gaps"].append(f"{version} catalog service group not published")
            else:
                data["evidence_gaps"].append(f"{version} catalog metadata unavailable")
        else:
            data["catalogs"][version] = {"metadata": "readable",
                                         "entity_sets": result.data["entity_sets"]}
    try:
        raw = rap._read(handlers._base() + "/sap/public/bc/ui5_ui5/resources/sap-ui-version.json",
                        accept="application/json", max_bytes=MAX_BYTES)
        doc = json.loads(raw)
        if isinstance(doc, dict) and isinstance(doc.get("version"), str):
            data["ui5_version"] = doc["version"]
    except (ValueError, handlers.AdtHttpError):
        pass
    if not data["ui5_version"]:
        data["evidence_gaps"].append("UI5 runtime version unavailable")
    return data


def services(search=None, top=20, binding=None):
    if binding:
        if search:
            raise ValueError("Choose either --binding or --search")
        return rap.get_object("srvb", binding)
    params = {"$top": top, "$select": "TechnicalServiceName,TechnicalServiceVersion,ServiceUrl"}
    if search:
        if not re.fullmatch(r"[A-Za-z0-9_/]{1,80}", search):
            raise ValueError("Expected a plain technical service name fragment")
        params["$filter"] = f"substringof('{search.upper()}',TechnicalServiceName)"
    raw = rap._read(rap.runtime_url(CATALOG) + "ServiceCollection", accept="application/json",
                    params=params, max_bytes=MAX_BYTES)
    document = json.loads(raw)
    data = document.get("d") if isinstance(document, dict) else None
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ParseError("Expected a Gateway ServiceCollection")
    results, gaps = [], []
    for row in rows[:top]:
        if not isinstance(row, dict) or not row.get("TechnicalServiceName"):
            raise ParseError("Invalid catalog service entry")
        path = None
        try:
            if isinstance(row.get("ServiceUrl"), str):
                path = urlsplit(rap.runtime_url(row["ServiceUrl"])).path
        except ValueError:
            pass
        if not path:
            gaps.append(f"No usable same-origin root for {row['TechnicalServiceName']}")
        results.append({"name": row["TechnicalServiceName"],
                        "version": row.get("TechnicalServiceVersion"), "path": path})
    return {"services": results, "limit_reached": len(rows) >= top,
            "truncated": len(rows) > top or bool(data.get("__next")), "evidence_gaps": gaps}


def metadata(service, output_file=None):
    if re.fullmatch(r"[A-Za-z0-9_]+", service):
        service = f"/sap/opu/odata/sap/{service}/"
    result = rap.read_odata(service)
    if result.is_error:
        return result
    contract = describe(result.raw, result.data["service_url"])
    if output_file is None or contract["evidence_gaps"]:
        return contract
    return write_package(output_file, "fiori-service",
                         {"metadata.xml": result.raw.encode("utf-8"), "contract.json": contract})
