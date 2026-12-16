"""Resume o que o destino observou, sem precisar de Docker ou rede."""
from collections import Counter
import json
from pathlib import Path
import sys


def summarize(path):
    report = json.loads(Path(path).read_text())
    events = report["events"]
    start, end = report["restart"]
    print(path, "reinício (s)", round(end-start, 2))
    for down, up in zip([t for t, ch, *_ in events if ch == "/down"],
                        [t for t, ch, *_ in events if ch == "/up"]):
        print("Indisponibilidade (s)", round(up-down, 2))
        for ch in ["cloud/write", "cloud/v1/logs", "cloud/v1/metrics", "cloud/v1/traces"]:
            source = "scrape" if ch == "cloud/write" else ch.replace("cloud/v1", "input")
            markers = {m for t, c, status, m in events if down <= t <= up and c == source}
            # Inclui o lote anterior que ainda aguardava envio ao começar a falha.
            attempts = [m for t, c, status, m in events if c == ch and status == 503 and down <= t <= up]
            markers.update(attempts)
            ok = [(t, m) for t, c, status, m in events if c == ch and status == 200 and m in markers]
            print(ch, "503", len(attempts), "recebidos", len(set(m for _, m in ok)), "/", len(markers),
                  "último aceite após retorno (s)", round(max(t for t, _ in ok)-up, 2) if ok else "-")
    for ch in sorted({c for _, c, *_ in events if c.startswith(("local/", "cloud/"))}):
        good = Counter(m for _, c, status, m in events if c == ch and status == 200)
        print(ch, "aceites", dict(good))
    times = [t for t, c, *_ in events if c == "scrape"]
    print("Maior intervalo de coleta (s)", round(max(b-a for a, b in zip(times, times[1:])), 2))
    print("Ausentes", report["missing_scrapes"], report["missing_otlp"])


if __name__ == "__main__":
    for filename in sys.argv[1:]:
        summarize(filename)
