import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple, List, Dict, Any
from urllib.parse import urlsplit, urlunsplit

from . import credentials
from .identity import command_name
from .keystore.base import KeyStoreError

# Optional dotenv layer. The file location must be declared explicitly via
# the SAP_ADT_DOTENV environment variable (absolute path); the CLI never
# scans the current directory or guesses a skill root from its own install
# path.
_DOTENV_ENV_VAR = "SAP_ADT_DOTENV"

# Test seam: when set, wins over SAP_ADT_DOTENV (fresh modules per test get
# their own temporary .env; production leaves this None).
_DOTENV_OVERRIDE: Optional[Path] = None


def _skill_dotenv_path() -> Optional[Path]:
    if _DOTENV_OVERRIDE is not None:
        return _DOTENV_OVERRIDE
    declared = os.getenv(_DOTENV_ENV_VAR)
    return Path(declared) if declared else None

CONFIG_DIR = Path.home() / ".sap-adt-cli"
CONFIG_FILE = CONFIG_DIR / "config.json"
CONFIG_VERSION = 2
DEFAULT_PROFILE_NAME = "default"
PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")

_OLD_CONFIG_DIR = Path.home() / ".sap-abap-cli"
_OLD_CONFIG_FILE = _OLD_CONFIG_DIR / "config.json"

# Connection fields only. Write/transport flags have legacy global fallbacks;
# debugger permission is profile-only and never inherits those fallbacks.
_CONNECTION_FIELDS = ("url", "username", "password", "client", "language", "verify_ssl")



@dataclass
class SapConfig:
    url: str
    username: str
    password: str
    client: str
    language: str = "EN"
    verify_ssl: bool = True
    allow_write: bool = False
    allow_transport: bool = False
    # Name of the profile this connection was loaded from. None when the
    # connection comes from environment variables / .env rather than a profile.
    profile_name: Optional[str] = None
    # Logical environment: dev | qas | prd.
    environment: str = "dev"
    # Where the environment value came from: "explicit" (profile/env),
    # "inferred" (profile name substring) or "default".
    environment_source: str = "default"
    # True when the connection comes from SAP_* env vars / .env (no profile).
    from_environment: bool = False
    # Raw write intent on the env path, before prd hard-refusal forces the
    # effective flag to False. None on the profile path.
    env_write_requested: Optional[bool] = None
    env_transport_requested: Optional[bool] = None
    # Effective capability provenance for status reporting.
    write_source: str = "global"        # profile | global | env | hard-refused
    transport_source: str = "global"
    allow_debug: bool = False
    debug_source: str = "default"       # profile | default | env | hard-refused
    allow_execute: bool = False
    execute_source: str = "default"
    # None means unrestricted; an explicitly empty list denies every object.
    allowed_packages: Optional[List[str]] = None
    allowed_namespaces: Optional[List[str]] = None
    allow_fiori_deploy: bool = False
    fiori_deploy_source: str = "default"

    def base_url(self) -> str:
        from urllib.parse import urlparse
        parsed = urlparse(self.url.rstrip("/"))
        return f"{parsed.scheme}://{parsed.netloc}"

    @property
    def is_production(self) -> bool:
        return self.environment == "prd"

    def __repr__(self) -> str:
        # The highest-frequency real leak path is an exception traceback
        # printing this object; never include the password.
        return (
            f"SapConfig(url={self.url!r}, username={self.username!r}, "
            f"password='***', client={self.client!r}, profile_name={self.profile_name!r})"
        )


# ---------------------------------------------------------------------------
# Per-invocation profile selection (--profile / SAP_PROFILE)
# ---------------------------------------------------------------------------

# Set by the CLI group callback from the global --profile option. Kept as a
# module global so existing load_config() call sites need no arguments.
_profile_override: Optional[str] = None


def set_profile_override(name: Optional[str]) -> None:
    global _profile_override
    _profile_override = name or None


VALID_ENVIRONMENTS = ("dev", "qas", "prd")


def infer_environment(profile_name: Optional[str], explicit: Optional[str] = None,
                      ) -> Tuple[str, str]:
    """Return (environment, source). Explicit always beats inference.

    Substring matching is deliberately loose: a false prd only blocks writes
    (one explicit --environment fixes it), while a missed prd could open
    production. 'reproduce' matching 'prod' is accepted on purpose. Only the
    profile name is inspected, never the hostname.
    """
    if explicit:
        env = explicit.lower()
        if env not in VALID_ENVIRONMENTS:
            raise ValueError(
                f"Invalid environment '{explicit}'. Use dev, qas or prd."
            )
        return env, "explicit"
    if profile_name:
        low = profile_name.lower()
        if "prd" in low or "prod" in low:
            return "prd", "inferred"
        if "qas" in low or "qa" in low:
            return "qas", "inferred"
    return "dev", "default"


def effective_capabilities(section: dict, raw_global: dict, environment: str
                           ) -> Tuple[bool, bool, str, str]:
    """Merge profile-level flags with legacy global flags.

    prd profiles are hard-refused regardless of any flag. A profile-level
    declaration wins over the global fallback (which only applies when the
    profile section does not declare the flag).
    """
    if environment == "prd":
        return False, False, "hard-refused", "hard-refused"

    def one(key: str) -> Tuple[bool, str]:
        if key in section:
            return bool(section[key]), "profile"
        return bool(raw_global.get(key, False)), "global"

    w, ws = one("allow_write")
    t, ts = one("allow_transport")
    return w, t, ws, ts


def effective_debug_capability(section: dict, environment: str) -> Tuple[bool, str]:
    if environment == "prd":
        return False, "hard-refused"
    return section.get("allow_debug") is True, (
        "profile" if "allow_debug" in section else "default")


def effective_execute_capability(section: dict, environment: str) -> Tuple[bool, str]:
    if environment == "prd":
        return False, "hard-refused"
    return section.get("allow_execute") is True, (
        "profile" if "allow_execute" in section else "default")


def effective_fiori_deploy_capability(section: dict, raw: dict, environment: str) -> Tuple[bool, str]:
    if environment != "dev":
        return False, "hard-refused"
    if "allow_fiori_deploy" in section:
        return section["allow_fiori_deploy"] is True, "profile"
    if "allow_fiori_deploy" in raw:
        if not section.get("environment"):
            return False, "hard-refused"
        return raw["allow_fiori_deploy"] is True, "global"
    return False, "default"


def validate_profile_name(name: str) -> str:
    if not name or not PROFILE_NAME_RE.match(name):
        raise ValueError(
            f"Invalid profile name '{name}'. "
            "Use letters, digits, '_' or '-' only (e.g. dev, qas-1, prd_hq)."
        )
    return name


def validate_policy_list(value: Any, field: str) -> Optional[List[str]]:
    """Validate and normalize one object-policy dimension."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field} must be a list of nonempty strings")
    if len(value) > 100:
        raise ValueError(f"{field} may contain at most 100 entries")
    result = []
    for entry in value:
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError(f"{field} must contain only nonempty strings")
        result.append(entry.strip())
    return result


def _env_policy_list(key: str, dotenv: dict, field: str) -> Optional[List[str]]:
    value = _env_value(key, dotenv)
    if value is None:
        return None
    return validate_policy_list([part.strip() for part in value.split(",")], field)


class ConfigError(Exception):
    """Configuration/credential problem (mapped to exit tier 2)."""


class ProfileNotFoundError(ConfigError):
    """Requested profile does not exist (exit tier 2)."""


def _fail(message: str):
    raise ConfigError(message)


def _fail_profile(message: str):
    raise ProfileNotFoundError(message)


# ---------------------------------------------------------------------------
# .env / environment-variable support (single-environment override layer)
# ---------------------------------------------------------------------------

def _load_skill_dotenv() -> dict:
    path = _skill_dotenv_path()
    if path is None or not path.exists():
        return {}
    result = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1]
            if key:
                result[key] = value
    return result


def _env_value(key: str, dotenv: dict, default: str = None) -> Optional[str]:
    return os.getenv(key) or dotenv.get(key) or default


def _env_bool(key: str, dotenv: dict, default: bool = False) -> bool:
    value = _env_value(key, dotenv)
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "y", "on")


def _env_source(required_keys: list, dotenv: dict) -> str:
    env_keys = [key for key in required_keys if os.getenv(key)]
    dotenv_keys = [key for key in required_keys if not os.getenv(key) and dotenv.get(key)]
    dotenv_path = _skill_dotenv_path() or "(no dotenv configured)"
    if env_keys and dotenv_keys:
        return f"process environment + {dotenv_path} (overrides config profiles)"
    if env_keys:
        return "process environment (overrides config profiles)"
    return f"{dotenv_path} (overrides config profiles)"


# ---------------------------------------------------------------------------
# config.json v2 read/write and migration
# ---------------------------------------------------------------------------

def _write_raw(raw: Dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    raw = dict(raw)
    raw["version"] = CONFIG_VERSION
    fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(raw, f, indent=2)
    # O_CREAT only sets permissions on creation; tighten an existing file too.
    os.chmod(CONFIG_FILE, 0o600)


def _migrate_flat(data: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a v1 flat config (one connection at top level) to v2 profiles."""
    section = {field: data.get(field) for field in _CONNECTION_FIELDS}
    if section["language"] is None:
        section["language"] = "EN"
    if section["verify_ssl"] is None:
        section["verify_ssl"] = True
    return {
        "version": CONFIG_VERSION,
        "active_profile": DEFAULT_PROFILE_NAME,
        "allow_write": bool(data.get("allow_write", False)),
        "allow_transport": bool(data.get("allow_transport", False)),
        "profiles": {DEFAULT_PROFILE_NAME: section},
    }


def _migrate_old_dir_if_needed() -> None:
    if CONFIG_FILE.exists() or not _OLD_CONFIG_FILE.exists():
        return
    try:
        import shutil
        CONFIG_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
        shutil.copy2(_OLD_CONFIG_FILE, CONFIG_FILE)
        CONFIG_FILE.chmod(0o600)
        print(
            f"Config migrated: {_OLD_CONFIG_FILE} → {CONFIG_FILE}\n"
            f"Old directory {_OLD_CONFIG_DIR}/ can be removed manually.",
            file=sys.stderr,
        )
    except Exception as e:
        print(
            f"WARNING: Could not migrate config from {_OLD_CONFIG_FILE}: {e}\n"
            f"Run `{command_name()} configure` to set up credentials.",
            file=sys.stderr,
        )


def _migrate_plaintext_passwords(data: Dict[str, Any]) -> Dict[str, Any]:
    """Move legacy plaintext profile passwords into the selected keystore.

    Idempotent: profiles without a password field are untouched, so
    repeat runs have no side effects. No .bak file is created (backup
    copies are a common leak source). When no writable backend exists the
    plaintext field is retained as a read-only legacy path and warned
    about, rather than locking the user out.
    """
    profiles = data.get("profiles") or {}
    migrated = []  # (profile, backend)
    failed = []
    for name, section in profiles.items():
        password = section.get("password") if isinstance(section, dict) else None
        if not password:
            continue
        try:
            backend = credentials.save(name, section.get("username") or "", password)
        except KeyStoreError as e:
            failed.append((name, str(e)))
            continue
        del section["password"]
        migrated.append((name, backend))

    if migrated:
        _write_raw(data)
        names = ", ".join(name for name, _b in migrated)
        backends = ", ".join(sorted({backend for _n, backend in migrated}))
        print(
            f"WARNING: migrated {len(migrated)} password(s) stored in plain text "
            f"({names}) from {CONFIG_FILE} into the keystore ({backends}).\n"
            "These passwords previously sat on disk unencrypted — change them "
            "on the SAP side (SU01 / password reset), then run `configure` to "
            "store the new ones. No backup copy was created.",
            file=sys.stderr,
        )
    for name, reason in failed:
        print(
            f"WARNING: profile '{name}' keeps its password in plain text in "
            f"{CONFIG_FILE} because no writable keystore is available ({reason}).\n"
            "Run `credentials doctor`, then re-run any command to migrate.",
            file=sys.stderr,
        )
    return data


def _read_raw(*, migrate: bool = True) -> Optional[Dict[str, Any]]:
    """Load normalized v2 config dict. Returns {} when absent, None when corrupt."""
    if migrate:
        _migrate_old_dir_if_needed()
    path = CONFIG_FILE if migrate or CONFIG_FILE.exists() else _OLD_CONFIG_FILE
    if not path.exists():
        return {}
    try:
        with path.open() as f:
            data = json.load(f)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if "profiles" not in data:
        data = _migrate_flat(data)
        if migrate:
            _write_raw(data)
    data.setdefault("version", CONFIG_VERSION)
    data.setdefault("active_profile", None)
    data.setdefault("allow_write", False)
    data.setdefault("allow_transport", False)
    data.setdefault("profiles", {})
    if migrate:
        _migrate_plaintext_passwords(data)
    return data


# ---------------------------------------------------------------------------
# Profile resolution
# ---------------------------------------------------------------------------

def _select_profile_name(raw: Dict[str, Any], explicit: Optional[str] = None) -> Optional[str]:
    profiles = raw.get("profiles") or {}
    name = explicit or _profile_override or os.getenv("SAP_PROFILE") or raw.get("active_profile")
    if name:
        if name not in profiles:
            available = ", ".join(sorted(profiles)) or "(none configured)"
            _fail_profile(
                f"Profile '{name}' not found in {CONFIG_FILE}.\n"
                f"Available profiles: {available}\n"
                f"Configure it with `configure --profile {name}` or list with `profile list`."
            )
        return name
    # No explicit/active profile: be lenient when exactly one environment exists.
    if len(profiles) == 1:
        return next(iter(profiles))
    return None


def _stored_password(name: str, username: str) -> Optional[str]:
    """Return the keystore password for a profile, or None when not stored."""
    try:
        return credentials.load(name, username, interactive=False).password
    except KeyStoreError:
        return None


def _config_from_section(
    name: str, section: Dict[str, Any], raw: Dict[str, Any]
) -> SapConfig:
    # Plaintext 'password' only exists for profiles that could not be migrated
    # because no writable backend was available (read-only legacy path).
    password = section.get("password") or _stored_password(name, section.get("username") or "")
    if not password:
        _fail(
            f"Profile '{name}' has no password in the keystore. Run "
            f"`credentials set {name}` or re-run `configure --profile {name}`."
        )
    try:
        environment, env_source = infer_environment(
            name, section.get("environment")
        )
        allow_write, allow_transport, wsrc, tsrc = effective_capabilities(
            section, raw, environment
        )
        allow_debug, dsrc = effective_debug_capability(section, environment)
        allow_execute, esrc = effective_execute_capability(section, environment)
        allow_fiori_deploy, fsrc = effective_fiori_deploy_capability(section, raw, environment)
        return SapConfig(
            url=section["url"],
            username=section["username"],
            password=password,
            client=section["client"],
            language=section.get("language", "EN"),
            verify_ssl=section.get("verify_ssl", True),
            allow_write=allow_write,
            allow_transport=allow_transport,
            profile_name=name,
            environment=environment,
            environment_source=env_source,
            write_source=wsrc,
            transport_source=tsrc,
            allow_debug=allow_debug,
            debug_source=dsrc,
            allow_execute=allow_execute,
            execute_source=esrc,
            allow_fiori_deploy=allow_fiori_deploy,
            fiori_deploy_source=fsrc,
            allowed_packages=validate_policy_list(
                section.get("allowed_packages"), "allowed_packages"),
            allowed_namespaces=validate_policy_list(
                section.get("allowed_namespaces"), "allowed_namespaces"),
        )
    except KeyError as e:
        _fail(f"Profile '{name}' in {CONFIG_FILE} is missing required field {e}. Re-run `configure --profile {name}`.")


def load_env_connection(profile: Optional[str] = None) -> Tuple[Optional[SapConfig], Optional[str]]:
    """Return (config, source) from process env + explicit dotenv only.

    Same all-or-nothing rule as the full resolution: all four required
    SAP_* keys must resolve from the two env layers or no connection is
    built — profiles are never consulted here. Used by
    load_config_with_source and by the transport legacy path, which must
    not silently fall back to profiles.
    """
    dotenv = _load_skill_dotenv()
    required_keys = ["SAP_URL", "SAP_USERNAME", "SAP_PASSWORD", "SAP_CLIENT"]

    url = _env_value("SAP_URL", dotenv)
    username = _env_value("SAP_USERNAME", dotenv)
    password = _env_value("SAP_PASSWORD", dotenv)
    client = _env_value("SAP_CLIENT", dotenv)

    if url and username and password and client:
        # Env/.env provide a complete connection: they override every profile.
        source_keys = required_keys + [
            "SAP_LANGUAGE",
            "SAP_VERIFY_SSL",
            "SAP_ALLOW_WRITE",
            "SAP_ALLOW_TRANSPORT",
            "SAP_ALLOW_DEBUG",
            "SAP_ALLOW_EXECUTE",
            "SAP_ALLOW_FIORI_DEPLOY",
            "SAP_ALLOWED_PACKAGES",
            "SAP_ALLOWED_NAMESPACES",
            "SAP_ENVIRONMENT",
        ]
        selected = profile or _profile_override or os.getenv("SAP_PROFILE")
        env_explicit = _env_value("SAP_ENVIRONMENT", dotenv)
        environment, env_source = infer_environment(selected, env_explicit)
        if env_explicit:
            # SAP_ENVIRONMENT is explicit; inference used the provided value.
            env_source = "explicit"
        raw_write = _env_bool("SAP_ALLOW_WRITE", dotenv)
        raw_transport = _env_bool("SAP_ALLOW_TRANSPORT", dotenv)
        allow_write, allow_transport = raw_write, raw_transport
        allow_debug = _env_bool("SAP_ALLOW_DEBUG", dotenv)
        allow_execute = _env_bool("SAP_ALLOW_EXECUTE", dotenv)
        fiori_dev = environment == "dev" and env_source == "explicit"
        allowed_packages = _env_policy_list(
            "SAP_ALLOWED_PACKAGES", dotenv, "SAP_ALLOWED_PACKAGES")
        allowed_namespaces = _env_policy_list(
            "SAP_ALLOWED_NAMESPACES", dotenv, "SAP_ALLOWED_NAMESPACES")
        wsrc = tsrc = "env"
        dsrc = "env"
        if environment == "prd":
            # Same hard refusal as a prd profile; env cannot override it.
            allow_write = allow_transport = False
            allow_debug = False
            allow_execute = False
            wsrc = tsrc = "hard-refused"
            dsrc = "hard-refused"
        return SapConfig(
            url=url,
            username=username,
            password=password,
            client=client,
            language=_env_value("SAP_LANGUAGE", dotenv, "EN"),
            verify_ssl=_env_value("SAP_VERIFY_SSL", dotenv, "1") != "0",
            allow_write=allow_write,
            allow_transport=allow_transport,
            profile_name=selected,
            environment=environment,
            environment_source=env_source,
            from_environment=True,
            env_write_requested=raw_write,
            env_transport_requested=raw_transport,
            write_source=wsrc,
            transport_source=tsrc,
            allow_debug=allow_debug,
            debug_source=dsrc,
            allow_execute=allow_execute,
            execute_source="hard-refused" if environment == "prd" else "env",
            allow_fiori_deploy=fiori_dev and _env_bool("SAP_ALLOW_FIORI_DEPLOY", dotenv),
            fiori_deploy_source="env" if fiori_dev else "hard-refused",
            allowed_packages=allowed_packages,
            allowed_namespaces=allowed_namespaces,
        ), _env_source(source_keys, dotenv)
    return None, None


def load_config_with_source(profile: Optional[str] = None) -> Tuple[Optional[SapConfig], Optional[str]]:
    config, source = load_env_connection(profile)
    if config is not None:
        return config, source

    raw = _read_raw()
    if raw is None:
        return None, None
    profiles = raw.get("profiles") or {}
    if not profiles:
        return None, None

    name = _select_profile_name(raw, explicit=profile)
    if name is None:
        return None, None

    config = _config_from_section(name, profiles[name], raw)
    return config, f"{CONFIG_FILE} (profile '{name}')"


def load_config(profile: Optional[str] = None) -> Optional[SapConfig]:
    config, _ = load_config_with_source(profile)
    return config


def load_profile_connection(name: str) -> SapConfig:
    """Resolve an explicitly named comparison target, never SAP_* overrides."""
    validate_profile_name(name)
    raw = _read_raw()
    if raw is None or name not in (raw.get("profiles") or {}):
        raise ProfileNotFoundError(f"Profile '{name}' does not exist")
    return _config_from_section(name, raw["profiles"][name], raw)


def get_config(profile: Optional[str] = None) -> SapConfig:
    config = load_config(profile)
    if config is None:
        raise ConfigError(f"Not configured. Run: {command_name()} configure")
    return config


# ---------------------------------------------------------------------------
# Profile management (configure / profile list|use|remove)
# ---------------------------------------------------------------------------

def list_profiles() -> Optional[List[Dict[str, Any]]]:
    raw = _read_raw()
    if raw is None:
        return None
    active = raw.get("active_profile")
    result = []
    for name, section in sorted((raw.get("profiles") or {}).items()):
        env, env_src = infer_environment(name, section.get("environment"))
        result.append({
            "name": name,
            "active": name == active,
            "url": section.get("url", ""),
            "username": section.get("username", ""),
            "client": section.get("client", ""),
            "language": section.get("language", "EN"),
            "verify_ssl": section.get("verify_ssl", True),
            "environment": env,
            "environment_source": env_src,
        })
    return result


def get_global_capabilities() -> Tuple[bool, bool]:
    raw = _read_raw() or {}
    return bool(raw.get("allow_write", False)), bool(raw.get("allow_transport", False))


def save_profile(
    *,
    name: str,
    url: str,
    username: str,
    password: str,
    client: str,
    language: str = "EN",
    verify_ssl: bool = True,
    allow_write: Optional[bool] = None,
    allow_transport: Optional[bool] = None,
    allow_debug: Optional[bool] = None,
    allow_execute: Optional[bool] = None,
    allow_fiori_deploy: Optional[bool] = None,
    environment: Optional[str] = None,
    allowed_packages: Optional[List[str]] = None,
    allowed_namespaces: Optional[List[str]] = None,
) -> SapConfig:
    """Create/update one profile and make it the active profile.

    Non-secret fields (including per-profile capability flags and
    environment) go into the profile section; the password goes to the
    keystore. ``None`` capability flags leave the existing section value
    untouched (never written to the legacy global keys here).
    """
    validate_profile_name(name)
    raw = _read_raw() or {}
    profiles = raw.setdefault("profiles", {})
    existing = profiles.get(name) or {}

    env, _ = infer_environment(name, environment or existing.get("environment"))
    section = {
        "url": url.rstrip("/"),
        "username": username,
        "client": client,
        "language": language or existing.get("language") or "EN",
        "verify_ssl": verify_ssl,
        "environment": env,
    }
    # Carry over unspecified profile-level flags rather than resetting them.
    for key, val in (("allow_write", allow_write),
                     ("allow_transport", allow_transport),
                     ("allow_debug", allow_debug),
                     ("allow_execute", allow_execute),
                     ("allow_fiori_deploy", allow_fiori_deploy)):
        if val is None:
            if key in existing:
                section[key] = existing[key]
        else:
            section[key] = bool(val)
    for key, val in (("allowed_packages", allowed_packages),
                     ("allowed_namespaces", allowed_namespaces)):
        if val is None:
            if key in existing:
                section[key] = validate_policy_list(existing[key], key)
        else:
            section[key] = validate_policy_list(val, key)
    profiles[name] = section
    raw["active_profile"] = name

    effective_password = ""
    if password:
        credentials.save(name, username, password)
        effective_password = password
    else:
        effective_password = _stored_password(name, username) or ""

    _write_raw(raw)

    w, t, wsrc, tsrc = effective_capabilities(section, raw, env)
    d, dsrc = effective_debug_capability(section, env)
    e, esrc = effective_execute_capability(section, env)
    f, fsrc = effective_fiori_deploy_capability(section, raw, env)
    return SapConfig(
        url=section["url"],
        username=username,
        password=effective_password,
        client=client,
        language=section["language"],
        verify_ssl=verify_ssl,
        allow_write=w,
        allow_transport=t,
        profile_name=name,
        environment=env,
        write_source=wsrc,
        transport_source=tsrc,
        allow_debug=d,
        debug_source=dsrc,
        allow_execute=e,
        execute_source=esrc,
        allow_fiori_deploy=f,
        fiori_deploy_source=fsrc,
        allowed_packages=section.get("allowed_packages"),
        allowed_namespaces=section.get("allowed_namespaces"),
    )


_POLICY_UNSET = object()


def update_profile_policy(
    name: str,
    *,
    allowed_packages: Any = _POLICY_UNSET,
    allowed_namespaces: Any = _POLICY_UNSET,
) -> Dict[str, Optional[List[str]]]:
    """Replace or clear policy dimensions without changing other profile data."""
    validate_profile_name(name)
    raw = _read_raw()
    if raw is None:
        _fail(f"Could not parse {CONFIG_FILE}. Fix or remove the file.")
    profiles = raw.get("profiles") or {}
    if name not in profiles:
        raise ProfileNotFoundError(f"Profile '{name}' does not exist")
    section = profiles[name]
    for key, value in (("allowed_packages", allowed_packages),
                       ("allowed_namespaces", allowed_namespaces)):
        if value is not _POLICY_UNSET:
            section[key] = validate_policy_list(value, key)
    _write_raw(raw)
    return {key: section.get(key) for key in
            ("allowed_packages", "allowed_namespaces")}


def set_global_capabilities(allow_write: bool, allow_transport: bool,
                            allow_fiori_deploy: Optional[bool] = None) -> None:
    """Write the LEGACY global fallback switches (top-level config keys)."""
    raw = _read_raw() or {}
    raw["allow_write"] = bool(allow_write)
    raw["allow_transport"] = bool(allow_transport)
    if allow_fiori_deploy is not None:
        raw["allow_fiori_deploy"] = allow_fiori_deploy
    _write_raw(raw)


def set_active_profile(name: str) -> None:
    validate_profile_name(name)
    raw = _read_raw() or {}
    if name not in (raw.get("profiles") or {}):
        available = ", ".join(sorted(raw.get("profiles") or {})) or "(none configured)"
        raise ValueError(f"Profile '{name}' not found. Available profiles: {available}")
    raw["active_profile"] = name
    _write_raw(raw)


def remove_profile(name: str) -> None:
    raw = _read_raw() or {}
    profiles = raw.setdefault("profiles", {})
    if name not in profiles:
        raise ValueError(f"Profile '{name}' not found.")
    if raw.get("active_profile") == name:
        raise ValueError(
            f"Profile '{name}' is currently active. "
            f"Run `profile use <other>` first, then remove it."
        )
    del profiles[name]
    _write_raw(raw)
    # Purge the password from every writable backend; failure must not
    # leave an orphaned secret silently.
    removed = credentials.forget(name)
    if removed:
        print(f"Removed password from keystore(s): {', '.join(removed)}", file=sys.stderr)


def save_config_from_flags(
    url: Optional[str],
    username: Optional[str],
    password: Optional[str],
    client: Optional[str],
    language: Optional[str] = None,
    verify_ssl: Optional[bool] = True,
    allow_write: Optional[bool] = False,
    allow_transport: Optional[bool] = False,
    profile: Optional[str] = None,
    environment: Optional[str] = None,
    profile_scope: bool = False,
    global_write: Optional[bool] = None,
    global_transport: Optional[bool] = None,
    allow_debug: Optional[bool] = None,
    allow_execute: Optional[bool] = None,
    allow_fiori_deploy: Optional[bool] = None,
    allowed_packages: Optional[List[str]] = None,
    allowed_namespaces: Optional[List[str]] = None,
    global_fiori_deploy: Optional[bool] = None,
) -> SapConfig:
    raw = _read_raw() or {}
    name = profile or os.getenv("SAP_PROFILE") or raw.get("active_profile") or DEFAULT_PROFILE_NAME
    validate_profile_name(name)
    existing = (raw.get("profiles") or {}).get(name, {})

    resolved_url = url or existing.get("url")
    resolved_username = username or existing.get("username")
    # SAP_PASSWORD is accepted as a documented alternative to --password
    # (avoids exposing the password in shell history / process listings).
    # An existing keystore entry satisfies the required-field check.
    new_password = password or os.getenv("SAP_PASSWORD") or existing.get("password")
    resolved_password = new_password or _stored_password(name, resolved_username or "")
    resolved_client = client or existing.get("client")
    resolved_language = language or existing.get("language") or "EN"
    if verify_ssl is None:
        verify_ssl = existing.get("verify_ssl", True)

    missing = [label for label, val in [
        ("--url", resolved_url),
        ("--username", resolved_username),
        ("--password", resolved_password),
        ("--client", resolved_client),
    ] if not val]

    if missing:
        raise ConfigError(
            f"Missing required fields for profile '{name}': {', '.join(missing)}"
        )

    if profile_scope:
        w = allow_write if existing or allow_write is not None else False
        t = allow_transport if existing or allow_transport is not None else False
    else:
        # Legacy: top-level fallback switches; profile section inherits.
        w, t = None, None

    config = save_profile(
        name=name,
        url=resolved_url,
        username=resolved_username,
        password=new_password or "",
        client=resolved_client,
        language=resolved_language,
        verify_ssl=verify_ssl,
        allow_write=w,
        allow_transport=t,
        allow_debug=allow_debug,
        allow_execute=allow_execute,
        allow_fiori_deploy=allow_fiori_deploy,
        environment=environment,
        allowed_packages=allowed_packages,
        allowed_namespaces=allowed_namespaces,
    )
    if not profile_scope:
        # Non-scoped call (legacy wizard/flag path): write top-level keys.
        set_global_capabilities(allow_write, allow_transport)
    elif any(flag is not None for flag in (global_write, global_transport, global_fiori_deploy)):
        cur_raw = _read_raw() or {}
        set_global_capabilities(
            global_write if global_write is not None
            else bool(cur_raw.get("allow_write", False)),
            global_transport if global_transport is not None
            else bool(cur_raw.get("allow_transport", False)),
            global_fiori_deploy,
        )
        if global_fiori_deploy is not None:
            cur_raw["allow_fiori_deploy"] = global_fiori_deploy
            config.allow_fiori_deploy, config.fiori_deploy_source = effective_fiori_deploy_capability(
                cur_raw["profiles"][name], cur_raw, config.environment)
    print(f"Profile '{name}' saved to {CONFIG_FILE} (active profile: {name})")
    print("Password stored in the keystore; run `credentials doctor` to see which backend is in use.")
    return config


def _wizard_url(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return "(cannot display URL)"
    if not parts.netloc:
        return "(cannot display URL)"
    authority = parts.netloc.rsplit("@", 1)[-1]
    return urlunsplit((parts.scheme, authority, parts.path, "", ""))


def run_configure_wizard(profile: Optional[str] = None) -> Optional[SapConfig]:
    import getpass
    import warnings

    raw = _read_raw(migrate=False) or {}
    existing_name = raw.get("active_profile")
    default_name = profile or os.getenv("SAP_PROFILE") or existing_name or DEFAULT_PROFILE_NAME

    def _prompt(label: str, default: Optional[str] = None, display: Optional[str] = None) -> str:
        hint = f" [{display or default}]" if default else ""
        return input(f"{label}{hint}: ").strip() or (default or "")

    def _yes_no(label: str, default: bool) -> bool:
        while True:
            answer = _prompt(label + " (y/n)", "y" if default else "n").lower()
            if answer in ("y", "yes", "n", "no"):
                return answer in ("y", "yes")
            print("Enter y or n.")

    print(f"\n{command_name()} - Connection Setup")
    print("=" * 40)

    name = _prompt("Profile name (e.g. dev, qas, prd)", default_name)
    try:
        validate_profile_name(name)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    existing = (raw.get("profiles") or {}).get(name, {})
    current_environment, _ = infer_environment(name, existing.get("environment"))
    while True:
        environment = _prompt("SAP environment (dev/qas/prd)", current_environment).lower()
        if environment in VALID_ENVIRONMENTS:
            break
        print("Enter dev, qas or prd.")

    existing_url = existing.get("url")
    url = _prompt("SAP System URL (e.g. https://my-sap.example.com:8000)", existing_url,
                  _wizard_url(existing_url) if existing_url else None).rstrip("/")
    username = _prompt("SAP Username", existing.get("username"))
    legacy_password = existing.get("password")
    has_stored = bool(legacy_password or _stored_password(name, existing.get("username") or username))
    password_hint = " (blank = keep existing)" if has_stored else ""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass(f"SAP Password{password_hint}: ").strip()
    except getpass.GetPassWarning:
        print("Error: Hidden password input is unavailable; use an interactive terminal.",
              file=sys.stderr)
        sys.exit(1)
    client = _prompt("SAP Client (e.g. 100)", existing.get("client"))
    language = _prompt("Language code", existing.get("language") or "EN")
    verify_ssl = _yes_no("Verify SSL certificate", existing.get("verify_ssl", True))

    if not url or not username or not (password or has_stored) or not client:
        print("Error: URL, username, password and client are all required.", file=sys.stderr)
        sys.exit(1)

    def capabilities(section, env):
        write, transport, write_source, transport_source = effective_capabilities(section, raw, env)
        return {
            "allow_write": (write, write_source),
            "allow_transport": (transport, transport_source),
            "allow_debug": effective_debug_capability(section, env),
            "allow_execute": effective_execute_capability(section, env),
            "allow_fiori_deploy": effective_fiori_deploy_capability(section, raw, env),
        }

    labels = {
        "allow_write": ("Source write", "modify or activate source"),
        "allow_transport": ("Transport write", "create, change or release transports"),
        "allow_debug": ("ABAP debugger", "can pause/run application code"),
        "allow_execute": ("ABAP execution", "can change business data"),
        "allow_fiori_deploy": ("Fiori/BSP deployment", "DEV only; also requires transport approval"),
    }
    current = capabilities(existing, current_environment)
    pending = {**existing, "environment": environment}
    updates = {}
    print("\nPermissions for this profile (operations still require their own approval):")
    for key, (enabled, source) in capabilities(pending, environment).items():
        if source == "hard-refused":
            continue
        label, detail = labels[key]
        requested = _yes_no(f"Enable {label} ({detail})", bool(existing) and current[key][0])
        if requested != enabled or not existing:
            pending[key] = updates[key] = requested

    print("\nConfiguration preview (local only; SAP connection not tested)")
    print(f"Profile:             {name} (becomes active on save)")
    print(f"Environment:         {environment}")
    print(f"SAP URL:             {_wizard_url(url)}")
    print(f"SAP Username:        {username}")
    print(f"SAP Client:          {client}")
    print(f"Language:            {language}")
    print(f"SSL verification:    {'enabled' if verify_ssl else 'disabled'}")
    password_action = ("will be updated" if has_stored else "will be set") if password else "keep existing"
    print(f"SAP Password:        {password_action}")
    for key, (enabled, source) in capabilities(pending, environment).items():
        print(f"{labels[key][0]}: {'enabled' if enabled else 'disabled'} ({source})")
    for key, label in (("allowed_packages", "Package policy"), ("allowed_namespaces", "Namespace policy")):
        limit = validate_policy_list(existing.get(key), key)
        value = "unrestricted" if limit is None else ", ".join(limit) if limit else "deny all"
        print(f"{label}: {value}")
    print("Edit package/namespace limits with 'profile policy'.")
    legacy = [
        f"{label}={'enabled' if enabled else 'disabled'}"
        for label, enabled in (("source write", bool(raw.get("allow_write"))),
                               ("transport write", bool(raw.get("allow_transport"))),
                               ("Fiori/BSP deploy", raw.get("allow_fiori_deploy") is True))
    ]
    print(f"Legacy global fallbacks (unchanged): {', '.join(legacy)}")
    if not _yes_no("Save this profile", False):
        print("Cancelled. No changes saved.")
        return None

    config = save_profile(
        name=name,
        url=url,
        username=username,
        password=password or legacy_password or "",
        client=client,
        language=language,
        verify_ssl=verify_ssl,
        environment=environment,
        **updates,
    )
    print(f"\nProfile '{name}' saved to {CONFIG_FILE} (active profile: {name})")
    return config
