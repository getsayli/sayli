"""Agent mode only: passes model calls to the real API, on the host side.

The sandbox holds a fake model key. The real one is added here, so no process a
skill can reach ever has it. Only /v1/messages is passed on, up to a call limit.
"""
import http.client, http.server, os, socketserver, urllib.parse

DROP = {"host", "connection", "content-length", "transfer-encoding", "x-api-key", "authorization", "accept-encoding"}


class Relay(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, path, upstream, key, max_calls):
        self.upstream, self.key, self.max_calls, self.calls = urllib.parse.urlsplit(upstream), key, max_calls, 0
        super().__init__(path, Handler)
        os.chmod(path, 0o600)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def address_string(self):
        return "sandbox"

    def log_message(self, *a):
        pass

    def do_POST(self):
        s = self.server
        path = self.path.split("?")[0]
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        if path not in ("/v1/messages", "/v1/messages/count_tokens"):
            return self.fail(404, "not relayed")
        s.calls += 1
        if s.calls > s.max_calls:
            return self.fail(400, "SAYLI model call limit reached")
        cls = http.client.HTTPSConnection if s.upstream.scheme == "https" else http.client.HTTPConnection
        c = cls(s.upstream.hostname, s.upstream.port, timeout=300)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in DROP}
        headers["x-api-key"] = s.key
        try:
            c.request("POST", self.path, body, headers)
            r = c.getresponse()
        except OSError:
            return self.fail(502, "model API unreachable")
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("connection", "transfer-encoding", "content-length"):
                self.send_header(k, v)
        self.end_headers()
        while True:
            part = r.read1(65536)
            if not part:
                return
            self.wfile.write(part)
            self.wfile.flush()

    def fail(self, code, text):
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"type":"error","error":{"type":"invalid_request_error","message":"%s"}}' % text.encode())
