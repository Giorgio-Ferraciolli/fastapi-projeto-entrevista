import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import alerting as app


class AlertTests(unittest.TestCase):
    def test_contract(self):
        expected = {
            "fastapi-api-down": ("== 0", "2m", "critical", "NoData"),
            "fastapi-http-5xx": ("> 5", "5m", "warning", "Ok"),
            "fastapi-latency-p95": ("> 0.5", "5m", "warning", "Ok"),
            "fastapi-fds-usage": ("> 80", "5m", "warning", "NoData"),
        }
        for rule in app.DEFS:
            s = rule["spec"]
            threshold, period, severity, missing = expected.pop(rule["metadata"]["name"])
            self.assertEqual(s["expressions"]["B"]["model"]["expression"], "$A " + threshold)
            self.assertEqual(s["for"], period)
            self.assertEqual(s["noDataState"], missing)
            self.assertEqual(s["trigger"]["interval"], "1m")
            self.assertEqual(s["labels"], dict(service="api-servidores", environment="local",
                                               severity=severity, team="observability", managed_by="codex"))
            query = s["expressions"]["A"]["model"]["expr"]
            self.assertIn('service_name="api-servidores"', query)
            self.assertIn('job="fastapi"', query)
            if "api_request" in query:
                self.assertIn('route!~"unmatched|/teste-.*"', query)
            if "api_requests_total" in query:
                self.assertIn(">= 10)", query)
                self.assertIn(">= 2)", query)
            self.assertNotIn("notificationSettings", s)
        self.assertFalse(expected)

    def test_notification_plan(self):
        self.assertRegex(app.CONTACT["spec"]["integrations"][0]["settings"]["addresses"],
                         r"^[^@\s]+@[^@\s]+[.][^@\s]+$")
        self.assertEqual(app.ROUTE["receiver"], app.CONTACT["spec"]["title"])
        self.assertEqual(app.ROUTE["type"], "SimplifiedRouting")
        for rule in app.desired(True):
            self.assertEqual(rule["spec"]["notificationSettings"], app.ROUTE)

    @patch.object(app, "api")
    def test_idempotent(self, api):
        for rule in app.DEFS:
            remote = copy.deepcopy(rule)
            remote["spec"]["for"] += "0s"
            remote["spec"]["expressions"]["A"]["model"]["intervalMs"] = 1000
            api.return_value = remote
            app.sync(app.RULES, rule, "apply")
        self.assertEqual(api.call_count, 4)

    @patch.object(app, "api")
    def test_refuse_foreign(self, api):
        remote = copy.deepcopy(app.DEFS[0])
        remote["spec"]["labels"]["managed_by"] = "other"
        api.return_value = remote
        with self.assertRaises(ValueError):
            app.sync(app.RULES, app.DEFS[0], "rollback")
        self.assertEqual(api.call_count, 1)

    @patch.object(app, "api", return_value=None)
    def test_dry_run(self, api):
        app.sync(app.RULES, app.DEFS[0], "apply", True)
        api.assert_called_once()

    @patch.object(app, "api")
    def test_read_only_detects_drift(self, api):
        remote = copy.deepcopy(app.DEFS[0])
        remote["spec"]["for"] = "10m"
        api.return_value = remote
        with self.assertRaises(ValueError):
            app.sync(app.RULES, app.DEFS[0], "validate")
        api.assert_called_once()

    @patch.object(app, "guard")
    @patch.object(app, "manage")
    @patch.object(app.time, "sleep")
    @patch.object(app, "api")
    def test_lifecycle_cleanup(self, api, sleep, manage, guard):
        states = iter(["inactive", "pending", "firing", "inactive"])
        created = {}

        def simulate(path, method="GET", body=None, missing=False):
            if method == "POST":
                created.update(body)
                return created
            uid = created["metadata"]["name"]
            if path.endswith("/rules"):
                rule = {"uid": uid, "health": "ok", "state": next(states)}
                return {"data": {"groups": [{"rules": [rule]}]}}
            if "history?" in path:
                rows = [{"ruleUID": uid, "current": value}
                        for value in ["Pending", "Alerting", "Normal"]]
                return {"data": {"values": [[], rows]}}
            return created

        api.side_effect = simulate
        app.lifecycle(False)
        api.assert_called_with(app.RULES + "/" + created["metadata"]["name"], "DELETE")
        self.assertNotIn("notificationSettings", created["spec"])

    @patch.object(app, "api")
    def test_email_history(self, api):
        row = dict(ruleUIDs=["test"], integration="email", receiver=app.ROUTE["receiver"],
                   outcome="success", status="firing")
        api.return_value = {"entries": [row, dict(row, status="resolved", outcome="failure"),
                                        dict(row, status="resolved", ruleUIDs=["other"])]}
        self.assertEqual(app.email_history("test", 1), {"firing"})
