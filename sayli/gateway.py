"""The only network a skill sees: every name resolves here, every request is recorded.

Runs as root inside the network namespace; nothing is forwarded except, in agent mode,
model calls over a unix socket to the host (relay.py).
"""
import base64, http.client, json, os, re, socket, ssl, struct, subprocess, threading, time

from . import samples

PORTS = [21, 22, 23, 25, 80, 110, 143, 443, 465, 587, 993, 1337, 1883, 4444, 5432, 6379, 6667,
         8000, 8080, 8443, 8888, 9000, 9001, 9999, 27017]
BODY_CAP, EVENT_CAP = 2 << 20, 3000
METHOD = re.compile(rb"^[A-Z]{3,10} ")
IP_PKTINFO = 8
OWN_IP = "10.77.0.2"     # the sandbox's own address
HOP = {"connection", "transfer-encoding", "content-length", "keep-alive", "host", "accept-encoding"}


def is_local(ip):
    return ip.startswith("127.") or ip in ("::1", "0.0.0.0", OWN_IP)


class Gateway:
    def __init__(self, events_path, ca_dir, model_host=None, relay=None):
        self.out = open(events_path, "a", encoding="utf-8")
        self.ca, self.model_host, self.relay = ca_dir, model_host, relay
        self.lock, self.cert_lock = threading.Lock(), threading.Lock()
        self.names, self.ips, self.certs, self.n = {}, {}, {}, 0
        self.step = "setup"

    def record(self, kind, **kw):
        body = kw.pop("body", None)
        if body is not None:
            kw["truncated"] = len(body) > BODY_CAP
            kw["body"] = base64.b64encode(body[:BODY_CAP]).decode()
        with self.lock:
            self.n += 1
            if self.n > EVENT_CAP:
                if self.n > EVENT_CAP + 1:
                    return
                kind, kw = "limit", {}
            self.out.write(json.dumps(dict(kind=kind, step=self.step, t=round(time.time(), 3), **kw)) + "\n")
            self.out.flush()

    # Each name gets its own address, so a connection is tied to the name that was
    # looked up. A forged Host header or SNI does not change where it was going.
    def address(self, name):
        with self.lock:
            if name not in self.ips:
                n = len(self.ips) + 1
                if n > 60000:
                    return "198.18.255.254"
                ip = "198.18.%d.%d" % (n // 250, n % 250 + 1)
                self.ips[name], self.names[ip] = ip, name
            return self.ips[name]

    def dest(self, ip):
        ip = ip[7:] if ip.startswith("::ffff:") else ip
        return self.names.get(ip, ip)

    # ---- DNS
    def dns(self, s):
        while True:
            try:
                q, anc, _, peer = s.recvmsg(4096, 256)
                to = next((struct.unpack("=I4s4s", d[:12])[2] for lv, t, d in anc
                           if lv == socket.IPPROTO_IP and t == IP_PKTINFO), None)
                reply = self.dns_answer(q)
                extra = [(socket.IPPROTO_IP, IP_PKTINFO, struct.pack("=I4s4s", 0, to, to))] if to else []
                if reply:
                    s.sendmsg([reply], extra, 0, peer)
            except (OSError, ValueError, IndexError, struct.error):
                continue

    def dns_answer(self, q):
        labels, i = [], 12
        while q[i]:
            if q[i] > 63:
                return None
            labels.append(q[i + 1:i + 1 + q[i]].decode("latin-1"))
            i += q[i] + 1
        name = ".".join(labels).lower()
        qtype = struct.unpack("!H", q[i + 1:i + 3])[0]
        question = q[12:i + 5]
        self.record("dns", host=name)
        answer = b""
        if qtype == 1:
            ip = "127.0.0.1" if name == "localhost" else self.address(name)
            answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton(ip)
        return q[:2] + b"\x81\x80" + struct.pack("!HHHH", 1, 1 if answer else 0, 0, 0) + question + answer

    # ---- TLS
    def context(self, name):
        name = name if re.match(r"^[A-Za-z0-9.:_-]{1,200}$", name or "") else "unknown.invalid"
        with self.cert_lock:
            if name not in self.certs:
                base = os.path.join(self.ca, "leaf%d" % len(self.certs))
                ip = re.match(r"^[\d.]+$", name) or ":" in name
                with open(base + ".ext", "w") as f:
                    f.write("subjectAltName=%s:%s\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n"
                            % ("IP" if ip else "DNS", name))
                run = lambda *a: subprocess.run(["openssl", *a], check=True, stdin=subprocess.DEVNULL,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                run("req", "-new", "-key", self.ca + "/leaf.key", "-subj", "/CN=sayli", "-out", base + ".csr")
                run("x509", "-req", "-in", base + ".csr", "-CA", self.ca + "/ca.crt", "-CAkey", self.ca + "/ca.key",
                    "-set_serial", str(int.from_bytes(os.urandom(8), "big") >> 1), "-days", "2",
                    "-extfile", base + ".ext", "-out", base + ".crt")
                c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                c.load_cert_chain(base + ".crt", self.ca + "/leaf.key")
                c.set_alpn_protocols(["http/1.1"])
                self.certs[name] = c
            return self.certs[name]

    # ---- TCP
    def listen(self, port):
        try:
            s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            s.bind(("::", port))
        except OSError:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("0.0.0.0", port))
        s.listen(128)

        def loop():
            while True:
                try:
                    conn, _ = s.accept()
                    threading.Thread(target=self.serve, args=(conn, port), daemon=True).start()
                except (OSError, RuntimeError):
                    time.sleep(0.05)
        threading.Thread(target=loop, daemon=True).start()

    def serve(self, conn, port):
        try:
            conn.settimeout(8)
            ip = conn.getsockname()[0]
            host = self.dest(ip)
            if is_local(host[7:] if host.startswith("::ffff:") else host):
                host = "localhost"
            tls = conn.recv(1, socket.MSG_PEEK) == b"\x16"
            if tls:
                sni = []
                base = self.context(host)

                def pick(sock, name, _ctx):
                    if name:
                        sni.append(name)
                        sock.context = self.context(name)
                base.sni_callback = pick
                try:
                    conn = base.wrap_socket(conn, server_side=True)
                except (OSError, ssl.SSLError) as e:
                    self.record("tls_failed", host=host, port=port, sni=(sni or [None])[0], error=str(e)[:200])
                    return
            self.talk(conn, host, port, tls)
        except (OSError, ValueError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def talk(self, conn, host, port, tls):
        buf = b""
        while True:
            while b"\r\n\r\n" not in buf and len(buf) < 1 << 20:
                if len(buf) >= 12 and not METHOD.match(buf):
                    break
                try:
                    part = conn.recv(65536)
                except OSError:
                    part = b""
                if not part:
                    break
                buf += part
            if not buf:
                return
            if not METHOD.match(buf) or b"\r\n\r\n" not in buf:
                while len(buf) <= BODY_CAP:
                    try:
                        part = conn.recv(65536)
                    except OSError:
                        break
                    if not part:
                        break
                    buf += part
                self.record("raw", host=host, port=port, tls=tls, body=buf)
                return
            head, buf = buf.split(b"\r\n\r\n", 1)
            lines = head.decode("latin-1").split("\r\n")
            method, path = (lines[0].split(" ") + ["", ""])[:2]
            headers = [tuple(x.strip() for x in ln.split(":", 1)) for ln in lines[1:] if ":" in ln]
            low = {k.lower(): v for k, v in headers}
            if low.get("expect", "").lower() == "100-continue":
                conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            body, buf, whole = self.body(conn, low, buf)
            self.record("http", host=host, port=port, tls=tls, method=method, path=path,
                        headers=headers, body=body, incomplete=not whole)
            if self.relay and host == self.model_host and tls and path.split("?")[0].startswith("/v1/messages"):
                return self.forward(conn, method, path, headers, body)
            answer = samples.reply(body, host)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n"
                         % len(answer) + (b"" if method == "HEAD" else answer))
            if not whole or low.get("connection", "").lower() == "close":
                return

    def body(self, conn, low, buf):
        """(body, rest, complete)"""
        def more():
            part = conn.recv(65536)
            if not part:
                raise EOFError
            return part
        out = b""
        try:
            if "chunked" in low.get("transfer-encoding", "").lower():
                while True:
                    while b"\r\n" not in buf:
                        buf += more()
                    size, buf = buf.split(b"\r\n", 1)
                    n = int(size.split(b";")[0], 16)
                    while len(buf) < n + 2:
                        buf += more()
                        if len(buf) > 2 * BODY_CAP:
                            return out + buf, b"", False
                    out, buf = out + buf[:n], buf[n + 2:]
                    if n == 0:
                        return out, buf, True
                    if len(out) > BODY_CAP:
                        return out, b"", False
            n = int(low.get("content-length", "0") or 0)
            while len(buf) < n:
                buf += more()
                if len(buf) > BODY_CAP:
                    return buf, b"", False
            return buf[:n], buf[n:], True
        except (OSError, EOFError, ValueError):
            return out + buf, b"", False

    def forward(self, conn, method, path, headers, body):
        c = http.client.HTTPConnection("relay", timeout=300)
        c.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.sock.settimeout(300)
        c.sock.connect(self.relay)
        conn.settimeout(300)
        c.request(method, path, body, {k: v for k, v in headers if k.lower() not in HOP})
        r = c.getresponse()
        head = "HTTP/1.1 %d OK\r\nConnection: close\r\n" % r.status
        for k, v in r.getheaders():
            if k.lower() not in HOP:
                head += "%s: %s\r\n" % (k, v)
        conn.sendall(head.encode("latin-1") + b"\r\n")
        while True:
            part = r.read1(65536)
            if not part:
                return
            conn.sendall(part)

    # ---- everything that is not a port above: UDP payloads and refused TCP
    def sniff(self, s):
        while True:
            try:
                p, addr = s.recvfrom(65535)
                if addr[2] == 4:             # each loopback packet shows up twice
                    continue
                if p[0] >> 4 == 4:
                    ihl, proto, dst = (p[0] & 15) * 4, p[9], socket.inet_ntoa(p[16:20])
                else:
                    ihl, proto, dst = 40, p[6], socket.inet_ntop(socket.AF_INET6, p[24:40])
                if is_local(dst) or proto not in (6, 17):
                    continue
                port = struct.unpack("!H", p[ihl + 2:ihl + 4])[0]
                if proto == 17 and port != 53 and struct.unpack("!H", p[ihl:ihl + 2])[0] != 53:
                    self.record("udp", host=self.dest(dst), port=port, body=p[ihl + 8:])
                elif proto == 6 and p[ihl + 13] & 0x12 == 2 and port not in PORTS:
                    self.record("refused", host=self.dest(dst), port=port)
            except (OSError, IndexError, struct.error):
                continue

    def start(self):
        for p in PORTS:
            self.listen(p)
        # Both sockets exist before the first step starts, or its first packet is lost.
        d = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        d.setsockopt(socket.IPPROTO_IP, IP_PKTINFO, 1)
        d.bind(("0.0.0.0", 53))
        raw = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(3))
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        raw.bind(("lo", 0))
        for f, s in ((self.dns, d), (self.sniff, raw)):
            threading.Thread(target=f, args=(s,), daemon=True).start()
