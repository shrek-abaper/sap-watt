"""Local UI5 projects and optional SAP Open UX Tools engine."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from ..adt import rap
from ..evidence.artifacts import read_json
from .contract import describe
from .services import MAX_BYTES


def engine_path():
    configured = os.environ.get("WATT_FIORI_ENGINE")
    if configured and not Path(configured).is_absolute():
        raise ValueError("WATT_FIORI_ENGINE must be an absolute directory")
    if configured:
        return Path(configured).resolve()
    return Path(__file__).resolve().parent.parent.parent.parent / "packaging/npm/fiori-engine"


def engine(operation, **options):
    root = engine_path()
    node = shutil.which("node")
    if not node or not (root / "index.cjs").is_file() or not (root / "node_modules").is_dir():
        raise ValueError("Install the optional Fiori engine and set WATT_FIORI_ENGINE to its directory")
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR") if k in os.environ}
    with TemporaryDirectory() as temp:
        env.update(HOME=temp, USERPROFILE=temp, TMPDIR=temp, TEMP=temp, TMP=temp,
                   SAP_UX_FIORI_TOOLS_DISABLE_TELEMETRY="true")
        body = json.dumps(dict(schema=1, operation=operation, temp=temp, **options))
        result = subprocess.run([node, str(root / "index.cjs")], cwd=temp, env=env,
                                input=body, text=True, capture_output=operation != "mock",
                                timeout=None if operation == "mock" else 90)
        if result.returncode:
            raise ValueError(f"Fiori engine {operation} failed (exit {result.returncode})")
        return result.stdout


def tooling(project, task):
    info = inspect(project)
    root = Path(info["webapp"])
    if any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("UI5 tooling requires regular project files")
    dest = root.parent / "dist"
    if task == "build" and (dest.exists() or dest.is_symlink()):
        raise ValueError("Move the previous dist directory before building")
    with TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp).resolve()
        shutil.copytree(root, stage / "webapp")
        (stage / "package.json").write_text('{"name":"watt-build","version":"1.0.0"}')
        (stage / "ui5.yaml").write_text(
            'specVersion: "4.0"\nmetadata:\n  name: watt-build\ntype: application\n'
            'builder:\n  resources:\n    excludes: ["/test/**", "/localService/**"]\n')
        result = engine(task, project=str(stage), dest=str(stage / "dist"))
        if task == "lint":
            reports = json.loads(result)
            for report in reports:
                path = Path(report["filePath"])
                if path.is_relative_to(stage):
                    report["filePath"] = str(root.parent / path.relative_to(stage))
            return {"reports": reports, "status": "failed" if any(
                row.get("errorCount") for row in reports) else "passed"}
        if read_json(stage / "dist/manifest.json")["sap.app"]["id"] != info["app_id"]:
            raise ValueError("Build app ID mismatch")
        (stage / "dist").rename(dest)
        return {"path": str(dest), "app_id": info["app_id"], "status": "built"}


def local_file(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Expected a file inside the project")
    return path


def inspect(project):
    webapp = Path(project).resolve() / "webapp"
    if webapp.is_symlink():
        raise ValueError("Expected a local webapp directory")
    manifest = read_json(local_file(webapp, "manifest.json"))
    app, ui5 = manifest["sap.app"], manifest["sap.ui5"]
    source = ui5.get("models", {}).get("", {}).get("dataSource", "mainService")
    services = app.get("dataSources", {})
    service = services.get(source, {})
    settings = service.get("settings", {})
    pages = manifest.get("sap.ui.generic.app", {}).get("pages", {})
    targets = ui5.get("routing", {}).get("targets", {})
    entities = {p.get("entitySet") for p in pages.values()}
    for target in targets.values():
        config = target.get("options", {}).get("settings", {})
        entities.add(config.get("entitySet") or config.get("contextPath", "").strip("/").split("/")[0])
    return {"app_id": app["id"], "webapp": str(webapp), "service": service.get("uri"),
            "data_source": source, "data_sources": list(services),
            "metadata": settings.get("localUri"), "odata_version": settings.get("odataVersion", "2.0"),
            "min_ui5": ui5.get("dependencies", {}).get("minUI5Version"),
            "pages": list(pages or targets), "entities": sorted(filter(None, entities))}


def service_path(uri):
    if not uri or not re.fullmatch(r"/sap/opu/odata4?/[A-Za-z0-9_;/=-]+", uri):
        raise ValueError("Use a relative SAP OData service root")
    return uri.rstrip("/") + "/"


def create(service, metadata, entity, app_id, output, ui5_version, template):
    if not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", app_id):
        raise ValueError("Use a lowercase dotted app ID")
    if not re.fullmatch(r"\d+\.\d+\.\d+", ui5_version):
        raise ValueError("Provide the target UI5 runtime version (x.y.z)")
    target = Path(output).absolute()
    if target.exists() or target.is_symlink():
        raise ValueError("Choose a new project directory")
    if metadata:
        with open(metadata, "rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Metadata exceeds 2 MiB")
        raw = raw.decode("utf-8")
        uri = service_path(service or "/sap/opu/odata/sap/LOCAL_SRV/")
    else:
        if not service:
            raise ValueError("Provide --service or --metadata")
        if re.fullmatch(r"\w+", service):
            service = f"/sap/opu/odata/sap/{service}/"
        result = rap.read_odata(service)
        if result.is_error:
            return result
        uri = service_path(urlsplit(result.data["service_url"]).path)
        raw = result.raw
    contract = describe(raw, uri)
    if not re.fullmatch(r"[A-Za-z_]\w*", entity) or entity not in {
            item["name"] for item in contract["entities"] if "properties" in item}:
        raise ValueError("Choose an entity set declared and resolved in metadata")
    with TemporaryDirectory(dir=target.parent) as temp:
        folder = Path(temp).resolve() / "app"
        engine("create", output=str(folder), id=app_id, metadata=raw, uri=uri,
               entity=entity, protocol=contract["service"]["protocol"], ui5=ui5_version)
        info = inspect(folder)
        if info["app_id"] != app_id or service_path(info["service"]) != uri or entity not in info["entities"]:
            raise ValueError("Generated manifest does not match the requested app and service")
        local_file(folder / "webapp", info["metadata"])
        index = local_file(folder / "webapp", "index.html")
        index.write_text(re.sub(r'https://ui5\.sap\.com/[^"]*resources/sap-ui-core\.js',
                                "/resources/sap-ui-core.js", index.read_text(encoding="utf-8")),
                         encoding="utf-8")
        target.mkdir(mode=0o700)
        for child in folder.iterdir():
            child.rename(target / child.name)
    return inspect(target)


def preview(project, port, resources):
    info = inspect(project)
    root = Path(info["webapp"])
    if any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("Preview does not serve symlinks")
    engine("mock", uri=service_path(info["service"]), webapp=str(root), port=port,
           metadata=str(local_file(root, info["metadata"])), resources=resources)
    return {"mode": "mock", "stopped": True}
