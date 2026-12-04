"""Contract tests for read-only SQLM, ST05, Cross Trace and ABAP trace feeds."""
import unittest
from unittest.mock import patch

from sap_adt.adt import handlers

try:
    from sap_adt.adt import runtime_evidence
except ImportError:
    runtime_evidence = None


class Response:
    status_code = 200

    def __init__(self, text):
        self.text = text
        self.content = text.encode("utf-8")


class RuntimeEvidenceTests(unittest.TestCase):
    def test_sqlm_returns_marker_attributes_and_limit(self):
        self.assertIsNotNone(runtime_evidence, "runtime_evidence module is missing")
        xml = """<?xml version="1.0" encoding="utf-8"?>
<sqlmAdtData xmlns="http://www.sap.com/sqlm/marker">
 <aggregatedData><sqlmAggregateMarkers abapProgramName="ZREPORT" sourceLine="42"
  totalExecution="10" totalDbExecutionTime="5.5" tableNames="ZTABLE"
  sourceCodeFragement="SELECT * FROM ZTABLE"/></aggregatedData>
 <nonAggregatedData/>
</sqlmAdtData>"""
        with patch.object(runtime_evidence.client, "make_adt_request", return_value=Response(xml)) as request:
            result = runtime_evidence.sqlm("ZREPORT", "PROG")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["markers"][0]["sourceLine"], "42")
        self.assertEqual(result.data["markers"][0]["tableNames"], "ZTABLE")
        self.assertEqual(result.data["returned"], 1)
        self.assertIn("/sqlm/data", request.call_args.args[0])

    def test_st05_state_flattens_instance_and_trace_flags(self):
        self.assertIsNotNone(runtime_evidence, "runtime_evidence module is missing")
        xml = """<ts:traceStateInstanceTable xmlns:ts="http://www.sap.com/adt/tools/performance/tracestate">
 <ts:traceStateInstance><ts:instance>HOST_01</ts:instance><ts:host>HOST</ts:host>
  <ts:traceTypes><ts:sqlOn>true</ts:sqlOn><ts:rfcOn>false</ts:rfcOn></ts:traceTypes>
 </ts:traceStateInstance>
</ts:traceStateInstanceTable>"""
        with patch.object(runtime_evidence.client, "make_adt_request", return_value=Response(xml)):
            result = runtime_evidence.st05("state")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["instances"][0]["instance"], "HOST_01")
        self.assertEqual(result.data["instances"][0]["traceTypes"]["sqlOn"], "true")

    def test_cross_trace_named_items_are_returned(self):
        self.assertIsNotNone(runtime_evidence, "runtime_evidence module is missing")
        xml = """<nameditem:namedItemList xmlns:nameditem="http://www.sap.com/adt/nameditem">
 <nameditem:totalItemCount>1</nameditem:totalItemCount>
 <nameditem:namedItem><nameditem:name>RFC</nameditem:name>
 <nameditem:description>RFC Request</nameditem:description></nameditem:namedItem>
</nameditem:namedItemList>"""
        with patch.object(runtime_evidence.client, "make_adt_request", return_value=Response(xml)):
            result = runtime_evidence.cross_trace("request-types")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["items"][0]["name"], "RFC")
        self.assertEqual(result.data["items"][0]["description"], "RFC Request")


if __name__ == "__main__":
    unittest.main()
