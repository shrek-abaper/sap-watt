"""BSP runtime artifacts. Never execute, extract or retry a remote archive."""
import base64
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
from zipfile import ZIP_DEFLATED, ZipFile

from .. import errors, policy
from ..adt import client, handlers, rap
from .project import inspect

ROOT = "/sap/opu/odata/UI5/ABAP_REPOSITORY_SRV/"
LIMIT = 16 * 1024 * 1024


def list_apps(search, top):
    if not re.fullmatch(r"[A-Z0-9_]{1,30}", search.upper()):
        raise ValueError("Expected a BSP name prefix")
    result = handlers.run_sql(
        "SELECT obj_name, devclass FROM tadir WHERE pgmid = 'R3TR' AND object = 'WAPA' "
        f"AND obj_name LIKE '{search.upper().replace('_', '#_')}%' ESCAPE '#'", max_rows=top)
    if result.is_error:
        return result
    return {"apps": [{"app": name.strip(), "package": package.strip()}
                     for name, package in result.data["rows"][:top]],
            "limit_reached": len(result.data["rows"]) >= top, "scope": "BSP registrations, not UI5 proof"}


def bsp_name(app):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,29}", app):
        raise ValueError("Expected a plain BSP name")
    return app.upper()


def snapshot(raw):
    with ZipFile(BytesIO(raw)) as archive:
        members = archive.infolist()
        if len(members) > 3000 or sum(m.file_size for m in members) > LIMIT:
            raise ValueError("BSP runtime archive exceeds budget")
        files = {}
        for m in members:
            path = PurePosixPath(m.filename)
            if (path.is_absolute() or ".." in path.parts or "\\" in m.filename or ":" in m.filename
                    or (m.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError("Unsafe BSP archive path")
            if m.is_dir():
                continue
            if str(path) != m.filename or m.filename in files:
                raise ValueError("Ambiguous BSP archive path")
            files[m.filename] = hashlib.sha256(archive.read(m)).hexdigest()
        if "manifest.json" not in files:
            raise ValueError("No UI5 manifest at archive root")
        return files, json.loads(archive.read("manifest.json"))["sap.app"]["id"]


def artifact(project):
    root = Path(project).resolve() / "dist"
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Build a local dist first")
    buffer = BytesIO()
    total = 0
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for file in sorted(root.rglob("*")):
            relative = file.relative_to(root)
            if file.is_symlink() or any(part.startswith(".") for part in relative.parts):
                raise ValueError("Hidden files and symlinks are not deployable")
            if file.is_dir():
                continue
            total += file.stat().st_size
            if not file.is_file() or total > LIMIT or relative.parts[0] in ("test", "localService", "node_modules"):
                raise ValueError("Expected bounded runtime files only")
            archive.write(file, relative.as_posix())
    raw = buffer.getvalue()
    files, app_id = snapshot(raw)
    if app_id != inspect(project)["app_id"]:
        raise ValueError("Runtime and source app IDs differ")
    return raw, files, app_id


def remote(app):
    url = rap.runtime_url(ROOT) + f"Repositories('{bsp_name(app)}')"
    raw = rap._read(url, accept="application/json", max_bytes=LIMIT * 2,
                    params={"CodePage": "UTF8", "DownloadFiles": "RUNTIME"})
    record = json.loads(raw)["d"]
    if record.get("Name") != app.upper() or not record.get("ZipArchive"):
        raise ValueError("Runtime ZIP unavailable or BSP identity mismatch")
    return base64.b64decode(record["ZipArchive"], validate=True), record.get("Package")


def download(app, output_file):
    raw, package = remote(app)
    files, app_id = snapshot(raw)
    with os.fdopen(os.open(output_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(raw)
    return {"app_id": app_id, "package": package, "kind": "runtime_not_source",
            "file_count": len(files), "path": output_file, "sha256": hashlib.sha256(raw).hexdigest()}


def changes(before, after):
    return {"added": sorted(after.keys() - before.keys()), "deleted": sorted(before.keys() - after.keys()),
            "changed": sorted(k for k in before.keys() & after.keys() if before[k] != after[k])}


def diff(project, app, verify=False):
    _, files, app_id = artifact(project)
    raw, package = remote(app)
    previous, remote_id = snapshot(raw)
    delta = changes(previous, files)
    same = app_id == remote_id and not any(delta.values())
    return {"app_id": app_id, "remote_id": remote_id, "package": package, **delta,
            "status": ("passed" if same else "failed") if verify else ("identical" if same else "different")}


def deploy(project, app, package, transport, dry_run, confirm):
    config = client.active_config()
    identified_target = (config.environment_source == "explicit" if config.from_environment
                         else bool(config.profile_name))
    if (config.environment != "dev" or not identified_target
            or not config.allow_fiori_deploy or not config.allow_transport):
        return handlers.AdtResult(is_error=True, error_code=errors.WRITE_DISABLED,
                                  text="Requires DEV with Fiori deploy and transport permissions; "
                                       "env/dotenv connections must explicitly set SAP_ENVIRONMENT=dev")
    name = bsp_name(app)
    if not name.startswith(("Z", "Y")) or not re.fullmatch(r"[ZY][A-Z0-9_]{0,29}", package):
        raise ValueError("Use a customer BSP and transportable customer package")
    target = policy.target(config)
    policy.authorize_object(target, name, package=package)
    with client.connection_scope(config):
        _, tr = handlers._transport_detail(transport)
        request = tr["transport"]
        if (request["trkorr"] != transport or request["status"] != "D"
                or request["owner"] != config.username.upper()):
            raise ValueError("Expected an owned modifiable transport request")
        service = rap.read_odata(ROOT)
        if service.is_error:
            return service
        if "Repositories" not in service.data["entity_sets"]:
            raise ValueError("Missing Repositories entity set")
        raw, files, app_id = artifact(project)
        try:
            old, old_package = remote(name)
        except client.AdtHttpError as exc:
            if exc.status != 404:
                raise
            previous, method = {}, "POST"
        else:
            previous, remote_id = snapshot(old)
            if old_package != package or remote_id != app_id:
                raise ValueError("Existing package or UI5 app ID differs")
            method = "PUT"
        plan = {"app": name, "app_id": app_id, "target": target, "package": package,
                "transport": transport, "method": method, "sha256": hashlib.sha256(raw).hexdigest(),
                **changes(previous, files)}
        if dry_run:
            return {"plan": plan, "status": "preview"}
        confirm([json.dumps(plan, indent=2)])
        endpoint = rap.runtime_url(ROOT) + "Repositories" + (f"('{name}')" if method == "PUT" else "")
        content = base64.b64encode(raw).decode()
        payload = ('<entry xmlns="http://www.w3.org/2005/Atom" '
                   'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" '
                   'xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">'
                   '<content type="application/xml"><m:properties>'
                   f'<d:Name>{name}</d:Name><d:Package>{package}</d:Package>'
                   f'<d:Description>{name}</d:Description><d:ZipArchive>{content}</d:ZipArchive>'
                   '<d:Info/></m:properties></content></entry>')
        with client.isolated_session():
            client.prepare_csrf(fiori_repository=True)
            try:
                response = client.make_adt_request(
                    endpoint, method=method, data=payload.encode(), retry_csrf=False, allow_redirects=False,
                    extra_headers={"Content-Type": "application/atom+xml;type=entry;charset=UTF-8"},
                    params={"TransportRequest": transport, "CodePage": "'UTF8'", "SafeMode": "true"})
                if response.status_code in (200, 201, 204):
                    returned, assigned = remote(name)
                    if assigned == package and snapshot(returned) == (files, app_id):
                        return {"status": "verified", "plan": plan}
            except Exception:
                pass
            return handlers.AdtResult(is_error=True, error_code=errors.WRITE_INCOMPLETE,
                                      text="BSP deployment unverified. Inspect SAP before any retry.")
