"""Contract tests for ADT capability reads added after the stg discovery audit."""
import unittest
from unittest.mock import patch

from click.testing import CliRunner

from sap_adt import errors, policy
from sap_adt.adt import handlers, lifecycle, rap
from sap_adt.cli import cli


class _FakeConfig:
    def base_url(self):
        return "https://sap.example.invalid"


_config_patch = None


def setUpModule():
    global _config_patch
    _config_patch = patch.object(handlers, "get_config", return_value=_FakeConfig())
    _config_patch.start()


def tearDownModule():
    if _config_patch is not None:
        _config_patch.stop()


class FakeResponse:
    def __init__(self, payload):
        self.content = payload.encode("utf-8") if isinstance(payload, str) else payload
        self.text = self.content.decode("utf-8")


class RepositoryTypeCatalogTests(unittest.TestCase):
    def test_repository_types_parse_and_filter_descriptors(self):
        read_types = getattr(handlers, "repository_types", None)
        self.assertTrue(callable(read_types), "handlers.repository_types is not implemented")
        payload = """<asx:abap xmlns:asx="http://www.sap.com/abapxml" version="1.0">
 <asx:values><DATA>
  <SEU_ADT_OBJECT_TYPE_DESCRIPTOR><OBJECT_TYPE>CLAS/OC</OBJECT_TYPE>
   <OBJECT_TYPE_LABEL>Class</OBJECT_TYPE_LABEL><OBJNAME_MAXLENGTH>30</OBJNAME_MAXLENGTH>
   <URI_TEMPLATE>/sap/bc/adt/oo/classes/{name}</URI_TEMPLATE>
  </SEU_ADT_OBJECT_TYPE_DESCRIPTOR>
  <SEU_ADT_OBJECT_TYPE_DESCRIPTOR><OBJECT_TYPE>TABL/DT</OBJECT_TYPE>
   <OBJECT_TYPE_LABEL>Table</OBJECT_TYPE_LABEL><OBJNAME_MAXLENGTH>30</OBJNAME_MAXLENGTH>
  </SEU_ADT_OBJECT_TYPE_DESCRIPTOR>
 </DATA></asx:values></asx:abap>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)) as request:
            result = read_types(object_type="CLAS/OC")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["total"], 2)
        self.assertEqual(result.data["types"][0]["OBJECT_TYPE"], "CLAS/OC")
        self.assertEqual(result.data["types"][0]["OBJNAME_MAXLENGTH"], "30")
        self.assertEqual(request.call_args.kwargs["method"], "POST")


class OperationRiskTests(unittest.TestCase):
    def test_execution_backed_new_commands_are_high_risk(self):
        for command in ("transport check", "runtime workprocesses"):
            with self.subTest(command=command):
                operation = policy.operation(command)
                self.assertEqual(operation["type"], "execution")
                self.assertEqual(operation["risk_level"], "high")
                self.assertTrue(operation["approval_required"])
                self.assertEqual(operation["approval_mechanism"],
                                 "fresh_confirmation_or_bound_plan")


class AbapDocSourceTests(unittest.TestCase):
    def test_get_class_can_request_abap_doc_enriched_source(self):
        get_class = getattr(handlers, "get_class")
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse("class zexample.")) as request:
            result = get_class("ZEXAMPLE", include_abap_doc=True)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["source"], "class zexample.")
        self.assertEqual(request.call_args.kwargs["params"],
                         {"withAbapDocFromShortTexts": "true"})


class SystemInformationTests(unittest.TestCase):
    def test_system_information_normalizes_atom_entries(self):
        # A missing system_info function or a parser that drops Atom IDs and
        # titles makes this fail; both are required by `system info`.
        system_info = getattr(handlers, "system_info", None)
        self.assertTrue(callable(system_info), "handlers.system_info is not implemented")
        payload = """<?xml version="1.0" encoding="utf-8"?>
<atom:feed xmlns:atom="http://www.w3.org/2005/Atom">
  <atom:title>System Information</atom:title>
  <atom:entry><atom:id>KernelRelease</atom:id><atom:title>785</atom:title></atom:entry>
  <atom:entry><atom:id>DBSystem</atom:id><atom:title>HDB</atom:title></atom:entry>
</atom:feed>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)) as request:
            result = system_info("information")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["aspect"], "information")
        self.assertEqual(result.data["entries"], [
            {"id": "KernelRelease", "title": "785"},
            {"id": "DBSystem", "title": "HDB"},
        ])
        self.assertIn("/system/information", request.call_args.args[0])
        self.assertEqual(request.call_args.kwargs["extra_headers"]["Accept"],
                         "application/atom+xml;type=feed")


class InactiveObjectTests(unittest.TestCase):
    def test_inactive_objects_include_identity_and_uri(self):
        list_inactive = getattr(handlers, "list_inactive_objects", None)
        self.assertTrue(callable(list_inactive), "handlers.list_inactive_objects is not implemented")
        payload = """<?xml version="1.0" encoding="utf-8"?>
<ioc:inactiveObjects xmlns:ioc="http://www.sap.com/abapxml/inactiveCtsObjects"
 xmlns:adtcore="http://www.sap.com/adt/core">
  <ioc:object adtcore:name="ZCL_EXAMPLE" adtcore:type="CLAS/OCX"
    adtcore:uri="/sap/bc/adt/oo/classes/zcl_example"
    adtcore:description="Example class">
    <adtcore:packageRef adtcore:name="ZPKG" adtcore:type="DEVC/K"/>
  </ioc:object>
</ioc:inactiveObjects>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)) as request:
            result = list_inactive()

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.kind, "objects")
        self.assertEqual(result.data["objects"], [{
            "name": "ZCL_EXAMPLE",
            "type": "CLAS/OCX",
            "uri": "/sap/bc/adt/oo/classes/zcl_example",
            "description": "Example class",
            "package": "ZPKG",
        }])
        self.assertIn("/activation/inactiveobjects", request.call_args.args[0])


class ElementInfoTests(unittest.TestCase):
    payload = """<?xml version="1.0" encoding="utf-8"?>
<abapsource:elementInfo xmlns:abapsource="http://www.sap.com/adt/abapsource"
 xmlns:adtcore="http://www.sap.com/adt/core" adtcore:name="ZCL_EXAMPLE"
 adtcore:type="CLAS/OC" adtcore:uri="/sap/bc/adt/oo/classes/zcl_example">
 <abapsource:properties><abapsource:entry abapsource:key="visibility">global</abapsource:entry></abapsource:properties>
 <abapsource:documentation abapsource:type="text/plain">Example</abapsource:documentation>
 <abapsource:elementInfo adtcore:name="METHOD" adtcore:type="CLAS/OM">
  <abapsource:properties><abapsource:entry abapsource:key="level">static</abapsource:entry></abapsource:properties>
 </abapsource:elementInfo>
</abapsource:elementInfo>"""

    def test_element_info_preserves_properties_and_nested_elements(self):
        inspect_element = getattr(handlers, "inspect_element", None)
        self.assertTrue(callable(inspect_element), "handlers.inspect_element is not implemented")
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(self.payload)) as request:
            result = inspect_element("ZCL_EXAMPLE", "CLAS/OC")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["name"], "ZCL_EXAMPLE")
        self.assertEqual(result.data["properties"], {"visibility": "global"})
        self.assertEqual(result.data["documentation"], "Example")
        self.assertEqual(result.data["elements"][0]["name"], "METHOD")
        self.assertEqual(result.data["elements"][0]["properties"], {"level": "static"})
        self.assertEqual(request.call_args.kwargs["params"],
                         {"path": "ZCL_EXAMPLE", "type": "CLAS/OC"})

    def test_cds_related_objects_uses_entity_route(self):
        cds_dependencies = getattr(handlers, "cds_dependencies", None)
        self.assertTrue(callable(cds_dependencies), "handlers.cds_dependencies is not implemented")
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(self.payload)) as request:
            result = cds_dependencies("ZC_EXAMPLE", related=True)
        self.assertFalse(result.is_error, result.text)
        self.assertIn("/ddic/ddl/relatedObjects/entity/zc_example", request.call_args.args[0])
        self.assertIn("application/vnd.sap.adt.ddl.relatedObjects.v1+xml",
                      request.call_args.kwargs["extra_headers"]["Accept"])

    def test_cds_dependency_graph_uses_verified_model_and_metrics(self):
        cds_dependencies = getattr(handlers, "cds_dependencies", None)
        self.assertTrue(callable(cds_dependencies), "handlers.cds_dependencies is not implemented")
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(self.payload)) as request:
            result = cds_dependencies("ZC_EXAMPLE", add_metrics=True)

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["source_name"], "ZC_EXAMPLE")
        self.assertIn("elements", result.data)
        self.assertIn("/ddic/ddl/dependencies/graphdata", request.call_args.args[0])
        self.assertEqual(request.call_args.kwargs["params"],
                         {"ddlsourceName": "ZC_EXAMPLE", "addMetrics": "true"})


class RelatedSourceTests(unittest.TestCase):
    def test_get_rap_supports_ddlx_source(self):
        if "ddlx" not in rap.RESOURCES:
            self.fail("DDLX source is not registered in rap.RESOURCES")
        response = FakeResponse("extension annotate view I_CURRENCY { }")
        response.status_code = 200
        with patch.object(rap.client, "make_adt_request", return_value=response) as request:
            result = rap.get_object("ddlx", "C_EXAMPLE")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["source"], "extension annotate view I_CURRENCY { }")
        self.assertIn("/ddic/ddlx/sources/c_example/source/main", request.call_args.args[0])


class TypeHierarchyTests(unittest.TestCase):
    def test_type_hierarchy_posts_position_and_parses_entries(self):
        hierarchy = getattr(handlers, "type_hierarchy", None)
        self.assertTrue(callable(hierarchy), "handlers.type_hierarchy is not implemented")
        xml = """<hierarchy:info xmlns:hierarchy="http://www.sap.com/adt/hierarchy"
 xmlns:adtcore="http://www.sap.com/adt/core"><hierarchy:entries>
 <hierarchy:entry adtcore:name="ZCHILD" adtcore:type="CLAS/OC"
  adtcore:uri="/sap/bc/adt/oo/classes/zchild"/>
 </hierarchy:entries></hierarchy:info>"""
        uri = "/sap/bc/adt/oo/classes/zparent/source/main"
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(xml)) as request:
            result = hierarchy(uri, "class zparent definition.", line=1, column=6)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["entries"][0]["name"], "ZCHILD")
        self.assertEqual(request.call_args.kwargs["method"], "POST")
        self.assertEqual(request.call_args.kwargs["params"],
                         {"uri": uri + "#start=1,6", "type": "subTypes"})


class FormatterTests(unittest.TestCase):
    def test_format_source_returns_sap_formatted_text_without_saving(self):
        format_source = getattr(handlers, "format_source", None)
        self.assertTrue(callable(format_source), "handlers.format_source is not implemented")
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse("REPORT ztest.\r\n")) as request:
            result = format_source("report ztest.\n")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.kind, "source")
        self.assertEqual(result.data["source"], "REPORT ztest.\r\n")
        self.assertEqual(request.call_args.kwargs["method"], "POST")
        self.assertEqual(request.call_args.kwargs["data"], "report ztest.\n".encode("utf-8"))

    def test_format_source_diff_reports_changed_buffer(self):
        format_source = getattr(handlers, "format_source", None)
        self.assertTrue(callable(format_source), "handlers.format_source is not implemented")
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse("REPORT ztest.\n")):
            result = format_source("report ztest.\n", with_diff=True)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.kind, "diff")
        self.assertTrue(result.data["diffs"][0]["changed"])
        self.assertIn("-report ztest.", result.data["diffs"][0]["diff"])

    def test_formatter_settings_are_read_from_attributes(self):
        formatter_settings = getattr(handlers, "formatter_settings", None)
        self.assertTrue(callable(formatter_settings), "handlers.formatter_settings is not implemented")
        payload = """<abapformatter:PrettyPrinterSettings
 xmlns:abapformatter="http://www.sap.com/adt/prettyprintersettings"
 abapformatter:indentation="false" abapformatter:style="none"/>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)):
            result = formatter_settings()
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["indentation"], "false")
        self.assertEqual(result.data["style"], "none")


class DataPreviewTests(unittest.TestCase):
    def test_preview_rows_builds_bounded_select_for_safe_identifier(self):
        preview_data = getattr(handlers, "preview_data", None)
        self.assertTrue(callable(preview_data), "handlers.preview_data is not implemented")
        expected = handlers.AdtResult(kind="rows", data={"columns": [], "rows": []})
        with patch.object(handlers, "run_sql", return_value=expected) as run_sql:
            result = preview_data("cds", "I_CURRENCY", top=3)
        self.assertIs(result, expected)
        run_sql.assert_called_once_with("SELECT * FROM I_CURRENCY", max_rows=3)

    def test_preview_metadata_extracts_columns_and_parameters(self):
        read_metadata = getattr(handlers, "preview_metadata", None)
        self.assertTrue(callable(read_metadata), "handlers.preview_metadata is not implemented")
        payload = """<dataPreview:tableData xmlns:dataPreview="http://www.sap.com/adt/dataPreview">
 <dataPreview:name>ZWATTV01</dataPreview:name>
 <dataPreview:cdsEntityName>Z_WATT_CDS_P</dataPreview:cdsEntityName>
 <dataPreview:columns><dataPreview:metadata dataPreview:name="MANDT" dataPreview:type="C"
  dataPreview:length="3"/><dataPreview:dataSet/></dataPreview:columns>
 <dataPreview:parameters><dataPreview:paramName>P_MANDT</dataPreview:paramName>
  <dataPreview:paramType>clnt(3)</dataPreview:paramType><dataPreview:paramValue/>
 </dataPreview:parameters></dataPreview:tableData>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)):
            result = read_metadata("cds", "Z_WATT_CDS_P")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["columns"][0]["name"], "MANDT")
        self.assertEqual(result.data["parameters"][0]["name"], "P_MANDT")
        self.assertEqual(result.data["parameters"][0]["type"], "clnt(3)")

    def test_preview_binds_cds_parameters_as_quoted_literals(self):
        preview_data = getattr(handlers, "preview_data", None)
        self.assertTrue(callable(preview_data), "handlers.preview_data is not implemented")
        expected = handlers.AdtResult(kind="rows", data={"columns": [], "rows": []})
        with patch.object(handlers, "run_sql", return_value=expected) as run_sql:
            result = preview_data("cds", "Z_CDS", parameters={"P_MANDT": "800"})
        self.assertIs(result, expected)
        run_sql.assert_called_once_with(
            "SELECT * FROM Z_CDS( P_MANDT = '800' )", max_rows=20)

    def test_preview_escapes_parameter_literal(self):
        preview_data = getattr(handlers, "preview_data", None)
        self.assertTrue(callable(preview_data), "handlers.preview_data is not implemented")
        expected = handlers.AdtResult(kind="rows", data={"columns": [], "rows": []})
        with patch.object(handlers, "run_sql", return_value=expected) as run_sql:
            preview_data("cds", "Z_CDS", parameters={"P_TEXT": "a'b"})
        run_sql.assert_called_once_with(
            "SELECT * FROM Z_CDS( P_TEXT = 'a''b' )", max_rows=20)

    def test_preview_rejects_sql_injection_shape(self):
        preview_data = getattr(handlers, "preview_data", None)
        self.assertTrue(callable(preview_data), "handlers.preview_data is not implemented")
        result = preview_data("cds", "I_CURRENCY; DELETE FROM T000", top=3)
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, "BAD_REQUEST")


class CdsTestSupportTests(unittest.TestCase):
    def test_test_double_data_extracts_doubles(self):
        read_double_data = getattr(handlers, "cds_test_double_data", None)
        self.assertTrue(callable(read_double_data), "handlers.cds_test_double_data is not implemented")
        payload = """<cdstobetested xmlns="http://www.sap.com/adt/cdsfrwk/cds">
 <cdsundertest>ZC_EXAMPLE</cdsundertest>
 <doublelist><double double_name="ZTABLE" double_type="TABLE"/></doublelist>
</cdstobetested>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)):
            result = read_double_data("ZC_EXAMPLE")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["doubles"], [{"name": "ZTABLE", "type": "TABLE"}])

    def test_dependency_body_errors_are_not_success(self):
        read_deps = getattr(handlers, "cds_test_dependencies", None)
        self.assertTrue(callable(read_deps), "handlers.cds_test_dependencies is not implemented")
        payload = """<abapsource:elementInfo xmlns:abapsource="http://www.sap.com/adt/abapsource"
 xmlns:adtcore="http://www.sap.com/adt/core">
 <abapsource:properties/>
 <abapsource:elementInfo adtcore:name="CDSFRWK_ERRORS">
  <abapsource:properties><abapsource:entry abapsource:key="MSG1">DDLSource not found</abapsource:entry></abapsource:properties>
 </abapsource:elementInfo>
</abapsource:elementInfo>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)):
            result = read_deps("ZC_MISSING")
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, "BAD_REQUEST")


class ActivationResultTests(unittest.TestCase):
    def test_activation_result_retains_xml_and_messages(self):
        get_result = getattr(handlers, "get_activation_result", None)
        self.assertTrue(callable(get_result), "handlers.get_activation_result is not implemented")
        payload = """<?xml version="1.0" encoding="utf-8"?>
<chkl:messages xmlns:chkl="http://www.sap.com/abapxml/checklist">
  <msg type="E" objDescr="ZCL_EXAMPLE"><shortText><txt>Activation failed</txt></shortText></msg>
</chkl:messages>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)) as request:
            result = get_result("result-1")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["result_id"], "result-1")
        self.assertEqual(result.data["messages"][0]["text"], "Activation failed")
        self.assertIn("Activation failed", result.data["xml"])
        self.assertIn("/activation/results/result-1", request.call_args.args[0])


class TransportCheckSourceTests(unittest.TestCase):
    def test_transport_check_source_reads_request_and_disables_lock_check(self):
        build = getattr(handlers, "transport_check_source", None)
        self.assertTrue(callable(build), "handlers.transport_check_source is not implemented")
        source = build("P21E_C_PIS")
        self.assertIn("iv_trkorr = 'P21E_C_PIS'", source)
        self.assertIn("iv_check_lockability = ' '", source)
        self.assertIn("iv_collect_mode = 'X'", source)
        self.assertIn("CALL FUNCTION 'TR_CHECK_REQUEST'", source)
        self.assertNotIn("TR_RELEASE_REQUEST", source)
        with self.assertRaises(ValueError):
            build("P21E_C_PIS' OR '1'='1")


class TransportCheckResultValidationTests(unittest.TestCase):
    def _result(self, text):
        return handlers.AdtResult(kind="execution", data={"output": {"text": text}})

    def test_nonzero_read_and_check_return_codes_fail(self):
        validate = getattr(handlers, "validate_transport_check_result", None)
        self.assertTrue(callable(validate))
        for text in ("TR_READ_RC=2", "TR_CHECK_RC=3 MESSAGES=1"):
            with self.subTest(text=text):
                result = validate(self._result(text))
                self.assertTrue(result.is_error)
                self.assertEqual(result.error_code, errors.EXECUTION_FAILED)

    def test_zero_check_return_code_remains_success(self):
        validate = handlers.validate_transport_check_result
        result = validate(self._result("TR_CHECK_RC=0 MESSAGES=36\nW TK 296"))
        self.assertFalse(result.is_error)

    def test_missing_marker_is_incomplete_evidence(self):
        validate = handlers.validate_transport_check_result
        result = validate(self._result(""))
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.EXECUTION_INCOMPLETE)


class ActivationResultMetadataTests(unittest.TestCase):
    def test_activation_preserves_result_location_without_other_headers(self):
        response = FakeResponse("""<chkl:messages xmlns:chkl="http://www.sap.com/abapxml/checklist">
 <chkl:properties activationExecuted="true"/></chkl:messages>""")
        response.headers = {
            "Location": "/sap/bc/adt/activation/results/RESULT_1",
            "Set-Cookie": "secret-cookie",
        }
        with patch.object(handlers, "get_object_uri", return_value="/sap/bc/adt/oo/classes/zexample"), \
             patch.object(handlers, "make_adt_request", return_value=response):
            result = handlers.activate_objects([{"type": "class", "name": "ZEXAMPLE"}])
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.meta["result_uri"], "/sap/bc/adt/activation/results/RESULT_1")
        self.assertNotIn("Set-Cookie", result.meta)


class ActivationGraphTests(unittest.TestCase):
    def test_activation_graph_passes_object_and_log_identity(self):
        read_graph = getattr(handlers, "activation_graph", None)
        self.assertTrue(callable(read_graph), "handlers.activation_graph is not implemented")
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse("<graph/>")) as request:
            result = read_graph("ZTABLE", "TABL/DT", "ACTTABLZTABLE")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["xml"], "<graph/>")

    def test_activation_graph_parses_real_node_schema(self):
        read_graph = getattr(handlers, "activation_graph")
        payload = """<actgraph:activationgraph xmlns:actgraph="http://www.sap.com/adt/ddic/logs/activationgraph"
 xmlns:adtcore="http://www.sap.com/adt/core" xmlns:tm="http://www.sap.com/cts/adt/tm">
 <actgraph:logname>LOG_1</actgraph:logname><actgraph:nodes>
  <actgraph:node actgraph:id="1" adtcore:uri="/sap/bc/adt/ddic/ddl/sources/zcds"
   adtcore:name="ZCDS" tm:type="DDLS"><actgraph:properties>
   <actgraph:property actgraph:name="rc" actgraph:value="0"/>
  </actgraph:properties></actgraph:node>
 </actgraph:nodes><actgraph:connections/></actgraph:activationgraph>"""
        with patch.object(handlers, "make_adt_request", return_value=FakeResponse(payload)) as request:
            result = read_graph("ZCDS", "DDLS/DF", "ACTLOG")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["logname"], "LOG_1")
        self.assertEqual(result.data["nodes"][0]["name"], "ZCDS")
        self.assertEqual(result.data["nodes"][0]["properties"], {"rc": "0"})
        self.assertEqual(request.call_args.kwargs["params"], {
            "objectName": "ZCDS", "objectType": "DDLS/DF", "logName": "ACTLOG"})


class TextElementTests(unittest.TestCase):
    def test_text_elements_fetch_each_advertised_source_part(self):
        get_text_elements = getattr(handlers, "get_text_elements", None)
        self.assertTrue(callable(get_text_elements), "handlers.get_text_elements is not implemented")
        metadata = """<?xml version="1.0" encoding="utf-8"?>
<rept:textElement xmlns:rept="http://www.sap.com/adt/textelements"
 xmlns:adtcore="http://www.sap.com/adt/core" adtcore:name="ZREPORT"
 adtcore:type="PROG/PX" adtcore:description="Example report">
  <rept:subobject adtcore:name="symbols">
    <atom:link xmlns:atom="http://www.w3.org/2005/Atom" href="source/symbols"
      rel="http://www.sap.com/adt/relations/source"
      type="application/vnd.sap.adt.textelements.symbols.v1"/>
  </rept:subobject>
  <rept:subobject adtcore:name="selections">
    <atom:link xmlns:atom="http://www.w3.org/2005/Atom" href="source/selections"
      rel="http://www.sap.com/adt/relations/source"
      type="application/vnd.sap.adt.textelements.selections.v1"/>
  </rept:subobject>
</rept:textElement>"""

        def fake_request(url, **kwargs):
            if url.endswith("/textelements/programs/zreport"):
                return FakeResponse(metadata)
            if url.endswith("/source/symbols"):
                return FakeResponse("001=Save\n")
            if url.endswith("/source/selections"):
                return FakeResponse("P_DATE =?...\n")
            raise AssertionError(url)

        with patch.object(handlers, "make_adt_request", side_effect=fake_request):
            result = get_text_elements("program", "ZREPORT")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual(result.data["description"], "Example report")
        self.assertEqual(result.data["parts"], [
            {"name": "symbols", "source": "001=Save\n", "truncated": False},
            {"name": "selections", "source": "P_DATE =?...\n", "truncated": False},
        ])


class ExtraDefinitionTests(unittest.TestCase):
    def test_verified_ddic_and_document_types_have_read_specs(self):
        expected = {
            "ddlx": ("/ddic/ddlx/sources", "DDLX/EX"),
            "drul": ("/ddic/drul/sources", "DRUL/DRL"),
            "dtdc": ("/ddic/dtdc/sources", "DTDC/DF"),
            "db-procedure-proxy": ("/ddic/dbprocedureproxies", "SQSC/DU"),
            "ktd": ("/documentation/ktd/documents", "SKTD/TYP"),
        }
        specs = getattr(lifecycle, "DEFINITION_SPECS", {})
        for kind, (path, adt_type) in expected.items():
            self.assertIn(kind, specs, kind)
            self.assertEqual(specs[kind][0], path.lstrip("/"))
            self.assertEqual(specs[kind][1], adt_type)

    def test_table_type_definition_is_returned_as_verified_xml(self):
        if "table-type" not in lifecycle.XML_TYPES:
            self.fail("table-type definition reads are not implemented")
        payload = """<?xml version="1.0" encoding="utf-8"?>
<ttyp:tableType xmlns:ttyp="http://www.sap.com/dictionary/tabletype"
 xmlns:adtcore="http://www.sap.com/adt/core" adtcore:name="ZABAP_T_EMAIL_ADDR"
 adtcore:type="TTYP/DA" adtcore:description="E-mail Receivers">
  <ttyp:rowType><ttyp:typeName>ZABAP_S_EMAIL_ADDR</ttyp:typeName></ttyp:rowType>
</ttyp:tableType>"""
        response = FakeResponse(payload)
        response.status_code = 200
        with patch.object(lifecycle.client, "make_adt_request", return_value=response) as request:
            data = lifecycle.definition("table-type", "ZABAP_T_EMAIL_ADDR")

        self.assertEqual(data["object"], {"type": "table-type", "name": "ZABAP_T_EMAIL_ADDR"})
        self.assertIn("ZABAP_S_EMAIL_ADDR", data["xml"])
        self.assertFalse(data["editable"])
        self.assertIn("/ddic/tabletypes/zabap_t_email_addr", request.call_args.args[0])


class CommandRegistrationTests(unittest.TestCase):
    def test_batch_one_commands_are_registered(self):
        runner = CliRunner()
        for args in (["system", "info", "--help"],
                     ["activation", "inactive", "--help"],
                     ["activation", "result", "--help"],
                     ["get-text-elements", "--help"],
                     ["inspect-element", "--help"],
                     ["cds-dependencies", "--help"],
                     ["runtime", "--help"],
                     ["atc", "--help"],
                     ["api-release", "--help"],
                     ["preview-data", "--help"],
                     ["object-relations", "--help"],
                     ["format-source", "--help"],
                     ["formatter-settings", "--help"]):
            result = runner.invoke(cli, args)
            self.assertEqual(result.exit_code, 0, (args, result.output))


if __name__ == "__main__":
    unittest.main()
