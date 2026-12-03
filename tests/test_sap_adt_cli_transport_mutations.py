"""Transport request/task mutation protocol and safety behavior."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sap_adt import errors  # noqa: E402
from sap_adt.adt import handlers  # noqa: E402
from sap_adt.adt.parsers import records  # noqa: E402
from test_sap_adt_cli_config import load_cli_module  # noqa: E402


class FakeResponse:
    def __init__(self, text, status_code=200, headers=None):
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status_code
        self.headers = headers or {}


REQUEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" tm:object_type="K">
  <tm:request tm:number="DEVK900001" tm:parent="" tm:owner="DEVELOPER"
              tm:desc="Original description" tm:status="D"
              tm:target="ECQ" tm:cts_project="PROJECT_A">
    <tm:long_desc>
      <tm:long_desc_line tm:long_desc_text="first line"/>
      <tm:long_desc_line tm:long_desc_text="second line"/>
    </tm:long_desc>
  </tm:request>
</tm:root>"""

TASK_XML = """<?xml version="1.0" encoding="utf-8"?>
<tm:root xmlns:tm="http://www.sap.com/cts/adt/tm" tm:object_type="T">
  <tm:request tm:number="DEVK900001" tm:owner="DEVELOPER" tm:status="D"
              tm:desc="Parent request" tm:target="ECQ"/>
  <tm:task tm:number="DEVK900002" tm:parent="DEVK900001"
           tm:owner="DEVELOPER" tm:desc="Task description" tm:status="D">
    <tm:long_desc/>
  </tm:task>
</tm:root>"""

REQUEST_WITH_OBJECTS = REQUEST_XML.replace(
    "  </tm:request>",
    """    <tm:abap_object tm:pgmid="R3TR" tm:type="CLAS" tm:name="ZCL_A"
                   tm:position="000001"/>
    <tm:abap_object tm:pgmid="R3TR" tm:type="PROG" tm:name="ZPROG_B"
                   tm:position="000002"/>
  </tm:request>""")

TASK_WITH_OBJECT = TASK_XML.replace(
    "    <tm:long_desc/>",
    """    <tm:long_desc/>
    <tm:abap_object tm:pgmid="R3TR" tm:type="CLAS" tm:name="ZCL_TASK"
                   tm:position="000009"/>""")


class TransportResourceParserTests(unittest.TestCase):
    def test_parses_request_and_task_identity_and_editable_fields(self):
        request = records.parse_transport_resource(
            REQUEST_XML.encode(), "DEVK900001")
        self.assertEqual(request["kind"], "request")
        self.assertEqual(request["trkorr"], "DEVK900001")
        self.assertEqual(request["description"], "Original description")
        self.assertEqual(request["target"], "ECQ")
        self.assertEqual(request["cts_project"], "PROJECT_A")
        self.assertEqual(request["long_description"], "first line\nsecond line")

        task = records.parse_transport_resource(
            TASK_XML.encode(), "DEVK900002")
        self.assertEqual(task["kind"], "task")
        self.assertEqual(task["trkorr"], "DEVK900002")
        self.assertEqual(task["parent"], "DEVK900001")
        self.assertEqual(task["description"], "Task description")
        self.assertEqual(task["long_description"], "")

    def test_parses_only_objects_directly_assigned_to_the_resource(self):
        request = records.parse_transport_resource(
            REQUEST_WITH_OBJECTS.encode(), "DEVK900001")
        self.assertEqual(request["objects"], [
            {"pgmid": "R3TR", "type": "CLAS", "name": "ZCL_A",
             "position": "000001"},
            {"pgmid": "R3TR", "type": "PROG", "name": "ZPROG_B",
             "position": "000002"},
        ])

        task = records.parse_transport_resource(
            TASK_WITH_OBJECT.encode(), "DEVK900002")
        self.assertEqual(task["objects"], [
            {"pgmid": "R3TR", "type": "CLAS", "name": "ZCL_TASK",
             "position": "000009"},
        ])


class UpdateTransportHandlerTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._base = patch.object(
            handlers, "_base", return_value="https://sap.example.invalid")
        self._base.start()
        self.addCleanup(self._base.stop)

    def _route(self, initial_xml, updated_xml, put_status=200):
        def fake(url, method="GET", **kwargs):
            self.calls.append({"url": url, "method": method, **kwargs})
            if method == "PUT":
                return FakeResponse("<tm:root xmlns:tm='http://www.sap.com/cts/adt/tm'/>",
                                    status_code=put_status)
            gets = sum(1 for c in self.calls if c["method"] == "GET")
            payload = initial_xml if gets == 1 else updated_xml
            return FakeResponse(payload, headers={"ETag": '"etag-1"'})
        return patch.object(handlers, "make_adt_request", side_effect=fake)

    def test_description_update_echoes_full_request_and_reads_back(self):
        updated = REQUEST_XML.replace("Original description", "New description")
        with self._route(REQUEST_XML, updated):
            result = handlers.update_transport(
                "DEVK900001", description="New description")

        self.assertFalse(result.is_error, result.text)
        self.assertEqual([c["method"] for c in self.calls], ["GET", "PUT", "GET"])
        put = self.calls[1]
        self.assertTrue(put["url"].endswith(
            "/sap/bc/adt/cts/transportrequests/DEVK900001"))
        self.assertEqual(put["extra_headers"]["If-Match"], '"etag-1"')
        body = put["data"].decode("utf-8")
        for fragment in (
            '<tm:request',
            'tm:number="DEVK900001"',
            'tm:desc="New description"',
            'tm:target="ECQ"',
            'tm:cts_project="PROJECT_A"',
            'tm:long_desc_text="first line"',
            'tm:long_desc_text="second line"',
        ):
            self.assertIn(fragment, body)
        self.assertEqual(result.data["transport"]["description"], "New description")
        self.assertTrue(result.meta["verified"])

    def test_owner_change_uses_changeowner_action(self):
        updated = REQUEST_XML.replace('tm:owner="DEVELOPER"', 'tm:owner="NEWOWNER"')
        with self._route(REQUEST_XML, updated):
            result = handlers.update_transport(
                "DEVK900001", owner="newowner")

        self.assertFalse(result.is_error, result.text)
        put = self.calls[1]
        body = put["data"].decode("utf-8")
        self.assertIn('tm:useraction="changeowner"', body)
        self.assertIn('tm:number="DEVK900001"', body)
        self.assertIn('tm:targetuser="NEWOWNER"', body)
        self.assertNotIn("<tm:request", body)
        self.assertEqual(result.data["transport"]["owner"], "NEWOWNER")
        self.assertEqual(result.meta["changed_fields"], ["owner"])

    def test_target_change_uses_changetarget_action(self):
        updated = REQUEST_XML.replace('tm:target="ECQ"', 'tm:target="QAS"')
        with self._route(REQUEST_XML, updated):
            result = handlers.update_transport(
                "DEVK900001", target="QAS")

        self.assertFalse(result.is_error, result.text)
        body = self.calls[1]["data"].decode("utf-8")
        self.assertIn('tm:useraction="changetarget"', body)
        self.assertIn('<tm:request', body)
        self.assertIn('tm:target="QAS"', body)
        self.assertEqual(result.data["transport"]["target"], "QAS")
        self.assertEqual(result.meta["changed_fields"], ["target"])

    def test_cts_project_change_uses_changeproject_action(self):
        updated = REQUEST_XML.replace(
            'tm:cts_project="PROJECT_A"', 'tm:cts_project="PROJECT_B"')
        with self._route(REQUEST_XML, updated):
            result = handlers.update_transport(
                "DEVK900001", cts_project="PROJECT_B")

        self.assertFalse(result.is_error, result.text)
        body = self.calls[1]["data"].decode("utf-8")
        self.assertIn('tm:useraction="changeproject"', body)
        self.assertIn('<tm:request', body)
        self.assertIn('tm:cts_project="PROJECT_B"', body)
        self.assertEqual(result.data["transport"]["cts_project"], "PROJECT_B")
        self.assertEqual(result.meta["changed_fields"], ["cts_project"])

    def test_action_groups_are_mutually_exclusive_before_network_access(self):
        cases = (
            {"description": "new", "owner": "OTHER"},
            {"long_description": "new", "target": "QAS"},
            {"target": "QAS", "cts_project": "PROJECT_B"},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self._route(REQUEST_XML, REQUEST_XML):
                result = handlers.update_transport("DEVK900001", **kwargs)
            self.assertTrue(result.is_error)
            self.assertEqual(result.error_code, errors.BAD_REQUEST)
            self.assertEqual(self.calls, [])

    def test_target_and_cts_project_are_rejected_for_tasks(self):
        for kwargs in ({"target": "QAS"}, {"cts_project": "PROJECT_B"}):
            self.calls.clear()
            with self.subTest(kwargs=kwargs), self._route(TASK_XML, TASK_XML):
                result = handlers.update_transport("DEVK900002", **kwargs)
            self.assertTrue(result.is_error)
            self.assertEqual(result.error_code, errors.BAD_REQUEST)
            self.assertNotIn("PUT", [c["method"] for c in self.calls])

    def test_task_long_description_uses_task_element(self):
        updated = TASK_XML.replace(
            "<tm:long_desc/>",
            '<tm:long_desc><tm:long_desc_line tm:long_desc_text="new text"/>'
            "</tm:long_desc>")
        with self._route(TASK_XML, updated):
            result = handlers.update_transport(
                "DEVK900002", long_description="new text")
        self.assertFalse(result.is_error, result.text)
        body = self.calls[1]["data"].decode("utf-8")
        self.assertIn("<tm:task", body)
        self.assertIn('tm:number="DEVK900002"', body)
        self.assertIn('tm:long_desc_text="new text"', body)

    def test_dry_run_does_not_put(self):
        with self._route(REQUEST_XML, REQUEST_XML):
            result = handlers.update_transport(
                "DEVK900001", description="New description", dry_run=True)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual([c["method"] for c in self.calls], ["GET"])
        self.assertTrue(result.meta["dry_run"])
        self.assertEqual(result.meta["changes"]["description"], "New description")

    def test_missing_request_maps_to_object_not_found(self):
        def fake(url, method="GET", **kwargs):
            raise handlers.AdtHttpError(
                "HTTP 400: request does not exist in system", status=400)

        with patch.object(handlers, "make_adt_request", side_effect=fake):
            result = handlers.update_transport(
                "DEVK900001", description="New description")
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.OBJECT_NOT_FOUND)

    def _put_raises(self, second_get):
        """PUT raises a 400; first GET is the baseline, second GET is readback."""
        gets = {"n": 0}

        def fake(url, method="GET", **kwargs):
            if method == "PUT":
                raise handlers.AdtHttpError(
                    "HTTP 400: attribute is invalid", status=400)
            gets["n"] += 1
            return FakeResponse(REQUEST_XML) if gets["n"] == 1 else second_get()

        return fake

    def test_rejected_put_with_unchanged_readback_reports_sap_rejection(self):
        fake = self._put_raises(lambda: FakeResponse(REQUEST_XML))
        with patch.object(handlers, "make_adt_request", side_effect=fake):
            result = handlers.update_transport(
                "DEVK900001", description="New description")
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.BAD_REQUEST)
        self.assertIn("attribute is invalid", result.text)

    def test_rejected_put_with_partial_change_is_write_incomplete(self):
        changed = REQUEST_XML.replace("Original description", "New description")
        fake = self._put_raises(lambda: FakeResponse(changed))
        with patch.object(handlers, "make_adt_request", side_effect=fake):
            result = handlers.update_transport(
                "DEVK900001", description="New description",
                long_description="replaced")
        self.assertEqual(result.error_code, errors.WRITE_INCOMPLETE)

    def test_failed_put_and_failed_readback_is_write_incomplete(self):
        def second_get():
            raise handlers.AdtHttpError("readback timed out", status=None)

        fake = self._put_raises(second_get)
        with patch.object(handlers, "make_adt_request", side_effect=fake):
            result = handlers.update_transport(
                "DEVK900001", description="New description")
        self.assertEqual(result.error_code, errors.WRITE_INCOMPLETE)

    def test_rejected_put_confirmed_by_readback_is_verified(self):
        changed = REQUEST_XML.replace("Original description", "New description")
        fake = self._put_raises(lambda: FakeResponse(changed))
        with patch.object(handlers, "make_adt_request", side_effect=fake):
            result = handlers.update_transport(
                "DEVK900001", description="New description")
        self.assertFalse(result.is_error, result.text)
        self.assertTrue(result.meta["verified"])
        self.assertIn("attribute is invalid", result.meta["put_error"])

    def test_readback_failure_after_put_is_write_incomplete(self):
        def fake(url, method="GET", **kwargs):
            self.calls.append(method)
            if method == "PUT":
                return FakeResponse("")
            if method == "GET" and self.calls.count("GET") == 1:
                return FakeResponse(REQUEST_XML)
            raise handlers.AdtHttpError("readback failed", status=500)

        with patch.object(handlers, "make_adt_request", side_effect=fake):
            result = handlers.update_transport(
                "DEVK900001", description="New description")
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.WRITE_INCOMPLETE)


class RemoveTransportObjectHandlerTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._base = patch.object(
            handlers, "_base", return_value="https://sap.example.invalid")
        self._base.start()
        self.addCleanup(self._base.stop)

    def _router(self, after_xml, put_error=None, initial_xml=REQUEST_WITH_OBJECTS):
        def fake(url, method="GET", **kwargs):
            self.calls.append({"url": url, "method": method, **kwargs})
            if method == "PUT":
                if put_error:
                    raise put_error
                return FakeResponse("")
            gets = sum(1 for c in self.calls if c["method"] == "GET")
            return FakeResponse(
                initial_xml if gets == 1 else after_xml,
                headers={"ETag": '"etag-1"'})
        return patch.object(handlers, "make_adt_request", side_effect=fake)

    def test_remove_objects_resolves_positions_and_reads_back(self):
        with self._router(REQUEST_XML):
            result = handlers.remove_transport_objects(
                "DEVK900001", ["R3TR:CLAS:ZCL_A", "R3TR:PROG:ZPROG_B"])

        self.assertFalse(result.is_error, result.text)
        self.assertEqual([c["method"] for c in self.calls],
                         ["GET", "PUT", "GET"])
        put = self.calls[1]
        self.assertIn('tm:useraction="removeobject"', put["data"].decode())
        self.assertIn('tm:number="DEVK900001"', put["data"].decode())
        self.assertIn('<tm:request>', put["data"].decode())
        for fragment in (
            'tm:pgmid="R3TR" tm:type="CLAS" tm:name="ZCL_A" tm:position="000001"',
            'tm:pgmid="R3TR" tm:type="PROG" tm:name="ZPROG_B" tm:position="000002"',
        ):
            self.assertIn(fragment, put["data"].decode())
        self.assertEqual(result.data["trkorr"], "DEVK900001")
        self.assertEqual([o["name"] for o in result.data["deleted"]],
                         ["ZCL_A", "ZPROG_B"])
        self.assertEqual(result.data["remaining"], [])
        self.assertTrue(result.meta["verified"])

    def test_unknown_object_is_rejected_before_put(self):
        with self._router(REQUEST_XML):
            result = handlers.remove_transport_objects(
                "DEVK900001", ["R3TR:CLAS:ZCL_MISSING"])
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.BAD_REQUEST)
        self.assertNotIn("PUT", [c["method"] for c in self.calls])
        self.assertIn("ZCL_MISSING", result.text)
        self.assertIn("task number", result.text)

    def test_dry_run_only_validates_and_previews(self):
        with self._router(REQUEST_XML):
            result = handlers.remove_transport_objects(
                "DEVK900001", ["R3TR:CLAS:ZCL_A"], dry_run=True)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual([c["method"] for c in self.calls], ["GET"])
        self.assertTrue(result.meta["dry_run"])
        self.assertEqual(result.data["remove_objects"][0]["position"], "000001")

    def test_task_uses_request_wrapper_and_task_number(self):
        with self._router(TASK_XML, initial_xml=TASK_WITH_OBJECT):
            result = handlers.remove_transport_objects(
                "DEVK900002", ["R3TR:CLAS:ZCL_TASK"])
        self.assertFalse(result.is_error, result.text)
        put = self.calls[1]
        self.assertTrue(put["url"].endswith("/DEVK900002"))
        body = put["data"].decode()
        self.assertIn('tm:number="DEVK900002"', body)
        self.assertIn("<tm:request>", body)
        self.assertNotIn("<tm:task", body)

    def test_explicit_position_disambiguates_duplicate_entries(self):
        duplicate = REQUEST_WITH_OBJECTS.replace(
            'tm:name="ZCL_A"\n                   tm:position="000001"',
            'tm:name="ZCL_A"\n                   tm:position="000001"/>'
            '<tm:abap_object tm:pgmid="R3TR" tm:type="CLAS" tm:name="ZCL_A"'
            '\n                   tm:position="000003"')
        with self._router(REQUEST_XML, initial_xml=duplicate):
            ambiguous = handlers.remove_transport_objects(
                "DEVK900001", ["R3TR:CLAS:ZCL_A"])
            self.assertEqual(ambiguous.error_code, errors.BAD_REQUEST)
            self.assertNotIn("PUT", [c["method"] for c in self.calls])

            self.calls.clear()
            selected = handlers.remove_transport_objects(
                "DEVK900001", ["R3TR:CLAS:ZCL_A:000003"])
        self.assertFalse(selected.is_error, selected.text)
        self.assertIn('tm:position="000003"',
                      self.calls[1]["data"].decode())

    def test_partial_removal_reports_deleted_and_remaining(self):
        only_b = REQUEST_WITH_OBJECTS.replace(
            '''    <tm:abap_object tm:pgmid="R3TR" tm:type="CLAS" tm:name="ZCL_A"
                   tm:position="000001"/>
''', "")
        put_error = handlers.AdtHttpError(
            "HTTP 400: later entry failed", status=400)
        with self._router(only_b, put_error=put_error):
            result = handlers.remove_transport_objects(
                "DEVK900001", ["R3TR:CLAS:ZCL_A", "R3TR:PROG:ZPROG_B"])
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.WRITE_INCOMPLETE)
        self.assertEqual([o["name"] for o in result.data["deleted"]], ["ZCL_A"])
        self.assertEqual([o["name"] for o in result.data["remaining"]],
                         ["ZPROG_B"])

    def test_rejected_put_with_none_removed_keeps_sap_error_and_evidence(self):
        put_error = handlers.AdtHttpError(
            "HTTP 400: cannot remove", status=400)
        with self._router(REQUEST_WITH_OBJECTS, put_error=put_error):
            result = handlers.remove_transport_objects(
                "DEVK900001", ["R3TR:CLAS:ZCL_A"])
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.BAD_REQUEST)
        self.assertIn("cannot remove", result.text)
        self.assertEqual(result.data["deleted"], [])
        self.assertEqual(result.data["remaining"][0]["name"], "ZCL_A")


class DeleteTransportHandlerTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._base = patch.object(
            handlers, "_base", return_value="https://sap.example.invalid")
        self._base.start()
        self.addCleanup(self._base.stop)

    def _fake(self, url, method="GET", **kwargs):
        self.calls.append({"url": url, "method": method, **kwargs})
        if method == "DELETE":
            return FakeResponse("", status_code=200)
        gets = sum(1 for c in self.calls if c["method"] == "GET")
        if gets == 1:
            return FakeResponse(REQUEST_XML, headers={"ETag": '"etag-1"'})
        raise handlers.AdtHttpError(
            "HTTP 400: Request DEVK900001 does not exist in system",
            status=400)

    def test_delete_confirms_absence_by_readback(self):
        with patch.object(handlers, "make_adt_request", side_effect=self._fake):
            result = handlers.delete_transport("DEVK900001")
        self.assertFalse(result.is_error, result.text)
        self.assertEqual([c["method"] for c in self.calls],
                         ["GET", "DELETE", "GET"])
        self.assertEqual(result.data, {"trkorr": "DEVK900001", "deleted": True})
        self.assertTrue(result.meta["verified"])

    def test_delete_dry_run_does_not_delete(self):
        with patch.object(handlers, "make_adt_request", side_effect=self._fake):
            result = handlers.delete_transport("DEVK900001", dry_run=True)
        self.assertFalse(result.is_error, result.text)
        self.assertEqual([c["method"] for c in self.calls], ["GET"])
        self.assertTrue(result.meta["dry_run"])
        self.assertEqual(result.data["transport"]["trkorr"], "DEVK900001")

    def test_still_visible_after_delete_is_unverified_not_success(self):
        def fake(url, method="GET", **kwargs):
            self.calls.append(method)
            if method == "DELETE":
                return FakeResponse("")
            return FakeResponse(REQUEST_XML)

        with patch.object(handlers, "make_adt_request", side_effect=fake):
            result = handlers.delete_transport("DEVK900001")
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_code, errors.WRITE_INCOMPLETE)
        self.assertIn("still exists", result.text)


class TransportMutationCliTests(unittest.TestCase):
    def setUp(self):
        self.cli, _ = load_cli_module()
        self.handlers = sys.modules["sap_adt.adt.handlers"]

        class Cfg:
            profile_name = "dev"
            username = "DEVELOPER"
            environment = "dev"
            environment_source = "inferred"
            from_environment = False
            allow_transport = True
            transport_source = "profile"
            is_production = False
            env_transport_requested = False

            def base_url(self):
                return "https://sap-dev.example.com:8000"

        self.cfg = Cfg()
        self.success = self.handlers.AdtResult(
            kind="records",
            data={"transport": {"trkorr": "DEVK900001", "status": "D"}},
            meta={"verified": True},
        )

    def _invoke(self, args, handler_name="update_transport", result=None):
        with patch.object(self.cli, "load_config", return_value=self.cfg), \
                patch.object(self.handlers, handler_name,
                             return_value=result or self.success) as mocked:
            run = CliRunner().invoke(
                self.cli.cli, ["-f", "json", *args])
        return run, mocked

    def _error_code(self, output):
        payload = json.loads(output[output.find("{"):])
        return payload["error"]["code"]

    def test_update_command_passes_options_and_yes(self):
        run, mocked = self._invoke([
            "update-transport", "DEVK900001", "--owner", "NEWOWNER", "--yes"])
        self.assertEqual(run.exit_code, 0, run.output)
        mocked.assert_called_once_with(
            "DEVK900001", description=None, long_description=None,
            owner="NEWOWNER", target=None, cts_project=None, dry_run=False)

    def test_long_description_file_is_read_as_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "long.txt"
            path.write_text("first\nsecond\n", encoding="utf-8")
            run, mocked = self._invoke([
                "update-transport", "DEVK900001",
                "--long-description-file", str(path), "--yes"])
        self.assertEqual(run.exit_code, 0, run.output)
        self.assertEqual(mocked.call_args.kwargs["long_description"],
                         "first\nsecond\n")

    def test_delete_command_passes_dry_run(self):
        self.success.kind = "scalar"
        self.success.data = {"trkorr": "DEVK900001", "deleted": True}
        run, mocked = self._invoke([
            "delete-transport", "DEVK900001", "--dry-run"],
            handler_name="delete_transport")
        self.assertEqual(run.exit_code, 0, run.output)
        mocked.assert_called_once_with("DEVK900001", dry_run=True)

    def test_yes_does_not_bypass_transport_permission(self):
        self.cfg.allow_transport = False
        run, mocked = self._invoke([
            "delete-transport", "DEVK900001", "--yes"],
            handler_name="delete_transport")
        self.assertEqual(run.exit_code, 3, run.output)
        self.assertEqual(self._error_code(run.output), errors.TRANSPORT_DISABLED)
        mocked.assert_not_called()

    def test_noninteractive_update_requires_fresh_confirmation(self):
        run, mocked = self._invoke([
            "update-transport", "DEVK900001", "--description", "New"])
        self.assertEqual(run.exit_code, 3, run.output)
        self.assertEqual(self._error_code(run.output), errors.CONFIRM_REQUIRED)
        mocked.assert_not_called()

    def test_remove_object_command_passes_repeated_specs(self):
        run, mocked = self._invoke([
            "remove-tr-object", "DEVK900001",
            "--object", "R3TR:CLAS:ZCL_A",
            "--object", "R3TR:PROG:ZPROG_B:000002", "--yes"],
            handler_name="remove_transport_objects")
        self.assertEqual(run.exit_code, 0, run.output)
        mocked.assert_called_once_with(
            "DEVK900001",
            ["R3TR:CLAS:ZCL_A", "R3TR:PROG:ZPROG_B:000002"],
            dry_run=False)

    def test_remove_object_dry_run_skips_confirmation(self):
        run, mocked = self._invoke([
            "remove-tr-object", "DEVK900001",
            "--object", "R3TR:CLAS:ZCL_A", "--dry-run"],
            handler_name="remove_transport_objects")
        self.assertEqual(run.exit_code, 0, run.output)
        mocked.assert_called_once_with(
            "DEVK900001", ["R3TR:CLAS:ZCL_A"], dry_run=True)

    def test_partial_removal_error_envelope_includes_lists(self):
        result = self.handlers.AdtResult(
            text="partial removal", is_error=True,
            error_code=errors.WRITE_INCOMPLETE,
            data={"trkorr": "DEVK900001",
                  "deleted": [{"name": "ZCL_A"}],
                  "remaining": [{"name": "ZPROG_B"}]})
        run, _ = self._invoke([
            "remove-tr-object", "DEVK900001",
            "--object", "R3TR:CLAS:ZCL_A", "--yes"],
            handler_name="remove_transport_objects", result=result)
        self.assertEqual(run.exit_code, 3, run.output)
        payload = json.loads(run.output[run.output.find("{"):])
        self.assertEqual(payload["data"]["deleted"][0]["name"], "ZCL_A")
        self.assertEqual(payload["data"]["remaining"][0]["name"], "ZPROG_B")


if __name__ == "__main__":
    unittest.main()
