"""Operation annotations and explicit target binding; never grants permission."""
from __future__ import annotations

import fnmatch
import hashlib
import json
from urllib.parse import urlsplit


class PolicyDenied(ValueError):
    """An object is outside the configured package/namespace policy."""


def object_rules(target):
    rules = target.get("object_policy")
    if rules is None:
        return {}
    if not isinstance(rules, dict):
        raise PolicyDenied("Invalid object policy; operation denied")
    return rules


def _policy_patterns(rules, key):
    from .config import validate_policy_list
    try:
        return validate_policy_list(rules.get(key), key)
    except ValueError as exc:
        raise PolicyDenied(f"Invalid {key}; operation denied") from exc


def authorize_object(target, name, *, package=None, uri=None):
    """Authorize one object against both configured policy dimensions.

    Returns the confirmed package when package attribution was supplied or
    resolved. Missing package metadata is denied rather than treated as safe.
    """
    rules = object_rules(target)
    namespaces = _policy_patterns(rules, "allowed_namespaces")
    packages = _policy_patterns(rules, "allowed_packages")

    if namespaces is not None:
        object_name = name.casefold() if isinstance(name, str) else ""
        if not any(object_name.startswith(prefix.casefold()) for prefix in namespaces):
            raise PolicyDenied(f"Object '{name}' is outside the allowed namespaces")

    if packages is not None:
        if not package:
            if not uri:
                raise PolicyDenied(
                    f"Package for object '{name}' is unavailable; operation denied")
            try:
                from .adt import development
                package = development.metadata(uri)["package"]
            except Exception as exc:
                raise PolicyDenied(
                    f"Package for object '{name}' could not be confirmed; "
                    "operation denied") from exc
        if not isinstance(package, str) or not package.strip():
            raise PolicyDenied(
                f"Package for object '{name}' is unconfirmed; operation denied")
        package_name = package.casefold()
        if not any(fnmatch.fnmatchcase(package_name, pattern.casefold())
                   for pattern in packages):
            raise PolicyDenied(
                f"Package '{package}' for object '{name}' is not allowed")
    return package


def target(config):
    base_url = (config.base_url() if callable(getattr(config, "base_url", None))
                else getattr(config, "url", ""))
    parsed = urlsplit(base_url or "")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    hostname = parsed.hostname.lower() if parsed.hostname else None
    identity = {
        "origin": (f"{parsed.scheme.lower()}://{hostname}:{port}"
                   if hostname else None),
        "client": str(getattr(config, "client", "")),
        "environment": getattr(config, "environment", "dev"),
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    object_policy = {
        "allowed_packages": getattr(config, "allowed_packages", None),
        "allowed_namespaces": getattr(config, "allowed_namespaces", None),
    }
    return {
        **identity, "profile": getattr(config, "profile_name", None),
        "connection_source": "environment" if getattr(config, "from_environment", False) else "profile",
        "fingerprint": fingerprint,
        "identity_verification": "configured-target-not-server-attested",
        # Keep both flat fields for mutation-target persistence and the nested
        # form consumed by object_rules(target).
        **object_policy,
        "object_policy": object_policy,
    }


def validate_target(config, *, environment=None, client=None, fingerprint=None):
    actual = target(config)
    for key, expected in (("environment", environment), ("client", client),
                          ("fingerprint", fingerprint)):
        if expected is not None and actual[key] != expected:
            raise ValueError(f"Target {key} differs from the explicitly expected value; no operation performed")
    return actual


def operation(command, params=None):
    params = params or {}
    approval = "not_required"
    if command in ("run-class", "run-report", "run-abap", "run-function",
                   "transport check", "runtime workprocesses"):
        kind, risk, approval = "execution", "high", "fresh_confirmation_or_bound_plan"
    elif command == "run-unit-test":
        risks = set(params.get("risk_level", ("harmless",)))
        kind, risk = "execution", "medium"
        if risks - {"harmless"}:
            risk, approval = "high", "fresh_confirmation_or_bound_plan"
    elif command == "fiori deploy":
        kind, risk, approval = "fiori_deploy", "high", "fresh_confirmation"
    elif command in ("write-source", "write-definition", "create-object",
                     "delete-object", "activate", "apply-change-set"):
        kind, risk, approval = "source_write", "high", "fresh_confirmation"
    elif command in ("create-transport", "update-transport",
                     "remove-tr-object", "delete-transport",
                     "release-transport"):
        kind, risk, approval = "transport_write", "high", "fresh_confirmation"
    elif command.startswith("debug "):
        read = command in ("debug status", "debug stack", "debug vars")
        kind, risk = ("read", "low") if read else ("debug_control", "high")
        if not read:
            approval = "session_scoped_consent"
    elif command in ("unit skeleton", "diagnose", "git export", "fiori export", "fiori create",
                     "fiori download", "fiori build",
                     "delivery pack", "transport collect") or (
            command == "git trace" and params.get("output_file")) or (
            command in ("config-data read", "quality-check") and params.get("output_file")):
        kind, risk = "local_write", "low"
    elif (command.startswith(("profile ", "credentials ")) or command in ("configure", "update")
          or (command == "fiori setup" and not params.get("check"))):
        kind, risk = "local_maintenance", "medium"
    else:
        kind, risk = "read", "low"
    return {
        "type": kind, "risk_level": risk, "approval_required": approval != "not_required",
        "approval_mechanism": approval, "approval_identity": "not_attested_by_cli",
        "dry_run": bool(params.get("dry_run")),
    }


def error_category(code):
    from . import errors
    if code in (errors.CONFIG_MISSING, errors.PROFILE_NOT_FOUND):
        return "configuration"
    if code == errors.AUTH_FAILED:
        return "authentication_or_authorization"
    if code in errors.GATE_CODES or code in (errors.BASELINE_CHANGED, errors.CONTENT_CHANGED):
        return "policy_or_precondition"
    if code in (errors.WRITE_INCOMPLETE, errors.EXECUTION_INCOMPLETE, errors.RELEASE_UNVERIFIED):
        return "outcome_unknown"
    if code == errors.OBJECT_NOT_FOUND:
        return "not_found"
    if code == errors.SERVICE_NOT_ACTIVE:
        return "capability_unavailable"
    if code in (errors.NETWORK_ERROR, errors.SERVER_ERROR, errors.CSRF_EXPIRED):
        return "transport"
    if code == errors.PARSE_FAILED:
        return "invalid_evidence"
    return "operation"
