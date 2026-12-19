"""Contract tests for API release state and ATC catalog/result reads."""
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from sap_adt.adt import governance, handlers
except ImportError:
    governance = None
    handlers = None


class _FakeConfig:
    def base_url(self):
        return "https://sap.example.invalid"


_config_patch = None


def setUpModule():
    global _config_patch
    if handlers is not None:
        _config_patch = patch.object(handlers, "get_config", return_value=_FakeConfig())
        _config_patch.start()


def tearDownModule():
    if _config_patch is not None:
        _config_patch.stop()


class Response:
    status_code = 200

    def __init__(self, text):
        self.text = text
        self.content = text.encode("utf-8")


class GovernanceTests(unittest.TestCase):
    def test_atc_variants_parse_named_items_and_query(self):
        self.assertIsNotNone(governance, "governance module is missing")
        xml = """<nameditem:namedItemList xmlns:nameditem="http://www.sap.com/adt/nameditem">
 <nameditem:totalItemCount>1</nameditem:totalItemCount>
 <nameditem:namedItem><nameditem:name>ABAP_CLOUD_DEVELOPMENT_DEFAULT</nameditem:name>
 <nameditem:description>Cloud checks</nameditem:description></nameditem:namedItem>
</nameditem:namedItemList>"""
        with patch.object(governance.client, "make_adt_request", return_value=Response(xml)) as request:
            result = governance.atc_variants("*", 1000)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["variants"][0]["name"], "ABAP_CLOUD_DEVELOPMENT_DEFAULT")
        self.assertEqual(request.call_args.kwargs["params"],
                         {"name": "*", "maxItemCount": 1000})

    def test_atc_variants_mark_total_count_truncation(self):
        self.assertIsNotNone(governance)
        xml = """<nameditem:namedItemList xmlns:nameditem="http://www.sap.com/adt/nameditem">
 <nameditem:totalItemCount>3</nameditem:totalItemCount>
 <nameditem:namedItem><nameditem:name>V1</nameditem:name></nameditem:namedItem>
</nameditem:namedItemList>"""
        with patch.object(governance.client, "make_adt_request", return_value=Response(xml)):
            result = governance.atc_variants("*", 1)
        self.assertFalse(result.is_error, result.text)
        self.assertTrue(result.data["truncated"])
        self.assertTrue(result.meta["partial"])
        self.assertTrue(result.data["evidence_gaps"])

    def test_namespaced_variant_404_distinguishes_catalog_match_from_absence(self):
        name = "/DEMO/VARIANT"
        missing_detail = governance.client.AdtHttpError("ExceptionResourceNotFound", status=404)
        for catalog_name in (name, "/DEMO/VARIANT_OTHER", None):
            with self.subTest(catalog_name=catalog_name):
                reply = (Response(f"<namedItemList><namedItem><name>{catalog_name}</name>"
                                  "</namedItem></namedItemList>") if catalog_name else
                         governance.client.AdtHttpError("catalog unavailable", status=503))
                with patch.object(governance.client, "make_adt_request",
                                  side_effect=[missing_detail, reply]) as request:
                    result = governance.atc_object("variant", name.lower())
                self.assertEqual(result.error_code, "OBJECT_NOT_FOUND")
                self.assertEqual(result.http_status, 404)
                self.assertEqual(request.call_args.kwargs["params"]["name"], name)
                self.assertEqual("listed in the catalog" in result.hint, catalog_name == name)

    def test_unrelated_variant_errors_do_not_query_catalog(self):
        for name, status, code in (("STANDARD", 404, "OBJECT_NOT_FOUND"),
                                   ("/DEMO/VARIANT", 403, "AUTH_FAILED")):
            with self.subTest(name=name, status=status):
                error = governance.client.AdtHttpError("ExceptionResourceNotFound", status=status)
                with patch.object(governance.client, "make_adt_request",
                                  side_effect=error) as request:
                    result = governance.atc_object("variant", name)
                self.assertEqual(result.error_code, code)
                request.assert_called_once()

    def test_api_release_encodes_full_object_uri_and_extracts_state(self):
        self.assertIsNotNone(governance, "governance module is missing")
        xml = """<ars:apiRelease xmlns:ars="http://www.sap.com/adt/ars">
 <ars:status ars:state="C2" ars:stateDescription="Released for Cloud Development"/>
</ars:apiRelease>"""
        uri = "/sap/bc/adt/oo/classes/zcl_abap_tool"
        with patch.object(governance.client, "make_adt_request", return_value=Response(xml)) as request:
            result = governance.api_release(uri)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["release_state"], "C2")
        self.assertIn("%2Fsap%2Fbc%2Fadt%2Foo%2Fclasses%2Fzcl_abap_tool",
                      request.call_args.args[0])

    def test_atc_results_parse_display_ids_and_counts(self):
        self.assertIsNotNone(governance, "governance module is missing")
        xml = """<atcresult:resultList xmlns:atcresult="http://www.sap.com/adt/atc/result">
 <atcresult:result><atcresult:displayId>DISPLAY_1</atcresult:displayId>
 <atcresult:title>Check ZCLASS</atcresult:title>
 <atcresult:checkVariant>STANDARD</atcresult:checkVariant></atcresult:result>
</atcresult:resultList>"""
        with patch.object(governance.client, "make_adt_request", return_value=Response(xml)):
            result = governance.atc_results(created_by="*", age_max=3650)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["results"][0]["displayId"], "DISPLAY_1")
        self.assertEqual(result.data["results"][0]["checkVariant"], "STANDARD")


    def test_atc_worklist_reuses_findings_parser_and_binds_id(self):
        self.assertIsNotNone(governance, "governance module is missing")
        read_worklist = getattr(governance, "atc_worklist", None)
        self.assertTrue(callable(read_worklist), "governance.atc_worklist is not implemented")
        fixture = (Path(__file__).resolve().parent /
                   "fixtures/sap_adt_cli/atc.findings.xml").read_text(encoding="utf-8")
        with patch.object(governance.client, "make_adt_request", return_value=Response(fixture)) as request:
            result = read_worklist("WORKLIST_1")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.kind, "findings")
        self.assertEqual(result.meta["worklist_id"], "WORKLIST_1")
        self.assertIn("/atc/worklists/WORKLIST_1", request.call_args.args[0])
        self.assertEqual(request.call_args.kwargs["extra_headers"]["Accept"],
                         "application/atc.worklist.v1+xml")


    def test_atc_failure_log_uses_required_relation_and_display_id(self):
        self.assertIsNotNone(governance, "governance module is missing")
        read_log = getattr(governance, "atc_failure_log", None)
        self.assertTrue(callable(read_log), "governance.atc_failure_log is not implemented")
        xml = """<log:log xmlns:log="http://www.sap.com/adt/logs/">
 <log:type>ATC</log:type><log:name>failure</log:name></log:log>"""
        with patch.object(governance.client, "make_adt_request", return_value=Response(xml)) as request:
            result = read_log("WORK_1", "DISPLAY_1")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["log_type"], "ATC")
        self.assertIn("/atc/checkfailures/WORK_1", request.call_args.args[0])
        self.assertEqual(request.call_args.kwargs["params"], {"displayId": "DISPLAY_1"})
        self.assertEqual(request.call_args.kwargs["extra_headers"]["X-sap-adt-relation"],
                         "http://www.sap.com/adt/atc/relations/checkfailures")


    def test_atc_empty_failure_log_shell_is_partial_evidence(self):
        self.assertIsNotNone(governance)
        xml = """<log:log xmlns:log="http://www.sap.com/adt/logs/">
 <log:type/><log:name/></log:log>"""
        with patch.object(governance.client, "make_adt_request", return_value=Response(xml)):
            result = governance.atc_failure_log("WORK_1", "DISPLAY_1")
        self.assertFalse(result.is_error, result.text)
        self.assertFalse(result.data["available"])
        self.assertTrue(result.meta["partial"])
        self.assertTrue(result.data["evidence_gaps"])

    def test_atc_exemption_view_passes_filters_and_relation(self):
        self.assertIsNotNone(governance, "governance module is missing")
        list_exemptions = getattr(governance, "atc_exemptions", None)
        self.assertTrue(callable(list_exemptions), "governance.atc_exemptions is not implemented")
        with patch.object(governance.client, "make_adt_request", return_value=Response("<exemptions/>")) as request:
            result = list_exemptions(requested_by="*", aggregates_only=True)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["xml"], "<exemptions/>")
        self.assertEqual(request.call_args.kwargs["params"],
                         {"aggregatesOnly": "true", "requestedBy": "*"})
        self.assertIn("checkexemptionsview", request.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
