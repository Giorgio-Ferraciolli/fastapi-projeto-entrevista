"""Ensaio do plano de alertas sem cliente HTTP, tokens ou envio de e-mails."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import alerting as app


class RollbackTest(unittest.TestCase):
    def setUp(self):
        self.contact = app.NOTIFY + "receivers/" + app.CID
        self.paths = [app.RULES + "/" + d["metadata"]["name"] for d in app.DEFS]
        self.store = {app.GLOBAL: {"receiver": "empty"}, "/other": {"protected": True}}
        self.writes = []
        self.extra = 0
        self.shared = 0
        api = patch.object(app, "api", self.fake)
        api.start()
        self.addCleanup(api.stop)
        app.manage("apply")
        self.writes.clear()

    def fake(self, path, method="GET", body=None, missing=False):
        if method == "GET":
            if path.startswith("/api/datasources/proxy/"):
                return {"status": "success", "data": {"result": []}}
            if path == "/api/prometheus/grafana/api/v1/rules":
                return {"data": {"groups": [{"rules": [
                    {"uid": self.store[p]["metadata"]["name"], "health": "ok", "state": "inactive"}
                    for p in self.paths]}]}}
            if path == app.FOLDER_PATH + "/counts":
                return {"alertrules": sum(p in self.store for p in self.paths), "dashboards": self.extra}
            if path == self.contact and path in self.store:
                receiver = copy.deepcopy(self.store[path])
                receiver["metadata"]["annotations"].update({
                    "grafana.com/inUse/routes": str(self.shared),
                    "grafana.com/inUse/rules": str(sum(p in self.store for p in self.paths))})
                return receiver
            if missing and path not in self.store:
                return None
            return copy.deepcopy(self.store[path])
        if method == "POST":
            path += "/" + (body["uid"] if path == "/api/folders" else body["metadata"]["name"])
            self.assertNotIn(path, self.store)
        self.writes.append((method, path))
        if method == "DELETE":
            self.store.pop(path)
        else:
            self.assertIn(method, ("POST", "PUT"))
            self.store[path] = copy.deepcopy(body)
            if "metadata" in body:
                self.store[path]["metadata"]["resourceVersion"] = "1"

    def test_remove_repeat_restore(self):
        baseline = copy.deepcopy(self.store)
        app.manage("rollback", dry=True)
        self.assertEqual(self.writes, [])
        app.manage("rollback")
        self.assertEqual(self.writes, [("DELETE", p) for p in
                         [*reversed(self.paths), self.contact, app.FOLDER_PATH]])
        self.assertEqual(set(self.store), {app.GLOBAL, "/other"})
        self.writes.clear()
        app.manage("rollback")
        self.assertEqual(self.writes, [])
        app.manage("apply")
        app.manage("validate")
        self.assertEqual(self.store, baseline)

    def test_abort_before_first_delete(self):
        self.store[self.paths[0]]["spec"]["labels"]["managed_by"] = "third-party"
        with self.assertRaises(ValueError):
            app.manage("rollback")
        self.assertEqual(self.writes, [])

    def test_preserve_nonempty_folder(self):
        self.extra = 1
        app.manage("rollback")
        self.assertIn(app.FOLDER_PATH, self.store)

    def test_shared_contact(self):
        self.shared = 1
        with self.assertRaises(ValueError):
            app.manage("rollback")
        self.assertEqual(self.writes, [])

    def test_revert_threshold_in_place(self):
        previous = copy.deepcopy(self.store)
        self.store[self.paths[0]]["spec"]["expressions"]["B"]["model"]["expression"] = "$A > 99"
        app.manage("apply", dry=True)
        self.assertEqual(self.writes, [])
        app.manage("apply")
        app.manage("validate")
        self.assertEqual(self.writes, [("PUT", self.paths[0])])
        self.assertEqual(self.store, previous)
