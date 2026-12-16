"""Ensaio local de ida e volta. Não opera nos serviços do projeto ativo."""
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OVERRIDE = HERE / "compose.local.yaml"
PROJECT = "otel-rollback-" + uuid.uuid4().hex[:10]

# Apenas recebe os dados sintéticos do laboratório. Não abre portas no host.
RECEIVER = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import gzip, json
received = []
class Sink(BaseHTTPRequestHandler):
    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Content-Encoding") == "gzip":
            data = gzip.decompress(data)
        received.append((self.path, data))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-protobuf")
        self.end_headers()
    def do_GET(self):
        trace = self.path[1:]
        # Um exemplar do histograma em /write também pode conter o trace_id.
        hits = {path for path, data in received if path.startswith("/v1/")
                and (trace.encode() in data or bytes.fromhex(trace) in data)}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(sorted(hits)).encode())
HTTPServer(("0.0.0.0", 9000), Sink).serve_forever()
"""

# O verificador roda dentro da rede interna, pela imagem Python da própria API.
PROBE = r"""
import json, re, sys, time
from urllib.parse import urlencode
from urllib.request import urlopen

def read(url, **params):
    with urlopen(url + ("?" + urlencode(params) if params else ""), timeout=6) as resp:
        return resp.read()

def wait(fn, limit=110):
    end = time.monotonic()+limit
    reason = "condição não satisfeita"
    while time.monotonic() < end:
        try:
            result = fn()
            if result:
                return result
        except (OSError, ValueError, KeyError, IndexError) as exc:
            reason = str(exc)
        time.sleep(2)
    raise TimeoutError(reason)

def prom(expr):
    return json.loads(read("http://prometheus:9090/api/v1/query",query=expr))["data"]["result"]

stage = sys.argv[1]
if stage != "direto":
    wait(lambda: read("http://alloy:12345/-/ready"))
wait(lambda: read("http://loki:3100/ready"))
wait(lambda: read("http://tempo:3200/ready"))
wait(lambda: read("http://api:8000/servidores"))
start = time.time()
with urlopen("http://api:8000/servidores", timeout=5) as res:
    trace = res.headers["X-Trace-ID"]
    rid = res.headers["X-Request-ID"]
    items = json.load(res)
    if res.status != 200 or not rid or not re.fullmatch("[0-9a-f]{32}",trace or ""):
        raise RuntimeError("Resposta sem correlação")
expected = [{"id":1,"hostname":"server01","ip":"192.168.1.10"},
            {"id":2,"hostname":"server02","ip":"192.168.1.11"}]
if items != expected or b"api_requests_total" not in read("http://api:8000/metrics"):
    raise RuntimeError("Cadastro de laboratório ou métricas divergentes")
wait(lambda: json.loads(read("http://loki:3100/loki/api/v1/query_range",
       query='{service_name="api-servidores"} |= "'+trace+'" |= "'+rid+'"',
       start=int((start-5)*1e9),end=time.time_ns()))["data"]["result"])
wait(lambda: b"api-servidores" in read("http://tempo:3200/api/traces/"+trace))
samples = []
def two_scrapes():
    data = prom('up{job="fastapi",instance="api:8000"}[1m]')
    if len(data) != 1:
        return False
    recent = data[0]["values"][-2:]
    samples[:] = [stamp for stamp, value in recent if stamp > start and value == "1"]
    return len(samples) == 2 and 14 <= samples[1] - samples[0] <= 16
wait(two_scrapes)
wait(lambda: prom('api_requests_total{job="fastapi",route="/servidores",status_code="200"} > 0'))
def hits():
    return json.loads(read("http://localhost:9000/"+trace))
paths = hits() if stage == "direto" else wait(lambda: hits() if len(hits()) >= 2 else None)
if paths != ([] if stage == "direto" else ["/v1/logs","/v1/traces"]):
    raise RuntimeError("Roteamento diferente do esperado: "+str(paths))
print(json.dumps(dict(stage=stage, http=200, initial_ids=[1,2], trace_id=trace,
    request_id=rid, local_loki=True, local_tempo=True, prom_up_timestamps=samples,
    prom_http_200=True, simulated_otlp_paths=paths)))
"""


def docker(*args, timeout=150):
    return subprocess.check_output(["docker", *args], text=True, timeout=timeout).strip()


def run(work):
    origin = ["compose", "--env-file", "/dev/null", "-p", PROJECT, "-f", str(ROOT/"docker-compose.yml")]
    services = json.loads(docker(*origin, "config", "--no-env-resolution", "--format", "json"))["services"]
    services.pop("grafana")
    if set(services) != {"api", "alloy", "loki", "tempo", "prometheus"}:
        raise RuntimeError("Revise a topologia antes de ensaiar")
    volumes = {}
    for name, svc in services.items():
        for key in ("container_name", "ports", "env_file", "build", "restart"):
            svc.pop(key, None)
        svc["image"] = docker("inspect", "--type", "container", name, "--format", "{{.Image}}")
        for mount in svc.get("volumes", []):
            if mount["type"] == "volume":
                volumes[mount["source"]] = {}
            elif mount["type"] != "bind" or not mount.get("read_only"):
                raise ValueError("Montagem não prevista")
    services["alloy"]["environment"] = {
        "GRAFANA_CLOUD_OTLP_ENDPOINT": "http://sink:9000",
        "GRAFANA_CLOUD_PROMETHEUS_URL": "http://sink:9000/write",
        **{f"GRAFANA_CLOUD_{signal}_{key}": "lab"
           for signal in ("PROMETHEUS", "OTLP") for key in ("USERNAME", "TOKEN")}}
    services["sink"] = dict(image=services["api"]["image"], entrypoint=["python", "-c", RECEIVER])
    base = work / "lab.json"
    base.write_text(json.dumps(dict(services=services, volumes=volumes,
                                    networks={"default": {"internal": True}})))
    cli = ["compose", "--env-file", "/dev/null", "-p", PROJECT, "-f", str(base)]
    switch = ["-f", str(OVERRIDE)]
    up = ["up", "-d", "--no-build", "--pull", "never"]
    api_only = [*up, "--no-deps", "--force-recreate", "api"]
    report = dict(project=PROJECT, started=datetime.now(timezone.utc).isoformat(),
                  images={k: v["image"] for k,v in services.items() if k != "sink"}, stages=[])
    def probe(stage):
        result = json.loads(docker(*cli, "exec", "-T", "sink", "python", "-c", PROBE, stage, timeout=300))
        print(stage, result, flush=True)
        report["stages"].append(result)
    print(PROJECT, flush=True)
    try:
        docker(*cli, *up)
        probe("alloy")
        docker(*cli, *switch, *api_only)
        docker(*cli, "stop", "alloy")
        if "alloy" in docker(*cli, "ps", "--status", "running", "--services").splitlines():
            raise RuntimeError("Alloy ainda ativo")
        probe("direto")
        docker(*cli, "start", "alloy")
        docker(*cli, *api_only)
        probe("restaurado")
    finally:
        docker(*cli, "down", "--volumes", "--timeout", "10")
    report["finished"] = datetime.now(timezone.utc).isoformat()
    path = HERE / (PROJECT + ".json")
    path.write_text(json.dumps(report, indent=2)+"\n")
    print(path)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        run(Path(temp))
