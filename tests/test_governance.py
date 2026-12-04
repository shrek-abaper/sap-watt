"""Contract tests for API release state and ATC catalog/result reads."""
import unittest
from unittest.mock import patch

try:
    from sap_adt.adt import governance
except ImportError:
    governance = None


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


if __name__ == "__main__":
    unittest.main()
