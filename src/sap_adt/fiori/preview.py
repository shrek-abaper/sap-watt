"""Single-origin, GET-only development preview. Never forward browser headers."""
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import parse_qsl

from ..adt import client, rap
from ..evidence.artifacts import read_json
from .contract import describe
from .project import inspect, local_file, service_path
from .services import MAX_BYTES
from .validation import compare


def collection(root, name, query, fields):
    params = {}
    for key, value in parse_qsl(query, strict_parsing=True, max_num_fields=10):
        if key in params:
            raise ValueError("Duplicate option")
        if key in ("$top", "$skip"):
            if not value.isdecimal() or int(value) > (100 if key == "$top" else 10000):
                raise ValueError("Invalid page")
        elif key == "$select":
            if not set(value.split(",")) <= fields:
                raise ValueError("Unknown property")
        elif (key, value) not in {("$format", "json"), ("$inlinecount", "allpages"), ("$count", "true")}:
            raise ValueError("Unsupported query option")
        params[key] = value
    params.setdefault("$top", "20")
    raw = rap._read(root + name, accept="application/json", max_bytes=MAX_BYTES, params=params)
    body = json.loads(raw)
    data = body.get("d", body)
    rows = data.get("results", data.get("value"))
    if not isinstance(rows, list) or len(rows) > int(params["$top"]):
        raise ValueError("Expected bounded collection")
    for field in ("__next", "@odata.nextLink", "@odata.deltaLink"):
        data.pop(field, None)
    return json.dumps(body).encode()


def live(project, port, resources):
    info = inspect(project)
    uri = service_path(info["service"])
    with client.connection_scope(client.active_config()):
        result = rap.read_odata(uri)
        if result.is_error:
            return result
        contract = describe(result.raw, uri)
        report = compare(project, info, contract)
        if report["status"] != "passed":
            return report
        allowed = {e["name"]: {p["Name"] for p in e["properties"]} for e in contract["entities"]
                   if e["name"] in info["entities"] and rap._IDENTIFIER.fullmatch(e["name"])}
        root = Path(info["webapp"])
        manifest = read_json(root / "manifest.json")
        if contract["service"]["protocol"] == "V2":
            manifest["sap.ui5"]["models"][""].setdefault("settings", {})["useBatch"] = False
        else:
            manifest["sap.ui5"]["models"][""].setdefault("settings", {})["groupId"] = "$direct"
        origin = f"http://127.0.0.1:{port}"
        prefix = "/" + token_urlsafe(32) + "/"
        manifest["sap.app"]["dataSources"][info["data_source"]]["uri"] = prefix + "odata/"

        class Handler(BaseHTTPRequestHandler):
            timeout = 5

            def log_message(self, *args):
                pass

            def do_GET(self):
                if (self.headers.get("Host") != origin[7:] or self.headers.get("Origin", origin) != origin
                        or self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin")
                        or not self.path.startswith(prefix)):
                    return self.send_error(403)
                path, _, query = self.path[len(prefix):].partition("?")
                try:
                    if path == "manifest.json":
                        body, mime = json.dumps(manifest).encode(), "application/json"
                    elif path == "odata/$metadata":
                        body, mime = result.raw.encode(), "application/xml"
                    elif path.startswith("odata/"):
                        name = path[6:]
                        if name not in allowed:
                            return self.send_error(403)
                        body = collection(result.data["service_url"], name, query, allowed[name])
                        mime = "application/json"
                    else:
                        if path.startswith("resources/") and resources:
                            file = local_file(Path(resources), path[10:])
                        else:
                            file = local_file(root, path)
                        mime = mimetypes.guess_type(file)[0] or "application/octet-stream"
                        body = file.read_bytes()
                        if path == "index.html":
                            body = body.replace(b'src="/resources/', b'src="resources/')
                except (OSError, ValueError):
                    return self.send_error(400)
                except Exception:
                    return self.send_error(502)
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", "default-src 'self' data: blob:; "
                                 "script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                                 "connect-src 'self'; frame-ancestors 'none'; form-action 'none'")
                self.end_headers()
                self.wfile.write(body)

        with HTTPServer(("127.0.0.1", port), Handler) as server:
            print(json.dumps({"mode": "live", "url": origin + prefix + "index.html"}), flush=True)
            server.serve_forever()
