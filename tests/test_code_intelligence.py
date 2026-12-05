"""Bounded source search, batch reads and position-level navigation."""
import types
import unittest
from unittest.mock import patch

from test_sap_adt_cli_config import load_cli_module


class CodeIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.cli, _ = load_cli_module()
        from sap_adt.adt import code_intelligence
        self.ci = code_intelligence
        self.h = self.cli.handlers

    def test_literal_search_returns_line_context_and_object_identity(self):
        sources = {
            "/sap/bc/adt/oo/classes/zcl_a": "CLASS zcl_a DEFINITION.\nMETHOD run.\n  DATA(value) = 'Needle'.\nENDMETHOD.\n",
            "/sap/bc/adt/oo/classes/zcl_b": "CLASS zcl_b DEFINITION.\nMETHOD other.\n  WRITE 'none'.\nENDMETHOD.\n",
        }
        def read(uri, **_kwargs):
            return self.h.AdtResult(text=sources[uri])
        with patch.object(self.h, "read_source_main", side_effect=read):
            result = self.ci.search_source(
                "NEEDLE", object_names=["ZCL_A", "ZCL_B"], context_lines=1)
        self.assertFalse(result.is_error, result.text)
        data = result.data
        self.assertEqual(len(data["matches"]), 1)
        match = data["matches"][0]
        self.assertEqual(match["object"]["name"], "ZCL_A")
        self.assertEqual(match["line"], 3)
        self.assertGreaterEqual(match["column"], 0)
        self.assertEqual(len(match["context"]), 3)
        self.assertFalse(data["truncated"])

    def test_wildcards_and_oversized_selection_are_refused(self):
        with self.assertRaises(ValueError):
            self.ci.search_source("NEEDLE", object_names=["ZCL_*"])
        with self.assertRaises(ValueError):
            self.ci.search_source("NEEDLE", object_names=[f"ZCL_{i}" for i in range(21)])
        with self.assertRaises(ValueError):
            self.ci.search_source("", object_names=["ZCL_A"])

    def test_search_continues_after_read_failure_but_marks_partial(self):
        with patch.object(self.h, "read_source_main", side_effect=[
                self.h.AdtResult(is_error=True, error_code="OBJECT_NOT_FOUND", text="missing"),
                self.h.AdtResult(text="needle here")]):
            result = self.ci.search_source("needle", object_names=["ZCL_MISSING", "ZCL_OK"])
        self.assertFalse(result.is_error)
        self.assertTrue(result.meta["partial"])
        self.assertEqual(result.data["matches"][0]["object"]["name"], "ZCL_OK")
        self.assertEqual(result.data["evidence_gaps"][0]["code"], "OBJECT_READ_FAILED")

    def test_match_cap_marks_truncated_instead_of_returning_unbounded_rows(self):
        source = "\n".join(f"line {i} needle" for i in range(20))
        with patch.object(self.h, "read_source_main", return_value=self.h.AdtResult(text=source)):
            result = self.ci.search_source(
                "needle", object_names=["ZCL_A"], max_matches=3, context_lines=0)
        self.assertEqual(len(result.data["matches"]), 3)
        self.assertTrue(result.data["truncated"])

    def test_batch_reads_mix_objects_and_uris_with_per_item_errors(self):
        with patch.object(self.h, "read_source_main", return_value=self.h.AdtResult(text="object source")), \
                patch.object(self.h, "get_source", return_value=self.h.AdtResult(
                    kind="source", data={"source": "uri source", "uri": "/source/main",
                                         "line_count": 1, "total_lines": 1})):
            result = self.ci.source_batch(
                objects=["class:ZCL_A"], uris=["/sap/bc/adt/programs/programs/zp/source/main"])
        self.assertFalse(result.is_error)
        self.assertEqual(len(result.data["sources"]), 2)
        by_target = {source["target"]: source["source"] for source in result.data["sources"]}
        self.assertEqual(by_target["ZCL_A"], "object source")
        self.assertIn("uri source", by_target["/sap/bc/adt/programs/programs/zp/source/main"])
        self.assertFalse(result.meta["partial"])

    def test_batch_limit_and_empty_selection_are_rejected(self):
        with self.assertRaises(ValueError):
            self.ci.source_batch()
        with self.assertRaises(ValueError):
            self.ci.source_batch(uris=[f"/sap/bc/adt/oo/classes/zcl_{i}/source/main" for i in range(51)])

    def test_goto_definition_posts_candidate_and_parses_source_fragment(self):
        source = "CLASS zcl_a DEFINITION.\n  METHOD run.\n  ENDMETHOD.\nENDCLASS.\n"
        response = types.SimpleNamespace(
            content=(b'<?xml version="1.0"?><adtcore:objectReference '
                     b'xmlns:adtcore="http://www.sap.com/adt/core" '
                     b'adtcore:uri="/sap/bc/adt/oo/classes/zcl_target/source/main#start=12,4"/>'),
            text="")
        with patch.object(self.h, "read_source_main", return_value=self.h.AdtResult(text=source)), \
                patch.object(self.h, "_base", return_value="https://sap.example.invalid"), \
                patch.object(self.h, "make_adt_request", return_value=response) as request:
            result = self.ci.goto_definition("class", "ZCL_A", line=1, column=7)
        self.assertFalse(result.is_error, result.text)
        self.assertTrue(result.data["found"])
        self.assertEqual(result.data["object_uri"], "/sap/bc/adt/oo/classes/zcl_target/source/main")
        self.assertEqual(result.data["line"], 12)
        self.assertEqual(result.data["column"], 4)
        kwargs = request.call_args.kwargs
        self.assertEqual(kwargs["method"], "POST")
        self.assertEqual(kwargs["data"], source.encode("utf-8"))
        self.assertIn("#start=1,6;end=1,11", kwargs["params"]["uri"])
        self.assertEqual(kwargs["params"]["filter"], "definition")

    def test_goto_definition_empty_reference_is_not_a_fabricated_target(self):
        source = "CLASS zcl_a DEFINITION.\n"
        response = types.SimpleNamespace(content=b"<root/>", text="<root/>")
        with patch.object(self.h, "read_source_main", return_value=self.h.AdtResult(text=source)), \
                patch.object(self.h, "_base", return_value="https://sap.example.invalid"), \
                patch.object(self.h, "make_adt_request", return_value=response):
            result = self.ci.goto_definition("class", "ZCL_A", line=1, column=7)
        self.assertFalse(result.is_error)
        self.assertFalse(result.data["found"])
        self.assertIsNone(result.data["object_uri"])


if __name__ == "__main__":
    unittest.main()
