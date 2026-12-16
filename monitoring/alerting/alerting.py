"""Provisionamento da stack FastAPI. Por padrão, apenas consulta o Grafana."""
import argparse
import copy
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def local_config(name):
    path = ROOT / (name + ".json")
    return read(path if path.is_file() else name + ".example.json")


CONFIG = local_config("config")
FOLDER = CONFIG["folder"]
FOLDER_PATH = "/api/folders/" + FOLDER["uid"]
RULES = "/apis/rules.alerting.grafana.app/v1beta1/namespaces/" + CONFIG["namespace"] + "/alertrules"
NOTIFY = RULES.replace("/rules.", "/notifications.").removesuffix("alertrules")
DEFS = [read(p) for p in sorted((ROOT / "rules").glob("*.json"))]
for rule in DEFS:
    rule["spec"]["annotations"]["dashboard_url"] = CONFIG["url"] + rule["spec"]["annotations"]["dashboard_url"]
CONTACT = local_config("notifications/contact-point")
ROUTE = read("notifications/routing.json")
CID = CONTACT["metadata"]["name"]
GLOBAL = "/api/v1/provisioning/policies"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def api(path, method="GET", body=None, missing=False):
    if not re.fullmatch(r"https://[a-z0-9-]+[.]grafana[.]net", CONFIG["url"]):
        raise ValueError("Confira a URL HTTPS da stack Grafana Cloud.")
    if CONFIG["namespace"] == "stacks-0000000" or CONFIG["url"] == "https://sua-stack.grafana.net":
        raise ValueError("Configure config.json antes de acessar o Grafana.")
    if CONTACT["spec"]["integrations"][0]["settings"]["addresses"] == "alertas@example.org":
        raise ValueError("Configure notifications/contact-point.json.")
    token = os.environ["GRAFANA_TOKEN"]
    request = Request(CONFIG["url"] + path, method=method,
                      data=json.dumps(body).encode() if body else None,
                      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            return json.loads(response.read() or b"{}")
    except HTTPError as error:
        if missing and error.code == 404:
            return None
        raise RuntimeError(f"{method} {path.split('?')[0]} HTTP {error.code}") from error


def canonical(spec):
    result = copy.deepcopy(spec)
    if "expressions" in result:
        for item in result["expressions"].values():
            for key in ("intervalMs", "maxDataPoints"):
                item["model"].pop(key, None)
        values = [result, result["trigger"], result["expressions"]["A"]["relativeTimeRange"]]
        for obj in values:
            for key in ("for", "interval", "from", "to"):
                if key in obj:
                    obj[key] = re.sub(r"(?<=m)0s$", "", obj[key])
    for item in result.get("integrations", []):
        item.pop("uid", None)
        item.setdefault("disableResolveMessage", False)
    return result


def desired(notifications=False):
    rules = copy.deepcopy(DEFS)
    if notifications:
        for rule in rules:
            rule["spec"]["notificationSettings"] = copy.deepcopy(ROUTE)
    return rules


def check_owner(current, target):
    meta = current["metadata"]
    if meta["name"] != target["metadata"]["name"]:
        raise ValueError("Identificador divergente")
    if target["kind"] == "AlertRule":
        labels = current["spec"]["labels"]
        if (meta["annotations"]["grafana.app/folder"] != FOLDER["uid"]
                or labels.get("managed_by") != "codex" or labels.get("service") != "api-servidores"):
            raise ValueError("Regra de outro proprietário")
    elif canonical(current["spec"]) != canonical(target["spec"]):
        raise ValueError("Recurso de notificação divergente. Alteração recusada.")


def sync(base, target, action, dry=False):
    path = base + "/" + target["metadata"]["name"]
    current = api(path, missing=True)
    if current:
        check_owner(current, target)
    if action == "rollback":
        if current:
            print("DELETE", path)
            if not dry:
                api(path, "DELETE")
        return
    if current and canonical(current["spec"]) == canonical(target["spec"]):
        print("OK", path)
        return
    if action == "validate":
        raise ValueError("Ausente ou divergente " + path)
    data = copy.deepcopy(target)
    if current:
        if current["spec"].get("notificationSettings") and not target["spec"].get("notificationSettings"):
            raise ValueError("Recusada remoção implícita do roteamento")
        data["metadata"]["resourceVersion"] = current["metadata"]["resourceVersion"]
    method = "PUT" if current else "POST"
    print(method, path)
    if not dry:
        api(path if current else base, method, data)


def query(rule):
    expr = rule["spec"]["expressions"]["A"]["model"]["expr"]
    result = api("/api/datasources/proxy/uid/grafanacloud-prom/api/v1/query?" +
                 urlencode({"query": expr}))
    if result["status"] != "success":
        raise ValueError("PromQL rejeitada")
    print(rule["metadata"]["name"], "séries", len(result["data"]["result"]))


def guard():
    policy = api(GLOBAL)
    if policy.get("receiver") != "empty" or policy.get("routes"):
        raise ValueError("Roteamento padrão mudou. Revise antes de operar sem notificações.")
    receiver = api(NOTIFY + "receivers")
    if not any(x["spec"]["title"] == "empty" and not x["spec"].get("integrations")
               for x in receiver["items"]):
        raise ValueError("Receiver padrão não está vazio")


def check_health():
    groups = api("/api/prometheus/grafana/api/v1/rules")["data"]["groups"]
    live = {r["uid"]: r for g in groups for r in g["rules"] if "uid" in r}
    for definition in DEFS:
        uid = definition["metadata"]["name"]
        rule = live.get(uid, {})
        if rule.get("health") != "ok" or rule.get("isPaused", False):
            raise ValueError(f"{uid} sem avaliação saudável. Confira o estado após um intervalo.")
        print(uid, rule["state"])


def rollback_plan(resources, folder):
    """Verifica o conjunto inteiro antes de autorizar a primeira exclusão."""
    present = []
    receiver = None
    linked = 0
    for base, target in reversed(resources):
        path = base + "/" + target["metadata"]["name"]
        current = api(path, missing=True)
        if current is None:
            continue
        check_owner(current, target)
        if target["kind"] == "AlertRule":
            settings = current["spec"].get("notificationSettings") or {}
            if settings.get("receiver") == CONTACT["spec"]["title"]:
                linked += 1
        else:
            receiver = current
        present.append((base, target))
    if receiver:
        refs = receiver["metadata"].get("annotations", {})
        if (int(refs.get("grafana.com/inUse/routes", -1)) != 0
                or int(refs.get("grafana.com/inUse/rules", -1)) != linked):
            raise ValueError("Contato compartilhado ou referências não verificadas. Rollback interrompido.")
    counts = api(FOLDER_PATH + "/counts") if folder else {}
    owned = sum(target["kind"] == "AlertRule" for _, target in present)
    empty_after = counts.get("alertrules") == owned and not any(
        value for key, value in counts.items() if key != "alertrules")
    return present, empty_after


def manage(action, notifications=True, dry=False):
    if len(DEFS) != 4 or len({r["metadata"]["name"] for r in DEFS}) != 4:
        raise ValueError("Esperadas quatro definições únicas")
    folder = api(FOLDER_PATH, missing=True)
    if folder and folder["title"] != FOLDER["title"]:
        raise ValueError("Colisão de pasta")
    if action != "rollback":
        if not notifications:
            guard()
        for rule in DEFS:
            query(rule)
        if not folder:
            if action == "validate":
                raise ValueError("Pasta ausente")
            print("POST", FOLDER_PATH)
            if not dry:
                api("/api/folders", "POST", FOLDER)
    resources = []
    if notifications:
        resources.append((NOTIFY + "receivers", CONTACT))
    resources.extend((RULES, r) for r in desired(notifications))
    if action == "rollback":
        resources, empty_after = rollback_plan(resources, folder)
    for base, target in resources:
        sync(base, target, action, dry)
    if action == "validate":
        check_health()
    if action == "rollback" and empty_after:
        counts = None if dry else api(FOLDER_PATH + "/counts")
        if dry or (counts and not any(counts.values())):
            print("DELETE", FOLDER_PATH)
            if not dry:
                api(FOLDER_PATH, "DELETE")



def email_history(uid, stamp):
    path = ("/apis/historian.alerting.grafana.app/v0alpha1/namespaces/"
            + CONFIG["namespace"] + "/notification/query")
    result = api(path, "POST", {
        "from": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stamp)),
        "to": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "receiver": ROUTE["receiver"], "limit": 100,
    })
    return {entry["status"] for entry in result.get("entries") or []
            if uid in entry.get("ruleUIDs", []) and entry["integration"] == "email"
            and entry["receiver"] == ROUTE["receiver"] and entry["outcome"] == "success"}


def lifecycle(notifications):
    manage("validate")
    if not notifications:
        guard()
    stamp = int(time.time())
    uid = f"fastapi-test-{stamp}"
    test = desired(notifications)[0]
    test["metadata"]["name"] = uid
    spec = test["spec"]
    spec.update(title=f"FastAPI teste {stamp}", trigger={"interval": "30s"},
                noDataState="Ok", **{"for": "1m"})
    if notifications:
        spec["notificationSettings"].update(groupInterval="30s", groupWait="10s")
    spec["labels"].update(test_id=str(stamp), severity="warning")
    spec["annotations"].update(summary=spec["title"], description="Teste temporário de transições. A API não foi interrompida.")
    expr = f"vector((time() >= bool {stamp+90}) * (time() < bool {stamp+255}))"
    spec["expressions"]["A"]["model"]["expr"] = expr
    spec["expressions"]["B"]["model"]["expression"] = "$A > 0"
    expected = ["inactive", "pending", "firing", "inactive"]
    seen = []
    api(RULES, "POST", test)
    print("Criada", uid, flush=True)
    try:
        deadline = time.monotonic() + 420
        while time.monotonic() < deadline:
            groups = api("/api/prometheus/grafana/api/v1/rules")["data"]["groups"]
            for rule in (r for g in groups for r in g["rules"] if r.get("uid") == uid):
                if rule["health"] == "error":
                    raise ValueError("Erro de avaliação")
                if seen != expected and rule["health"] == "ok" and rule["state"] == expected[len(seen)]:
                    seen.append(rule["state"])
                    print(time.strftime("%FT%TZ", time.gmtime()), seen, flush=True)
                    if notifications and rule["state"] == "firing":
                        print("Disparo solicitado. Aceite do envio e recebimento não confirmados.")
            if seen == expected:
                history = api("/api/v1/rules/history?" + urlencode({"ruleUID": uid, "from": stamp, "to": int(time.time())}))
                entries = history["data"]["values"][1]
                events = [row["current"] for row in entries if row.get("ruleUID") == uid]
                print("Histórico", events)
                if {"Pending", "Alerting", "Normal"}.issubset(events):
                    if not notifications:
                        return
                    sent = email_history(uid, stamp)
                    print("Envios com sucesso no Grafana", sorted(sent), "Recebimento não confirmado.")
                    if {"firing", "resolved"}.issubset(sent):
                        return
            time.sleep(10)
        raise TimeoutError("Transições ou histórico incompletos")
    finally:
        current = api(RULES + "/" + uid, missing=True)
        if current and current["spec"]["labels"].get("test_id") == str(stamp):
            sync(RULES, test, "rollback")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["apply", "validate", "rollback", "lifecycle", "test-email"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--notifications", action="store_true")
    args = parser.parse_args()
    if args.action in ("lifecycle", "test-email"):
        if args.dry_run or (args.action == "test-email" and not args.notifications):
            parser.error("Teste real. Para testar e-mail informe --notifications.")
        lifecycle(args.notifications)
    else:
        manage(args.action, True, args.dry_run)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
