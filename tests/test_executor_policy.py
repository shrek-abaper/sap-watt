"""Target identity, strict profile selection and connection scope contracts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from test_sap_adt_cli_config import load_cli_module


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.cli, self.config = load_cli_module()
        self.policy = sys.modules["sap_adt.policy"]
        self.client = sys.modules["sap_adt.adt.client"]
        self.cfg = self.config.SapConfig("https://example.invalid", "USER", "secret", "100",
                                         profile_name="dev")

    def test_target_binds_origin_client_environment_not_alias_or_password(self):
        first = self.policy.target(self.cfg)["fingerprint"]
        self.cfg.profile_name, self.cfg.password = "alias", "other"
        self.cfg.url = "https://example.invalid:443"
        self.assertEqual(first, self.policy.target(self.cfg)["fingerprint"])
        self.cfg.client = "200"
        self.assertNotEqual(first, self.policy.target(self.cfg)["fingerprint"])

    def test_target_mismatch_refuses_before_handler(self):
        with patch.object(self.cli, "load_config", return_value=self.cfg), \
                patch.object(self.cli.handlers, "get_class") as handler:
            result = CliRunner().invoke(self.cli.cli, [
                "--expect-client", "200", "get-class", "ZCL_TEST"])
        self.assertEqual(result.exit_code, 3, result.output)
        self.assertEqual(json.loads(result.output)["error"]["category"], "policy_or_precondition")
        handler.assert_not_called()

    def test_nested_target_guard_is_enforced(self):
        with patch.object(self.cli, "load_config", return_value=self.cfg), \
                patch.object(self.cli.handlers, "diff_transport") as handler:
            result = CliRunner().invoke(self.cli.cli, [
                "--expect-environment", "prd", "transport", "diff", "DEVK900001"])
        self.assertEqual(result.exit_code, 3, result.output)
        handler.assert_not_called()

    def test_strict_profile_does_not_consult_environment_connection(self):
        raw = {"profiles": {"qas": {"url": "https://qas.invalid", "username": "U", "client": "200"}}}
        with patch.object(self.config, "_read_raw", return_value=raw), \
                patch.object(self.config, "_stored_password", return_value="secret"), \
                patch.object(self.config, "load_env_connection", side_effect=AssertionError):
            cfg = self.config.load_profile_connection("qas")
        self.assertEqual(cfg.client, "200")
        self.assertFalse(cfg.from_environment)

    def test_connection_scope_restores_all_state_on_failure(self):
        previous = self.config.SapConfig("https://old.invalid", "OLD", "old", "200")
        session = object()
        self.client.set_config(previous)
        self.client._session, self.client._csrf_token = session, "old-token"
        self.client._session_cookies = {"old": "cookie"}
        with self.assertRaises(RuntimeError):
            with self.client.connection_scope(self.cfg):
                self.assertIsNone(self.client._session)
                self.assertIsNone(self.client._csrf_token)
                self.assertIs(self.client.active_config(), self.cfg)
                raise RuntimeError("interrupted")
        self.assertIs(self.client.active_config(), previous)
        self.assertIs(self.client._session, session)
        self.assertEqual(self.client._session_cookies, {"old": "cookie"})

    def test_unit_risk_annotation_does_not_claim_human_approval(self):
        item = self.policy.operation("run-unit-test", {"risk_level": ["critical"]})
        self.assertTrue(item["approval_required"])
        self.assertEqual(item["risk_level"], "high")
        self.assertEqual(item["approval_identity"], "not_attested_by_cli")

    def test_target_carries_object_policy_without_changing_fingerprint(self):
        before = self.policy.target(self.cfg)["fingerprint"]
        self.cfg.allowed_packages = ["Z*", "$TMP"]
        self.cfg.allowed_namespaces = ["ZCL_"]
        target = self.policy.target(self.cfg)
        rules = {"allowed_packages": ["Z*", "$TMP"],
                 "allowed_namespaces": ["ZCL_"]}
        self.assertEqual(target.get("object_policy"), rules)
        self.assertEqual(target.get("allowed_packages"), ["Z*", "$TMP"])
        self.assertEqual(target.get("allowed_namespaces"), ["ZCL_"])
        self.assertEqual(self.policy.object_rules(target), rules)
        self.assertEqual(target["fingerprint"], before)

    def test_absent_policy_is_unrestricted_but_explicit_empty_list_denies(self):
        self.policy.authorize_object({}, "ZCL_ANY", package="ZDEV")
        with self.assertRaises(self.policy.PolicyDenied):
            self.policy.authorize_object(
                {"object_policy": {"allowed_packages": [],
                                   "allowed_namespaces": None}},
                "ZCL_ANY", package="ZDEV")
        with self.assertRaises(self.policy.PolicyDenied):
            self.policy.authorize_object(
                {"object_policy": {"allowed_packages": None,
                                   "allowed_namespaces": []}},
                "ZCL_ANY", package="ZDEV")

    def test_package_globs_and_namespace_prefixes_are_case_insensitive_and_intersect(self):
        target = {"object_policy": {
            "allowed_packages": ["zdev*", "$tmp"],
            "allowed_namespaces": ["zcl_", "zif_"],
        }}
        self.policy.authorize_object(target, "zcl_test", package="ZDEV_PACKAGE")
        self.policy.authorize_object(target, "ZIF_TEST", package="$TMP")
        with self.assertRaises(self.policy.PolicyDenied):
            self.policy.authorize_object(target, "ZCL_TEST", package="YDEV")
        with self.assertRaises(self.policy.PolicyDenied):
            self.policy.authorize_object(target, "YCL_TEST", package="ZDEV")

    def test_missing_required_package_is_resolved_and_confirmed(self):
        development = sys.modules["sap_adt.adt.development"]
        target = {"object_policy": {"allowed_packages": ["Z*"],
                                    "allowed_namespaces": None}}
        with patch.object(development, "metadata", return_value={"package": "ZDEV"}) as metadata:
            self.policy.authorize_object(
                target, "ZCL_TEST", uri="/sap/bc/adt/oo/classes/zcl_test")
        metadata.assert_called_once_with("/sap/bc/adt/oo/classes/zcl_test")

        for metadata_result in ({"package": None}, {}, RuntimeError("read failed")):
            with self.subTest(metadata_result=metadata_result), \
                    patch.object(development, "metadata",
                                 side_effect=metadata_result if isinstance(metadata_result, Exception)
                                 else None,
                                 return_value=metadata_result if not isinstance(metadata_result, Exception)
                                 else None):
                with self.assertRaises(self.policy.PolicyDenied):
                    self.policy.authorize_object(
                        target, "ZCL_TEST", uri="/sap/bc/adt/oo/classes/zcl_test")

        with patch.object(development, "metadata") as metadata:
            with self.assertRaises(self.policy.PolicyDenied):
                self.policy.authorize_object(target, "ZCL_TEST")
            metadata.assert_not_called()

    def test_no_package_lookup_when_package_dimension_is_unrestricted(self):
        development = sys.modules["sap_adt.adt.development"]
        target = {"object_policy": {"allowed_packages": None,
                                    "allowed_namespaces": ["Z"]}}
        with patch.object(development, "metadata", side_effect=AssertionError("package read")) as metadata:
            self.policy.authorize_object(
                target, "ZCL_TEST", uri="/sap/bc/adt/oo/classes/zcl_test")
        metadata.assert_not_called()

    def test_policy_denied_maps_to_existing_write_disabled_code(self):
        errors = sys.modules["sap_adt.errors"]
        decision = errors.classify(self.policy.PolicyDenied("package denied"))
        self.assertEqual(decision.code, errors.WRITE_DISABLED)
        self.assertEqual(decision.exit_code, 3)

    def test_create_and_activate_enforce_policy_before_mutation(self):
        self.cfg.allow_write = True
        self.cfg.allowed_namespaces = ["ZCL_ALLOWED"]
        with patch.object(self.cli, "load_config", return_value=self.cfg), \
                patch.object(self.cli.development, "creation_plan") as create_plan, \
                patch.object(self.cli.handlers, "activate_object") as activate:
            created = CliRunner().invoke(self.cli.cli, [
                "--format", "json", "create-object", "class", "ZCL_TEST",
                "--package", "ZDEV", "--description", "policy probe", "--dry-run"])
            activated = CliRunner().invoke(self.cli.cli, [
                "--format", "json", "activate", "class", "ZCL_TEST", "--yes"])
        for result in (created, activated):
            self.assertEqual(result.exit_code, 3, result.output)
            self.assertEqual(json.loads(result.output)["error"]["code"], "WRITE_DISABLED")
        create_plan.assert_not_called()
        activate.assert_not_called()

    def test_write_source_enforces_policy_before_lock_or_put(self):
        self.cfg.allow_write = True
        self.cfg.allowed_namespaces = ["ZCL_ALLOWED"]
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "zcl_test.abap"
            source.write_text("new source\n", encoding="utf-8")
            with patch.object(self.cli, "load_config", return_value=self.cfg), \
                    patch.object(self.cli.handlers, "read_source_main",
                                 return_value=self.cli.handlers.AdtResult(text="old")), \
                    patch.object(self.cli.handlers, "lock_object") as lock, \
                    patch.object(self.cli.handlers, "put_source") as put:
                result = CliRunner().invoke(self.cli.cli, [
                    "--format", "json", "write-source", "class", "ZCL_TEST",
                    "--file", str(source), "--dry-run"])
        self.assertEqual(result.exit_code, 3, result.output)
        self.assertEqual(json.loads(result.output)["error"]["code"], "WRITE_DISABLED")
        lock.assert_not_called()
        put.assert_not_called()
