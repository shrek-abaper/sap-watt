"""Transport request domain; calls shared handler globals through _h."""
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
    """Resolve through the facade so existing handler patches remain effective."""
    return _h.make_adt_request(*args, **kwargs)


def list_transports(user: str = "", status: str = "D") -> AdtResult:
    # New transport-organizer tree resource (the legacy /cts/transports
    # worklist document returns 406 on modern releases).
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/cts/transportrequests",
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
        return _h._structured("records", {"transports": records}, None, raw=resp.text)
    except Exception as e:
        return _h._err(e)


def _transport_detail(trkorr: str) -> tuple[requests.Response, dict]:
    if not _h._valid_trkorr(trkorr):
        raise ValueError("Invalid transport number")
    try:
        resp = _h._read_adt(f"/sap/bc/adt/cts/transportrequests/{_h._enc(trkorr.upper())}",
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
        resp, data = _h._transport_detail(trkorr)
        return _h._structured("records", data, _h._obj("transport", trkorr), raw=resp.text)
    except Exception as e:
        return _h._err(e)


def diff_transport(trkorr: str, max_objects: int = 50, context: int = 3) -> AdtResult:
    """Diff request objects without substituting active code for released snapshots."""
    try:
        _h._limit(max_objects)
        if not 0 <= context <= 100:
            raise ValueError("Context must be between 0 and 100")
        _, detail = _h._transport_detail(trkorr)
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
                ref = _h._read_adt("/sap/bc/adt/cts/transportrequests/reference", params={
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
                    uri = _h._adt_uri(reference.path.removesuffix("/source/main"))
                else:
                    uri = _h._adt_uri(attr(link, "href"))
                if uri in seen_uris:
                    continue
                seen_uris.add(uri)
                history = _h._history_for_uri(uri, 500)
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
                    before_uri = _h._version_content_uri(baseline["content_uri"])
                    active = next((v for v in versions if v["is_active"]), None)
                    if target:
                        after_uri = _h._version_content_uri(target["content_uri"])
                    elif active:
                        after_uri = _h._version_content_uri(active["content_uri"])
                    else:
                        after_uri = stream["source_uri"]
                    diff = _h._source_diff(
                        _h._read_adt(before_uri).text, _h._read_adt(after_uri).text,
                        before_uri, after_uri, context,
                    )
                    diffs.append({**diff, "object": obj, "part": stream["part"],
                                  "baseline_version": baseline["version"],
                                  "target_version": target["version"] if target else "active"})
            except Exception as e:
                result = _h._err(e)
                gaps.append({"object": obj, "reason": result.text, "code": result.error_code})
        return _h._structured("diff", {
            "transport": request,
            "comparison": ("released-request-vs-previous-stored-version"
                           if request["status"] == "R"
                           else "current-active-vs-previous-stored-version (not an exact transport snapshot)"),
            "objects": objects, "diffs": diffs, "evidence_gaps": gaps,
        }, _h._obj("transport", trkorr), meta={
            "partial": bool(gaps), "total_objects": len(objects),
            "objects_attempted": min(len(objects), max_objects),
            "changed_parts": sum(d["changed"] for d in diffs),
        })
    except Exception as e:
        return _h._err(e)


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
            f"<DEVCLASS>{_h._xattr(package)}</DEVCLASS>"
            f"<REQUEST_TEXT>{_h._xattr(description)}</REQUEST_TEXT>"
            f"<REF>{_h._xattr(ref)}</REF>"
            "<OPERATION>I</OPERATION>"
            "</DATA></asx:values>"
            "</asx:abap>"
        ).encode("utf-8")
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/cts/transports",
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
        if not _h._valid_trkorr(trkorr):
            return _h._err(ValueError(
                f"Transport creation returned an unreadable TRKORR: "
                f"{(resp.text or '').strip()[:120]!r}"
            ))
        return _h.AdtResult(text=f"Created transport: {trkorr}")
    except Exception as e:
        return _h._err(e)


def _valid_trkorr(trkorr: str) -> bool:
    t = (trkorr or "").upper()
    return bool(re.fullmatch(r"[A-Z][A-Z0-9_]{9}", t))


_TRANSPORT_MEDIA_TYPE = "application/vnd.sap.adt.transportorganizer.v1+xml"


def _read_transport_resource(trkorr: str):
    if not _h._valid_trkorr(trkorr):
        raise ValueError(f"Invalid transport number: {trkorr}")
    number = trkorr.upper()
    resp = make_adt_request(
        f"{_h._base()}/sap/bc/adt/cts/transportrequests/{_h._enc(number)}",
        extra_headers={"Accept": _h._TRANSPORT_MEDIA_TYPE},
    )
    return resp, parse_records.parse_transport_resource(resp.content, number)


def _transport_save_xml(current: dict, *, description: str,
                        long_description: str) -> bytes:
    tag = "task" if current["kind"] == "task" else "request"
    lines = long_description.split("\n") if long_description else []
    line_xml = "".join(
        f'<tm:long_desc_line tm:long_desc_text="{_h._xattr(line)}" />'
        for line in lines
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm">'
        f'<tm:{tag} tm:number="{_h._xattr(current["trkorr"])}" '
        f'tm:desc="{_h._xattr(description)}" '
        f'tm:target="{_h._xattr(current["target"])}" '
        f'tm:cts_project="{_h._xattr(current["cts_project"])}">'
        f'<tm:long_desc>{line_xml}</tm:long_desc>'
        f'</tm:{tag}></tm:root>'
    ).encode("utf-8")


def _transport_update_incomplete(number: str, detail: str) -> AdtResult:
    return _h.AdtResult(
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
            resp, current = _h._read_transport_resource(trkorr)
        except AdtHttpError as e:
            if _h._transport_absent_error(e):
                return _h._transport_not_found(e)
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
            return _h._structured(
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
                f'tm:number="{_h._xattr(current["trkorr"])}" '
                f'tm:targetuser="{_h._xattr(expected["owner"])}" '
                'tm:useraction="changeowner"/>'
            ).encode("utf-8")
        elif target is not None:
            body = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" '
                f'tm:number="{_h._xattr(current["trkorr"])}" '
                'tm:useraction="changetarget">'
                f'<tm:request tm:number="{_h._xattr(current["trkorr"])}" '
                f'tm:target="{_h._xattr(expected["target"])}"/>'
                '</tm:root>'
            ).encode("utf-8")
        elif cts_project is not None:
            body = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" '
                f'tm:number="{_h._xattr(current["trkorr"])}" '
                'tm:useraction="changeproject">'
                f'<tm:request tm:number="{_h._xattr(current["trkorr"])}" '
                f'tm:cts_project="{_h._xattr(expected["cts_project"])}"/>'
                '</tm:root>'
            ).encode("utf-8")
        else:
            body = _h._transport_save_xml(
                current,
                description=expected["description"],
                long_description=expected["long_description"],
            )
        headers = {"Accept": _h._TRANSPORT_MEDIA_TYPE,
                   "Content-Type": _h._TRANSPORT_MEDIA_TYPE}
        if resp.headers.get("ETag"):
            headers["If-Match"] = resp.headers["ETag"]
        # A failed PUT is not proof that nothing changed (the save branch
        # updates several fields in sequence). Always read back once; the
        # readback decides between "SAP rejected, nothing changed" and an
        # unverified/partial outcome.
        put_error = None
        try:
            make_adt_request(
                f"{_h._base()}/sap/bc/adt/cts/transportrequests/"
                f"{_h._enc(current['trkorr'])}",
                method="PUT", data=body, extra_headers=headers,
            )
        except Exception as e:
            put_error = e

        try:
            read_resp, after = _h._read_transport_resource(current["trkorr"])
        except Exception as e:
            return _h._transport_update_incomplete(
                current["trkorr"],
                f"{put_error or 'write'}; readback failed: {e}")
        fully_applied = all(
            after.get(field) == expected[field] for field in changes)
        if fully_applied:
            # Readback confirms every requested value even if the PUT errored.
            return _h._structured(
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
            return _h._err(put_error)
        return _h._transport_update_incomplete(
            current["trkorr"],
            f"{put_error or 'write accepted'}; readback shows "
            f"{'no' if nothing_changed else 'partial'} change")
    except Exception as e:
        return _h._err(e)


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
            wanted_position = _h._object_position_key(position)
            matches = [obj for obj in matches
                       if _h._object_position_key(obj["position"]) == wanted_position]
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
        f'tm:pgmid="{_h._xattr(o["pgmid"])}" '
        f'tm:type="{_h._xattr(o["type"])}" '
        f'tm:name="{_h._xattr(o["name"])}" '
        f'tm:position="{_h._xattr(o["position"])}"/>'
        for o in objects
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" '
        f'tm:number="{_h._xattr(trkorr)}" tm:useraction="removeobject">'
        f'<tm:request>{entries}</tm:request></tm:root>'
    ).encode("utf-8")


def remove_transport_objects(trkorr: str, object_specs, *,
                             dry_run: bool = False) -> AdtResult:
    try:
        try:
            resp, current = _h._read_transport_resource(trkorr)
        except AdtHttpError as e:
            if _h._transport_absent_error(e):
                return _h._transport_not_found(e)
            raise
        selected = _h._select_transport_objects(current, object_specs)
    except Exception as e:
        return _h._err(e)

    number = current["trkorr"]
    if dry_run:
        return _h._structured(
            "records", {"transport": current, "remove_objects": selected},
            {"type": "transport", "name": number}, raw=resp.text,
            meta={"dry_run": True, "action": "remove-object"},
        )

    headers = {"Accept": _h._TRANSPORT_MEDIA_TYPE,
               "Content-Type": _h._TRANSPORT_MEDIA_TYPE}
    if resp.headers.get("ETag"):
        headers["If-Match"] = resp.headers["ETag"]
    put_error = None
    try:
        make_adt_request(
            f"{_h._base()}/sap/bc/adt/cts/transportrequests/{_h._enc(number)}",
            method="PUT", data=_h._transport_remove_body(number, selected),
            extra_headers=headers,
        )
    except Exception as e:
        put_error = e

    try:
        _, after = _h._read_transport_resource(number)
    except Exception as e:
        return _h.AdtResult(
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
        return _h._structured(
            "scalar", data, {"type": "transport", "name": number},
            meta={"action": "remove-object", "verified": True,
                  **({"put_error": str(put_error)} if put_error else {})},
        )
    if not deleted and put_error is not None:
        decision = errors.classify(put_error)
        return _h.AdtResult(
            text=decision.message, is_error=True, error_code=decision.code,
            http_status=decision.http_status, hint=decision.hint, data=data,
        )
    return _h.AdtResult(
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
    return _h.AdtResult(
        text=str(exc), is_error=True, error_code=errors.OBJECT_NOT_FOUND,
        http_status=404, hint=errors.DEFAULT_HINTS[errors.OBJECT_NOT_FOUND],
    )


def delete_transport(trkorr: str, *, dry_run: bool = False) -> AdtResult:
    try:
        resp, current = _h._read_transport_resource(trkorr)
    except AdtHttpError as e:
        return _h._transport_not_found(e) if _h._transport_absent_error(e) else _h._err(e)
    except Exception as e:
        return _h._err(e)

    number = current["trkorr"]
    if dry_run:
        return _h._structured(
            "records", {"transport": current},
            {"type": "transport", "name": number}, raw=resp.text,
            meta={"dry_run": True, "action": "delete"},
        )

    try:
        make_adt_request(
            f"{_h._base()}/sap/bc/adt/cts/transportrequests/{_h._enc(number)}",
            method="DELETE", extra_headers={"Accept": "application/*"},
        )
    except Exception as e:
        return _h.AdtResult(
            text=f"Delete outcome for transport {number} is unknown: {e}",
            is_error=True, error_code=errors.WRITE_INCOMPLETE,
            hint="The delete request may have reached SAP. Verify the request "
                 "in SE09/SE10 before retrying; do not delete it again blindly.",
        )

    try:
        _h._read_transport_resource(number)
    except AdtHttpError as e:
        if _h._transport_absent_error(e):
            return _h._structured(
                "scalar", {"trkorr": number, "deleted": True},
                {"type": "transport", "name": number},
                meta={"action": "delete", "verified": True},
            )
        return _h.AdtResult(
            text=f"Delete readback for transport {number} failed: {e}",
            is_error=True, error_code=errors.WRITE_INCOMPLETE,
            hint="The delete response was accepted but absence could not be "
                 "verified. Inspect SE09/SE10; do not retry blindly.",
        )
    except Exception as e:
        return _h.AdtResult(
            text=f"Delete readback for transport {number} failed: {e}",
            is_error=True, error_code=errors.WRITE_INCOMPLETE,
            hint="The delete response was accepted but absence could not be "
                 "verified. Inspect SE09/SE10; do not retry blindly.",
        )

    return _h.AdtResult(
        text=f"Transport {number} still exists after DELETE",
        is_error=True, error_code=errors.WRITE_INCOMPLETE,
        hint="Deletion was not verified. Inspect the request and SAP CTS "
             "messages in SE09/SE10; do not retry blindly.",
    )


def transport_check_source(trkorr: str) -> str:
    """Build a read-only TR_READ_REQUEST + TR_CHECK_REQUEST execution snippet."""
    if not _h._valid_trkorr(trkorr):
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
    if not _h._valid_trkorr(trkorr):
        return _h._err(ValueError(f"Invalid transport number: {trkorr}")), None
    try:
        resp = make_adt_request(
            f"{_h._base()}/sap/bc/adt/cts/transportrequests/{_h._enc(trkorr.upper())}",
            extra_headers={"Accept":
                           "application/vnd.sap.adt.transportorganizer.v1+xml"},
        )
        parsed = parse_records.parse_single_request(resp.content)
        return _h._structured("records", parsed, {"type": "transport", "name": trkorr.upper()},
                           raw=resp.text), parsed["transport"]
    except AdtHttpError as e:
        # The transport organizer reports a missing request as HTTP 400
        # ADT_TM_COMMON_EXCEPTION "... does not exist in system".
        if e.status == 400 and "does not exist in system" in str(e).lower():
            return _h.AdtResult(text=str(e), is_error=True,
                             error_code=errors.OBJECT_NOT_FOUND,
                             http_status=404, hint=errors.DEFAULT_HINTS[errors.OBJECT_NOT_FOUND]), None
        return _h._err(e), None
    except Exception as e:
        return _h._err(e), None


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
    pre, request = _h.transport_preflight(trkorr)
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
            f"{_h._base()}/sap/bc/adt/cts/transportrequests/"
            f"{_h._enc(trkorr.upper())}/newreleasejobs",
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
            return _h.AdtResult(
                text=f"Transport {trkorr.upper()} release rejected: {msgs or 'check failure'}",
                is_error=True, error_code=errors.RELEASE_REJECTED,
            )
    except Exception as e:
        return _h._err(e)

    # Release jobs run asynchronously: read back TRSTATUS with a hard timeout.
    deadline = _time.monotonic() + timeout
    attempt = 0
    last_status = request["status"]
    while _time.monotonic() < deadline:
        attempt += 1
        if progress:
            progress(f"Release job submitted; reading status (attempt {attempt})…")
        sleep(poll_interval)
        check, current = _h.transport_preflight(trkorr)
        if check.is_error:
            # Readback failed: the release itself may still be running.
            return _h.AdtResult(
                text=(f"Transport {trkorr.upper()} release requested, but status "
                      f"readback failed after {attempt} attempts; status unknown."),
                is_error=True, error_code=errors.RELEASE_UNVERIFIED,
            )
        last_status = current["status"]
        if last_status == "R":
            check.meta = {"released": True, "poll_attempts": attempt}
            return check
    if last_status == "D":
        return _h.AdtResult(
            text=f"Transport {trkorr.upper()} is still modifiable (D) after {timeout:.0f}s.",
            is_error=True, error_code=errors.RELEASE_REJECTED,
        )
    return _h.AdtResult(
        text=(f"Transport {trkorr.upper()} release requested; final status "
              f"{last_status or 'unknown'} after {timeout:.0f}s."),
        is_error=True, error_code=errors.RELEASE_UNVERIFIED,
    )
