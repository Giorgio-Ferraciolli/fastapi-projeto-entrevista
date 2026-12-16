"""Executa o Alloy real em rede Docker interna, sem credenciais do projeto."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT.parent / "config.alloy"
name = "alloy-lab-" + uuid.uuid4().hex[:10]
sink, collector = name + "-sink", name + "-collector"
signals = ["cloud/v1/" + s for s in ("logs", "metrics", "traces")]


def docker(*args, timeout=60):
    return subprocess.check_output(["docker", *args], text=True, timeout=timeout).strip()


def call(path="/events"):
    code = 'import urllib.request; print(urllib.request.urlopen("http://localhost:8000' + path + '",timeout=12).read().decode())'
    return json.loads(docker("exec", sink, "python", "-c", code))


def seen(events, channel, code, marker=None):
    return [m for _, ch, status, m in events if ch == channel and status == code
            and (not marker or m == marker)]


def wait(predicate, limit=55):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        data = call()
        if predicate(data):
            return data
        time.sleep(1)
    raise RuntimeError("Tempo excedido: " + str(data[-15:]))


def all_otlp(data, code, marker):
    return all(seen(data, s, code, marker) for s in signals)


def run(drain=False):
    image = docker("inspect", "alloy", "--format", "{{.Image}}")
    python = docker("inspect", "api", "--format", "{{.Image}}")
    version = docker("exec", "alloy", "alloy", "--version").splitlines()[0]
    config_hash = hashlib.sha256(CONFIG.read_bytes()).hexdigest()
    print(name, version, flush=True)
    docker("network", "create", "--internal", name)
    try:
        docker("run", "-d", "--name", sink, "--network", name,
               "--network-alias", "api", "--network-alias", "loki", "--network-alias", "tempo",
               "--entrypoint", "python", python, "-c", (ROOT / "destination.py").read_text())
        docker("volume", "create", name)
        docker("run", "-d", "--name", collector, "--network", name, "--network-alias", "collector",
               "-v", f"{CONFIG}:/etc/alloy/config.alloy:ro", "-v", name + ":/var/lib/alloy/data",
               "-e", "GRAFANA_CLOUD_OTLP_ENDPOINT=http://api:9000",
               "-e", "GRAFANA_CLOUD_PROMETHEUS_URL=http://api:9000/write",
               *[arg for kind in ("OTLP", "PROMETHEUS") for key in ("USERNAME", "TOKEN")
                 for arg in ("-e", f"GRAFANA_CLOUD_{kind}_{key}=lab")],
               image, "run", "--storage.path=/var/lib/alloy/data",
               "--server.http.listen-addr=0.0.0.0:12345", "/etc/alloy/config.alloy")
        wait(lambda d: seen(d, "cloud/write", 200))
        call("/inject/probe_before")
        wait(lambda d: all_otlp(d, 200, "probe_before"))
        print("Base confirmada. HTTP 503 sem reinício", flush=True)
        call("/down")
        call("/inject/probe_retry")
        wait(lambda d: all(len(seen(d, s, 503, "probe_retry")) >= 2 for s in signals)
             and len(seen(d, "cloud/write", 503)) >= 2)
        call("/up")
        wait(lambda d: all_otlp(d, 200, "probe_retry") and
             set(seen(d, "cloud/write", 503)) <= set(seen(d, "cloud/write", 200)), 100)
        print("Retry confirmado. HTTP 503 com reinício", flush=True)
        first = len(call("/down"))
        call("/inject/probe_restart")
        # Uma tentativa em retry pode bloquear o próximo lote do mesmo shard.
        wait(lambda d: all_otlp(d, 503, "probe_restart")
             and len(seen(d[first:], "cloud/write", 503)) >= 2
             and len(seen(d[first:], "scrape", 200)) >= 2, 90)
        if drain:
            call("/up")
            wait(lambda d: all_otlp(d, 200, "probe_restart") and
                 set(seen(d, "scrape", 200)) <= set(seen(d, "cloud/write", 200)), 120)
            print("Fila drenada antes do reinício", flush=True)
        start = time.time()
        docker("restart", collector)
        end = time.time()
        print("Reiniciado em", round(end-start, 2), "s", flush=True)
        wait(lambda d: any(t > end and ch == "scrape" for t, ch, _, _ in d))
        if not drain:
            call("/up")
        call("/inject/probe_after")
        wait(lambda d: all_otlp(d, 200, "probe_after") and
             any(t > end and ch == "cloud/write" and code == 200 for t, ch, code, _ in d))
        time.sleep(65)
        events = call()
        logs = subprocess.run(["docker", "logs", collector], capture_output=True, text=True)
        replay = [line for line in (logs.stdout + logs.stderr).splitlines()
                  if any(word in line.lower() for word in ("replay", "wal segment", "flushing", "dropped"))]
        print(*replay[-10:], sep="\n")
        # Só cobrar scrapes com pelo menos 10 s para o envio em lote.
        scrapes = {m for t, ch, _, m in events if ch == "scrape" and t < time.time()-10}
        received = seen(events, "cloud/write", 200)
        missing = sorted(scrapes - set(received))
        duplicates = sorted({m for m in received if received.count(m) > 1})
        lost = {s: sorted(set(seen(events, s.replace("cloud/v1", "input"), 200))
                          - set(seen(events, s, 200))) for s in signals}
        report = dict(image=image, version=version, config_sha256=config_hash, drain=drain,
                      restart=[start, end], wal_log=replay, events=events, missing_scrapes=missing,
                      duplicate_scrapes=duplicates, missing_otlp=lost)
        output = ROOT / (name + ".json")
        output.write_text(json.dumps(report, indent=2) + "\n")
        print(output, missing, duplicates, lost)
        allowed = set() if drain else {"probe_restart"}
        if missing or any(set(m) - allowed for m in lost.values()):
            raise SystemExit("Perda fora da hipótese do ensaio")
    finally:
        for args in [("rm", "-f", collector, sink), ("volume", "rm", name), ("network", "rm", name)]:
            subprocess.run(["docker", *args], check=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--drain", action="store_true", help="Restaurar o destino e confirmar entrega antes de reiniciar")
    run(parser.parse_args().drain)
