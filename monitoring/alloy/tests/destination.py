"""Destino HTTP do laboratório. Só processa telemetria sintética."""
import gzip
import json
import re
import struct
from google.protobuf.internal.decoder import _DecodeVarint
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen, Request

from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

events = []
blocked = False
counter = 0
lock = threading.Lock()


def unsnappy(data):
    # Bloco Snappy raw do Prometheus remote_write, sem framing.
    i = 0
    while data[i] & 128:
        i += 1
    i += 1
    out = bytearray()
    while i < len(data):
        tag = data[i]
        i += 1
        kind, n = tag & 3, tag >> 2
        if not kind:
            if n >= 60:
                size = n - 59
                n = int.from_bytes(data[i:i+size], "little")
                i += size
            out.extend(data[i:i+n+1])
            i += n + 1
        else:
            size = (1, 2, 4)[kind-1]
            offset = int.from_bytes(data[i:i+size], "little")
            i += size
            if kind == 1:
                offset += (tag & 224) << 3
                n = 4 + (n & 7)
            else:
                n += 1
            for _ in range(n):
                out.append(out[-offset])
    return bytes(out)


def fields(data):
    i = 0
    while i < len(data):
        tag, i = _DecodeVarint(data, i)
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, i = _DecodeVarint(data, i)
        else:
            if wire == 2:
                size, i = _DecodeVarint(data, i)
            else:
                size = {1: 8, 5: 4}[wire]
            value = data[i:i+size]
            i += size
        yield number, value


def samples(data):
    # WriteRequest v1 -> TimeSeries -> Sample.value. Ignora stale NaN.
    for key, series in fields(data):
        if key != 1:
            continue
        parts = list(fields(series))
        if not any(dict(fields(label)) == {1: b"__name__", 2: b"probe_sequence"}
                   for k, label in parts if k == 1):
            continue
        for k, sample in parts:
            if k == 2:
                value, = struct.unpack("<d", dict(fields(sample))[1])
                if value.is_integer():
                    yield f"probe_rw_{int(value):04}"


def inject(marker):
    now = time.time_ns()
    logs = ExportLogsServiceRequest()
    log = logs.resource_logs.add().scope_logs.add().log_records.add()
    log.body.string_value = marker
    log.time_unix_nano = now
    traces = ExportTraceServiceRequest()
    span = traces.resource_spans.add().scope_spans.add().spans.add()
    span.name = marker
    span.trace_id = now.to_bytes(16, "big")
    span.span_id = now.to_bytes(8, "big")
    span.start_time_unix_nano, span.end_time_unix_nano = now-1000, now
    metrics = ExportMetricsServiceRequest()
    metric = metrics.resource_metrics.add().scope_metrics.add().metrics.add()
    metric.name = marker
    point = metric.gauge.data_points.add()
    point.time_unix_nano, point.as_int = now, 1
    for signal, payload in (("logs", logs), ("traces", traces), ("metrics", metrics)):
        req = Request("http://collector:4318/v1/" + signal, payload.SerializeToString(),
                      {"Content-Type": "application/x-protobuf"})
        with urlopen(req, timeout=5) as response:
            assert response.status == 200
        events.append([time.time(), "input/" + signal, 200, marker])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body=b"", mime="application/x-protobuf"):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global blocked, counter
        if self.path == "/metrics":
            with lock:
                counter += 1
                marker = f"probe_rw_{counter:04}"
                events.append([time.time(), "scrape", 200, marker])
            self.reply(200, f'probe_sequence {counter}\n'.encode(), "text/plain; version=0.0.4")
            return
        if self.path in ("/down", "/up"):
            blocked = self.path == "/down"
            events.append([time.time(), self.path, 200, ""])
        elif self.path.startswith("/inject/"):
            inject(self.path.split("/")[-1])
        self.reply(200, json.dumps(events).encode(), "application/json")

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        remote = self.path == "/write"
        if remote:
            data = unsnappy(data)
        elif self.headers.get("Content-Encoding") == "gzip":
            data = gzip.decompress(data)
        cloud = self.server.server_port == 9000
        status = 503 if cloud and blocked else 200
        channel = ("cloud" if cloud else "local") + self.path
        markers = samples(data) if remote else re.findall("probe_[a-z]+", data.decode("latin1"))
        for marker in markers:
            events.append([time.time(), channel, status, marker])
        self.reply(status)


for port in (4318, 3100, 9000):
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
