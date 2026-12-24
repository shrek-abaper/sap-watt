"""Scoped front-end references and optional RAP / CTS evidence, never a release decision."""
from pathlib import Path
import re
from urllib.parse import urlsplit

from ..adt import rap
from ..transport import analysis
from .project import inspect, local_file, service_path
from .repository import bsp_name
from .validation import check


def impact(project, field=None, binding=None, transport=None, app=None, live=False):
    if not field and not binding and not transport:
        raise ValueError("Specify --field, --binding or --transport")
    if bool(transport) != bool(app):
        raise ValueError("Use --transport and --app together")
    if field and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", field):
        raise ValueError("Expected a plain property name")
    info = inspect(project)
    report = check(project, live=live)
    if not isinstance(report, dict):
        return report
    gaps, findings = report["evidence_gaps"], report["findings"]
    report["scope"] = "one project; static references and current evidence, not release approval"
    if field:
        root = Path(info["webapp"])
        pattern = re.compile(rf"(?<!\w){re.escape(field)}(?!\w)")
        hits = []
        budget = 8 * 1024 * 1024
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if relative.parts[0] in ("test", "localService") or path.suffix not in (".xml", ".js", ".ts", ".json"):
                continue
            budget -= local_file(root, relative).stat().st_size
            if budget < 0 or len(hits) >= 100:
                gaps.append("Static reference scan truncated")
                break
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line):
                    if len(hits) == 100:
                        gaps.append("Static reference scan truncated")
                        break
                    hits.append({"file": relative.as_posix(), "line": number})
        report["field"] = field
        report["candidate_references"] = hits
        report["dynamic_bindings"] = "not_evaluated"
    expected = set()
    if binding:
        result = rap.get_object("srvb", binding)
        if result.is_error:
            return result
        expected.add(("SRVB", binding.upper()))
        matches = []
        for service in result.data["services"]:
            for runtime in service["runtime"]:
                try:
                    path = urlsplit(rap.runtime_url(runtime["serviceUrl"])).path
                except ValueError:
                    continue
                if path == service_path(info["service"]):
                    matches.append(service["definition"].get("name"))
        report["rap"] = {"binding": binding, "definitions": matches, "status": result.data["status"]}
        if not matches or None in matches or (result.meta or {}).get("partial"):
            gaps.append("RAP binding to manifest service not fully established")
        expected.update(("SRVD", name.upper()) for name in matches if name)
    if transport:
        expected.add(("WAPA", bsp_name(app)))
        items, requests, missing = analysis.objects(transport, 100)
        gaps.extend(missing)
        found = {(o["type"], o["name"].upper()) for o in items if o["pgmid"] == "R3TR"}
        report["transport"] = {"request": transport, "requests_read": len(requests),
                               "matched": sorted(expected & found),
                               "not_observed": sorted(expected - found),
                               "backend_candidates": sorted(x for x in found
                                                            if x[0] in ("DDLS", "DDLX", "BDEF", "SRVB", "SRVD"))}
        if expected - found:
            gaps.append("Expected objects not observed; check separate transports and import order")
    report["status"] = "failed" if findings else "partial" if gaps else "passed"
    return report
