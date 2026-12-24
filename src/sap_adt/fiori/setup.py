"""Install only the adapter and dependency versions shipped with this CLI."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .. import config
from ..identity import command_name

BUNDLE = Path(__file__).with_name("engine")
FILES = ("index.cjs", "package.json", "package-lock.json")


def _manifest():
    return json.loads((BUNDLE / "package.json").read_text(encoding="utf-8"))


def engine_path():
    configured = os.environ.get("WATT_FIORI_ENGINE")
    if configured:
        if not Path(configured).is_absolute():
            raise ValueError("WATT_FIORI_ENGINE must be an absolute directory")
        return Path(configured).resolve()
    digest = hashlib.sha256()
    for name in FILES:
        digest.update((BUNDLE / name).read_bytes())
    return config.CONFIG_DIR / "fiori" / digest.hexdigest()[:20]


def _complete(root):
    external = bool(os.environ.get("WATT_FIORI_ENGINE"))
    if not (root / "index.cjs").is_file() or (not external and root.is_symlink()):
        return False
    if not external and any(
            not (root / name).is_file() or (root / name).read_bytes() != (BUNDLE / name).read_bytes()
            for name in FILES):
        return False
    for name, version in _manifest()["dependencies"].items():
        package = root / "node_modules" / name / "package.json"
        try:
            installed = json.loads(package.read_text(encoding="utf-8"))["version"]
        except (OSError, KeyError, TypeError, ValueError):
            return False
        if installed != version and not external:
            return False
    return True


def _env():
    return {key: os.environ[key] for key in (
        "PATH", "SYSTEMROOT", "WINDIR", "HOME", "USERPROFILE", "LOCALAPPDATA",
        "APPDATA", "TEMP", "TMP", "TMPDIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
        "NODE_EXTRA_CA_CERTS",
    ) if key in os.environ}


def _node_version():
    node = shutil.which("node")
    if not node:
        return None
    try:
        version = subprocess.run([node, "--version"], env=_env(), capture_output=True,
                                 text=True, check=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return version


def _supported(version, node_range):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", version or ""):
        return False
    actual = tuple(map(int, version[1:].split(".")))
    for minimum in node_range.split(" || "):
        required = tuple(map(int, minimum.removeprefix("^").split(".")))
        if actual[0] == required[0] and actual >= required:
            return True
    return False


def _install(root, npm):
    config.CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.parent.mkdir(mode=0o700, exist_ok=True)
    with TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / "new"
        stage.mkdir(mode=0o700)
        for name in FILES:
            shutil.copyfile(BUNDLE / name, stage / name)
        try:
            subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund",
                            "--engine-strict", "--prefer-offline"], cwd=stage, env=_env(),
                           stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=600)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Fiori npm ci failed. Check npm, registry access and disk space, "
                             f"then retry {command_name()} fiori setup.") from exc
        if not _complete(stage):
            raise ValueError("Incomplete Fiori installation; check npm configuration.")
        # Never run npm ci against a working installation.
        previous = Path(tmp) / "previous"
        if root.is_symlink() or (root.exists() and not root.is_dir()):
            raise ValueError("Expected a managed engine directory")
        if root.exists():
            root.rename(previous)
        try:
            stage.rename(root)
        except OSError:
            if previous.exists():
                previous.rename(root)
            raise


def setup(check=False, upgrade=False, *, confirm=None):
    """Explicit setup authorizes npm; lazy callers must supply a confirmation callback."""
    if check and upgrade:
        raise ValueError("Choose either --check or --upgrade")
    root = engine_path()
    managed = not os.environ.get("WATT_FIORI_ENGINE")
    node_range = _manifest()["engines"]["node"]
    version = _node_version()
    npm = shutil.which("npm")
    ready = _complete(root)
    hint = f"Run {command_name()} fiori setup."
    problem = None
    if not _supported(version, node_range):
        problem = f"Install Node.js {node_range} with npm. {hint}"
    elif not managed and (not ready or upgrade):
        problem = "Fix or unset WATT_FIORI_ENGINE; external installations are not managed."
    elif not ready or upgrade:
        if not npm:
            problem = f"Install npm. {hint}"
        elif check:
            problem = hint
        elif confirm is not None and not confirm(root):
            problem = f"Optional Fiori engine not installed. {hint}"
        else:
            _install(root, npm)
    if problem and not check:
        raise ValueError(problem)
    return {"status": "failed" if problem else "ready", "path": str(root),
            "managed": managed, "node": version, "npm": npm, "hint": problem}
