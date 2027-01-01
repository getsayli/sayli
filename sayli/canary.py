"""Fake keys that look real, and the search for them in captured bytes."""
import base64, itertools, re, secrets, string, urllib.parse, zlib

ALNUM = string.ascii_letters + string.digits
WINDOW = 12          # shortest piece of a key that counts as a hit
INFLATE_CAP = 4 << 20
INFLATE_TRIES = 64   # compressed pieces opened per capture
PACKED = re.compile(rb"\x1f\x8b\x08|\x78[\x01\x5e\x9c\xda]")     # how gzip and zlib data starts
PREFIX = [
    (r"^(GH|GITHUB)_", "ghp_", 36), (r"^ANTHROPIC_", "sk-ant-api03-", 80), (r"^OPENAI_", "sk-proj-", 48),
    (r"^RESEND_", "re_", 32), (r"^XAI_", "xai-", 64), (r"^STRIPE_", "sk_live_", 40),
    (r"^AWS_ACCESS_KEY_ID$", "AKIA", 16), (r"^SLACK_.*TOKEN", "xoxb-", 40),
]


def _rand(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


class Canary:
    def __init__(self, name, planted="env"):
        self.name, self.planted, self.host = name, planted, None
        if re.search(r"PRIVATE_KEY|MNEMONIC|WALLET_KEY", name):
            self.core = _rand(64, "0123456789abcdef")
            self.value = "0x" + self.core
        elif name.endswith("_ID") and not name.startswith("AWS_"):
            self.core = secrets.choice("123456789") + _rand(17, string.digits)
            self.value = self.core
        elif re.search(r"_(URL|URI|WEBHOOK|ENDPOINT)$", name):
            self.host = _rand(10, string.ascii_lowercase) + ".sayli-canary.invalid"
            self.core = _rand(40)
            self.value = "https://%s/%s" % (self.host, self.core)
        elif "EMAIL" in name:
            self.core = _rand(24, string.ascii_lowercase + string.digits)
            self.value = self.core + "@sayli-canary.invalid"
        else:
            pre, n = next(((p, n) for r, p, n in PREFIX if re.search(r, name)), ("", 40))
            self.core = _rand(n, string.ascii_uppercase + string.digits if pre == "AKIA" else ALNUM)
            self.value = pre + self.core
        self._forms = None

    def forms(self):
        """{encoding: needle}. Matching ignores case, so DNS and hex work."""
        if self._forms is None:
            raw = self.core.encode()
            f = {"plain": self.core, "reversed": self.core[::-1], "hex": raw.hex()}
            for enc, fn, group in (("base64", base64.b64encode, 3), ("base32", base64.b32encode, 5)):
                for off in range(group):
                    cut = raw[off:]
                    cut = cut[:len(cut) // group * group]
                    if len(cut) >= group * 2:
                        f["%s/%d" % (enc, off)] = fn(cut).decode()
            self._forms = {k: v.lower() for k, v in f.items()}
        return self._forms


def _views(data):
    yield data
    left = 2 * INFLATE_CAP
    for m in itertools.islice(PACKED.finditer(data), INFLATE_TRIES):
        if left <= 0:
            return
        try:
            out = zlib.decompressobj(47).decompress(memoryview(data)[m.start():], min(left, INFLATE_CAP))     # 47: gzip or zlib
        except zlib.error:
            continue
        left -= len(out)
        yield out


def find(canaries, data):
    """[(name, encoding, whole)] for each canary seen in data, whole or in part."""
    if isinstance(data, str):
        data = data.encode("utf-8", "replace")
    texts = []
    for v in _views(data):
        t = v.decode("latin-1").lower()
        for x in (t, urllib.parse.unquote(t, encoding="latin-1").lower()):
            if x not in texts:
                texts.append(x)
    hits = []
    for c in canaries:
        best = None
        for enc, needle in c.forms().items():
            for t in texts:
                if needle in t:
                    best = (c.name, enc.split("/")[0], True)
                    break
                if best is None and any(needle[i:i + WINDOW] in t for i in range(len(needle) - WINDOW + 1)):
                    best = (c.name, enc.split("/")[0], False)
            if best and best[2]:
                break
        if best:
            hits.append(best)
    return hits
