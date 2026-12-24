"""Offline OP Fiori contract and connection-boundary checks."""
import json
import os
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

from click.testing import CliRunner

from test_sap_adt_development import Base, Response


V4 = """<Edmx xmlns="http://docs.oasis-open.org/odata/ns/edmx" Version="4.0">
<Reference Uri="https://outside.invalid/vocabulary"/>
<DataServices><Schema xmlns="http://docs.oasis-open.org/odata/ns/edm" Namespace="Sales" Alias="S">
<EntityType Name="Order"><Key><PropertyRef Name="ID"/></Key>
<Property Name="ID" Type="Edm.String"/><NavigationProperty Name="Items" Type="Collection(S.Item)"/>
</EntityType><EntityContainer Name="Service"><EntitySet Name="Orders" EntityType="S.Order"/>
</EntityContainer><Annotations Target="S.Order"><Annotation Term="UI.LineItem"/></Annotations>
</Schema></DataServices></Edmx>"""
V2 = """<Edmx xmlns="http://schemas.microsoft.com/ado/2007/06/edmx" Version="1.0">
<DataServices><Schema xmlns="http://schemas.microsoft.com/ado/2008/09/edm" Namespace="A">
<EntityType Name="Item"><Property Name="ID" Type="Edm.Int32"/></EntityType>
<EntityContainer Name="Service"><EntitySet Name="Items" EntityType="A.Item"/>
<FunctionImport Name="Approve"/></EntityContainer></Schema></DataServices></Edmx>"""


class FioriTests(Base):
    def invoke(self, *args):
        return CliRunner().invoke(self.cli.cli, ["--format", "json", "fiori", *args])

    def test_setup_check_and_noninteractive_create_never_install(self):
        from sap_adt.fiori import setup
        with TemporaryDirectory() as tmp, patch.dict(os.environ, WATT_FIORI_ENGINE=""), \
                patch.object(setup.config, "CONFIG_DIR", Path(tmp) / "user"), \
                patch.object(setup, "_node_version", return_value="v22.23.4"), \
                patch.object(setup.shutil, "which", return_value="npm"), \
                patch.object(setup, "_install") as install, patch.object(self.cli, "load_config") as config:
            check = self.invoke("setup", "--check")
            self.assertEqual(check.exit_code, 1, check.output)
            self.assertEqual(json.loads(check.output)["data"]["status"], "failed")
            self.assertFalse(setup.config.CONFIG_DIR.exists())
            self.assertNotEqual(self.invoke("setup", "--check", "--upgrade").exit_code, 0)
            xml = Path(tmp) / "data.xml"
            xml.write_text(V2)
            args = ["create", "--metadata", str(xml), "--app-id", "demo.test",
                    "--ui5-version", "1.96.1", "--output", str(Path(tmp) / "app"), "--entity", "Items"]
            for name in ("sap-adt", "sap-watt"):
                result = CliRunner().invoke(self.cli.cli, ["fiori", *args], prog_name=name)
                self.assertNotEqual(result.exit_code, 0)
                self.assertIn(f"{name} fiori setup", result.output)
            install.assert_not_called()
            config.assert_not_called()

    def test_lazy_install_decline_accept_reuse_and_failed_upgrade(self):
        from sap_adt.fiori import setup

        def run(args, **kwargs):
            if args[0] == "npm":
                self.assertIn("--ignore-scripts", args)
                self.assertNotIn("SAP_PASSWORD", kwargs["env"])
                stage = kwargs["cwd"]
                for name, version in setup._manifest()["dependencies"].items():
                    package = stage / "node_modules" / name / "package.json"
                    package.parent.mkdir(parents=True)
                    package.write_text(json.dumps({"version": version}))
            return Mock(returncode=0, stdout="[]")

        with TemporaryDirectory() as tmp, patch.dict(os.environ, WATT_FIORI_ENGINE="", SAP_PASSWORD="test"), \
                patch.object(setup.config, "CONFIG_DIR", Path(tmp) / "user"), \
                patch.object(setup, "_node_version", return_value="v24.22.1"), \
                patch.object(setup.shutil, "which", side_effect=lambda name: name), \
                patch.object(self.cli, "_stdin_is_tty", return_value=True), \
                patch.object(self.cli.click, "confirm", side_effect=[False, True]) as confirm, \
                patch.object(subprocess, "run", side_effect=run) as process:
            webapp = Path(tmp) / "webapp"
            webapp.mkdir()
            (webapp / "manifest.json").write_text('{"sap.app":{"id":"demo.app"},"sap.ui5":{}}')
            args = ["lint", "--project", tmp]
            self.assertNotEqual(self.invoke(*args).exit_code, 0)
            process.assert_not_called()
            for command in (args, args, ["setup"], ["setup", "--check"]):
                result = self.invoke(*command)
                self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(confirm.call_count, 2)
            if os.name != "nt":
                self.assertEqual(setup.config.CONFIG_DIR.stat().st_mode & 0o077, 0)
            self.assertEqual([call.args[0][0] for call in process.call_args_list], ["npm", "node", "node"])
            root = setup.engine_path()
            base = Path("\\\\?\\" + str(root)) if os.name == "nt" else root
            deep = base / "node_modules" / ("a" * 120) / ("b" * 120)
            deep.mkdir(parents=True)
            (deep / "old.js").touch()
            refreshed = self.invoke("setup", "--upgrade")
            self.assertEqual(refreshed.exit_code, 0, refreshed.output)
            self.assertEqual(list(root.parent.iterdir()), [root])
            process.side_effect = subprocess.CalledProcessError(1, ["npm"])
            self.assertNotEqual(self.invoke("setup", "--upgrade").exit_code, 0)
            self.assertEqual(self.invoke("setup", "--check").exit_code, 0)

    def test_setup_respects_external_path_and_node_requirements(self):
        from sap_adt.fiori import setup
        with TemporaryDirectory() as tmp, patch.dict(os.environ, WATT_FIORI_ENGINE=tmp), \
                patch.object(setup, "_node_version", return_value="v22.23.4") as version, \
                patch.object(setup, "_install") as install:
            result = self.invoke("setup", "--upgrade")
            self.assertIn("WATT_FIORI_ENGINE", result.output)
            os.environ["WATT_FIORI_ENGINE"] = ""
            for unsupported in (None, "v18.20.0", "v22.13.0"):
                version.return_value = unsupported
                check = self.invoke("setup", "--check")
                self.assertEqual(check.exit_code, 1)
                self.assertIn("Node.js", json.loads(check.output)["data"]["hint"])
            install.assert_not_called()

    def test_impact_joins_observed_service_to_binding_and_reports_missing_tr_member(self):
        module = self.cli.fiori_impact_analysis
        root = "/sap/opu/odata4/sap/orders/"
        binding = self.h.AdtResult(data={"status": {"published": "true"}, "services": [
            {"definition": {"name": "ZORDERS"}, "runtime": [{"serviceUrl": root}]}]})
        items = [{"pgmid": "R3TR", "type": typ, "name": name}
                 for typ, name in (("SRVB", "ZORDERS_O4"), ("WAPA", "ZAPP"))]
        with patch.object(module, "inspect", return_value={"service": root}), \
                patch.object(module, "check", return_value={"findings": [], "evidence_gaps": []}), \
                patch.object(self.rap, "get_object", return_value=binding), \
                patch.object(module.analysis, "objects", return_value=(items, [{}], [])):
            result = self.invoke("impact", "--project", ".", "--binding", "ZORDERS_O4",
                                 "--app", "ZAPP", "--transport", "DEVK900001")
            self.assertEqual(result.exit_code, 1)
            data = json.loads(result.output)["data"]
            self.assertEqual(data["transport"]["not_observed"], [["SRVD", "ZORDERS"]])
            self.assertEqual(data["status"], "partial")

    def test_bsp_archive_rejects_traversal_and_diff_accounts_for_deletion(self):
        repo = self.cli.fiori_repository
        raw = BytesIO()
        with ZipFile(raw, "w") as z:
            z.writestr("../x", "not runtime")
        with self.assertRaises(ValueError):
            repo.snapshot(raw.getvalue())
        delta = repo.changes({"a": "1", "b": "1"}, {"b": "2", "c": "3"})
        self.assertEqual(delta, {"added": ["c"], "changed": ["b"], "deleted": ["a"]})

    def test_deploy_rejects_unattended_and_unsafe_target_or_permissions(self):
        repo = self.cli.fiori_repository
        with patch.object(self.client, "make_adt_request") as request:
            result = self.invoke("deploy", "--project", ".", "--app", "ZAPP",
                                 "--package", "ZPKG", "--transport", "DEVK900001")
            self.assertNotEqual(result.exit_code, 0)
            for flag in ({"environment": "prd"}, {"environment": "qas"}, {"from_environment": True},
                         {"allow_fiori_deploy": False}, {"allow_transport": False}):
                cfg = self.cli.SapConfig("https://sap.invalid", "DEV", "", "100", profile_name="dev",
                                         allow_transport=True, allow_fiori_deploy=True)
                for key, value in flag.items():
                    setattr(cfg, key, value)
                with self.client.connection_scope(cfg):
                    self.assertTrue(repo.deploy(".", "ZAPP", "ZPKG", "DEVK900001", True, Mock()).is_error)
            request.assert_not_called()

    def test_bsp_deploy_preview_once_and_unknown_outcome(self):
        repo = self.cli.fiori_repository
        cfg = self.cli.SapConfig("https://sap.invalid", "DEV", "", "100", profile_name="dev",
                                 allow_transport=True, allow_fiori_deploy=True)
        tr = {"transport": {"trkorr": "DEVK900001", "status": "D", "owner": "DEV"}}
        metadata = self.h.AdtResult(data={"entity_sets": ["Repositories"]})
        confirm = Mock()
        with self.client.connection_scope(cfg), patch.object(self.h, "_transport_detail", return_value=(None, tr)), \
                patch.object(self.rap, "read_odata", return_value=metadata), \
                patch.object(repo, "artifact", return_value=(b"zip", {"file": "abc"}, "a.b")), \
                patch.object(repo, "remote", side_effect=self.client.AdtHttpError("absent", status=404)), \
                patch.object(self.client, "prepare_csrf") as csrf, \
                patch.object(self.client, "make_adt_request", side_effect=TimeoutError) as request:
            args = (".", "ZAPP", "ZPKG", "DEVK900001")
            self.assertEqual(repo.deploy(*args, True, confirm)["plan"]["method"], "POST")
            with self.client.connection_scope(self.cli.SapConfig(
                    "https://sap.invalid", "DEV", "", "100", environment="dev", environment_source="explicit",
                    from_environment=True, allow_transport=True, allow_fiori_deploy=True)):
                self.assertEqual(repo.deploy(*args, True, confirm)["plan"]["method"], "POST")
            csrf.assert_not_called()
            confirm.assert_not_called()
            self.assertEqual(repo.deploy(*args, False, confirm).error_code, "WRITE_INCOMPLETE")
            confirm.assert_called_once()
            csrf.assert_called_once_with(fiori_repository=True)
            request.assert_called_once()
            self.assertFalse(request.call_args.kwargs["retry_csrf"])
            self.assertFalse(request.call_args.kwargs["allow_redirects"])

    def test_live_query_restrictions_and_no_next_link(self):
        collect = self.cli.fiori_preview_server.collection
        with patch.object(self.rap, "_read", return_value=b'{"value":[],"@odata.nextLink":"external"}') as read:
            for query in ("$top=101", "$skip=-2", "$select=Hidden", "$top=2&$top=3",
                          "$expand=Items", "sap-client=999", "$filter=a"):
                with self.assertRaises(ValueError):
                    collect("root/", "Orders", query, {"ID"})
            read.assert_not_called()
            self.assertEqual(json.loads(collect("root/", "Orders", "$select=ID", {"ID"})), {"value": []})
            self.assertEqual(read.call_args.kwargs["params"], {"$select": "ID", "$top": "20"})

    def test_local_annotation_field_drift_fails_without_sap(self):
        with TemporaryDirectory() as tmp, patch.object(self.client, "make_adt_request") as http:
            root = Path(tmp) / "webapp"
            root.mkdir()
            sources = {"mainService": {"uri": "/sap/opu/odata/sap/TEST/",
                                       "settings": {"localUri": "data.xml", "annotations": ["local"]}},
                       "local": {"uri": "annotations.xml"}}
            (root / "manifest.json").write_text(json.dumps({
                "sap.app": {"id": "demo.test", "dataSources": sources}, "sap.ui5": {},
                "sap.ui.generic.app": {"pages": {"List": {"entitySet": "Items"}}}}))
            (root / "data.xml").write_text(V2)
            (root / "annotations.xml").write_text(
                '<Annotations Target="A.Item"><Annotation Term="UI.LineItem">'
                '<PropertyValue Path="Removed"/></Annotation></Annotations>')
            result = self.invoke("check", "--project", tmp)
            self.assertEqual(result.exit_code, 1)
            self.assertIn("A.Item/Removed", json.loads(result.output)["data"]["findings"][0])
            http.assert_not_called()

    def test_offline_generation_checks_entity_and_existing_directory_before_engine(self):
        with TemporaryDirectory() as tmp, patch.object(self.client, "make_adt_request") as http, \
                patch.object(self.cli.fiori_project, "engine") as engine:
            xml = Path(tmp) / "data.xml"
            xml.write_text(V4)
            args = ["create", "--metadata", str(xml), "--app-id", "demo.test",
                    "--ui5-version", "1.96.1"]
            for entity, out in (("Missing", "app"), ("Orders", ".")):
                result = self.invoke(*args, "--output", str(Path(tmp) / out), "--entity", entity)
                self.assertNotEqual(result.exit_code, 0)
            engine.assert_not_called()
            http.assert_not_called()

    def test_optional_engine_generates_v2_and_v4_without_login(self):
        project = self.cli.fiori_project
        if not (project.engine_path() / "node_modules").is_dir():
            self.skipTest("Optional Node engine not installed")
        with TemporaryDirectory() as tmp, patch.object(self.client, "make_adt_request") as http:
            for doc, name in ((V2, "Items"), (V4, "Orders")):
                xml = Path(tmp) / "data.xml"
                xml.write_text(doc)
                out = Path(tmp) / name
                result = self.invoke("create", "--metadata", str(xml), "--app-id", "demo.test",
                                     "--ui5-version", "1.96.1", "--output", str(out), "--entity", name)
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertIn(name, project.inspect(out)["entities"])
                self.assertIn('src="/resources/sap-ui-core.js"', (out / "webapp/index.html").read_text())
            http.assert_not_called()

    def test_v4_alias_export_never_follows_reference_or_replaces_archive(self):
        with TemporaryDirectory() as tmp, patch.object(
                self.client, "make_adt_request", return_value=Response(V4)) as request:
            path = Path(tmp) / "a.zip"
            args = ("export", "--service", "/sap/opu/odata4/sap/orders/", "--output-file", str(path))
            result = self.invoke(*args)
            self.assertEqual(result.exit_code, 0, result.output)
            request.assert_called_once()
            self.assertFalse(request.call_args.kwargs["allow_redirects"])
            with ZipFile(path) as archive:
                self.assertEqual(archive.read("metadata.xml"), V4.encode())
                contract = json.loads(archive.read("contract.json"))
                self.assertEqual(contract["entities"][0]["keys"], ["ID"])
                self.assertEqual(contract["annotations"][0]["Term"], "UI.LineItem")
                self.assertEqual(contract["external_references"], 1)
            original = path.read_bytes()
            self.assertNotEqual(self.invoke(*args).exit_code, 0)
            self.assertEqual(path.read_bytes(), original)

    def test_v2_name_and_unresolved_type(self):
        with patch.object(self.client, "make_adt_request", return_value=Response(V2)) as request:
            result = self.invoke("describe", "--service", "ZORDER_SRV")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertTrue(request.call_args.args[0].endswith("/sap/opu/odata/sap/ZORDER_SRV/$metadata"))
            data = json.loads(result.output)["data"]
            self.assertEqual(data["service"]["protocol"], "V2")
            self.assertEqual(data["operations"][0]["Name"], "Approve")
        with TemporaryDirectory() as tmp, patch.object(
                self.client, "make_adt_request", return_value=Response(V2.replace("A.Item", "B.Item"))):
            path = Path(tmp) / "b.zip"
            result = self.invoke("export", "--service", "ZORDER_SRV", "--output-file", str(path))
            self.assertEqual(result.exit_code, 1)
            self.assertTrue(json.loads(result.output)["meta"]["partial"])
            self.assertFalse(path.exists())

    def test_reject_foreign_root_and_unsafe_filter_before_sap(self):
        with patch.object(self.client, "make_adt_request") as request:
            self.assertNotEqual(self.invoke("describe", "--service", "https://outside.invalid/").exit_code, 0)
            self.assertNotEqual(self.invoke("services", "--search", "A' or true").exit_code, 0)
            request.assert_not_called()

    def test_catalog_is_bounded_and_never_follows_foreign_service_or_next_page(self):
        row = {"TechnicalServiceName": "ZORDER", "ServiceUrl": "https://outside.invalid/"}
        raw = json.dumps({"d": {"results": [row, row], "__next": "https://outside.invalid/next"}})
        with patch.object(self.client, "make_adt_request", return_value=Response(raw)) as request:
            result = self.invoke("services", "--search", "order", "--top", "1")
            data = json.loads(result.output)["data"]
            self.assertEqual(len(data["services"]), 1)
            self.assertIsNone(data["services"][0]["path"])
            self.assertTrue(data["truncated"])
            request.assert_called_once()
            self.assertEqual(request.call_args.kwargs["params"]["$top"], 1)

    def test_catalog_denial_does_not_erase_ui5_or_imply_missing_v4(self):
        responses = [Response("<feed xmlns='http://www.w3.org/2005/Atom'/>"), Response(V2),
                     self.client.AdtHttpError("Service group not published", status=403),
                     Response('{"version":"1.96.1"}')]
        with patch.object(self.client, "make_adt_request", side_effect=responses) as request:
            result = self.invoke("capabilities")
            self.assertEqual(result.exit_code, 1, result.output)
            data = json.loads(result.output)["data"]
            self.assertEqual(data["catalogs"]["V4"]["metadata"], "unknown")
            self.assertEqual(data["catalogs"]["V4"]["reason"], "service_group_not_published")
            self.assertEqual(data["catalogs"]["V2"]["metadata"], "readable")
            self.assertEqual(data["ui5_version"], "1.96.1")
            self.assertTrue(all(not call.kwargs["allow_redirects"] for call in request.call_args_list))
