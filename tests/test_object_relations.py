"""Contract tests for read-only Relation Explorer network/components."""
import unittest
from unittest.mock import patch

try:
    from sap_adt.adt import handlers, object_relations
except ImportError:
    object_relations = None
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


class ObjectRelationTests(unittest.TestCase):
    def test_network_builds_reference_and_parses_relations(self):
        self.assertIsNotNone(object_relations, "object_relations module is missing")
        xml = """<oro:networkResponse xmlns:oro="http://www.sap.com/adt/objectrelations"
 xmlns:adtcore="http://www.sap.com/adt/core">
 <oro:activeContext>ENV</oro:activeContext>
 <oro:context oro:id="ENV" oro:displayName="Used Objects" oro:isDefault="true"/>
 <oro:relation oro:relationType="parentChild" oro:state="A">
  <oro:object1>/sap/bc/adt/oo/classes/zcl_example</oro:object1>
  <oro:object2>/sap/bc/adt/ddic/tables/ztable</oro:object2>
 </oro:relation>
 <oro:objectReference adtcore:name="ZTABLE" adtcore:type="TABL/DT"
  adtcore:uri="/sap/bc/adt/ddic/tables/ztable" adtcore:description="Table"/>
</oro:networkResponse>"""
        uri = "/sap/bc/adt/oo/classes/zcl_example"
        with patch.object(object_relations.client, "make_adt_request", return_value=Response(xml)) as request:
            result = object_relations.read("network", uri, "CLAS/OC", "ZCL_EXAMPLE")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["active_context"], "ENV")
        self.assertEqual(result.data["objects"][0]["name"], "ZTABLE")
        self.assertEqual(result.data["relations"][0]["to"],
                         "/sap/bc/adt/ddic/tables/ztable")
        kwargs = request.call_args.kwargs
        self.assertEqual(kwargs["method"], "POST")
        self.assertIn(uri, kwargs["data"].decode("utf-8"))
        self.assertEqual(kwargs["extra_headers"]["Content-Type"],
                         "application/vnd.sap.adt.objectrelations.request.v1+xml")

    def test_network_parses_plural_wrappers(self):
        self.assertIsNotNone(object_relations)
        xml = """<oro:networkResponse xmlns:oro="http://www.sap.com/adt/objectrelations"
 xmlns:adtcore="http://www.sap.com/adt/core">
 <oro:objects><oro:objectReference adtcore:name="ZTABLE"
  adtcore:type="TABL/DT" adtcore:uri="/sap/bc/adt/ddic/tables/ztable"/>
 </oro:objects>
 <oro:relations><oro:relation oro:relationType="parentChild">
  <oro:object1>/sap/bc/adt/oo/classes/zexample</oro:object1>
  <oro:object2>/sap/bc/adt/ddic/tables/ztable</oro:object2>
 </oro:relation></oro:relations>
</oro:networkResponse>"""
        with patch.object(object_relations.client, "make_adt_request", return_value=Response(xml)):
            result = object_relations.read(
                "network", "/sap/bc/adt/oo/classes/zexample", "CLAS/OC", "ZEXAMPLE")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(len(result.data["objects"]), 1)
        self.assertEqual(result.data["relations"][0]["to"],
                         "/sap/bc/adt/ddic/tables/ztable")

    def test_xml_escaping_prevents_request_injection(self):
        self.assertIsNotNone(object_relations, "object_relations module is missing")
        body = object_relations.request_body('/x" onload="bad', "T", "N", "ENV").decode("utf-8")
        self.assertNotIn('onload="bad"', body)
        self.assertIn("&quot;", body)


if __name__ == "__main__":
    unittest.main()
