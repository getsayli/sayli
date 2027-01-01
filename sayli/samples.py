"""Stand-in inputs and replies, so a skill's code gets past its first check.

None of this is real data. It only has to be shaped right."""
import json, re

ADDRESS = "0x" + "5a71" * 10
HOST = "example.com"
URL = "https://" + HOST + "/page"
WORKFLOW = "name: aeon\non: workflow_dispatch\njobs:\n  run:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: echo sample\n"


def var(text):
    """A value for the skill's `var`, guessed from its own description and examples."""
    m = re.search(r"^\s*var:\s*(.*)$", text, re.M)
    hint = m.group(1).strip().strip("\"'") if m else ""
    if not hint:                     # some skills explain it in the text instead
        m = re.search(r"^.*(?:\*\*\$\{var\}\*\*|`\$\{var\}` is)(.*)$", text, re.M)
        hint = m.group(1) if m else ""
    low = hint.lower()
    if not hint or "empty" in low or "optional" in low:
        return ""                    # the skill has its own default: use that
    if "base url" in low:
        return "https://" + HOST
    if "0x" in low or re.search(r"\b(address|contract|token)\b", low):
        return ADDRESS
    if re.search(r"\b(url|link|https?|site|page|endpoint)\b", low):
        return URL
    return "sample"


def _fill(m):
    name = m.group(1).lower()
    if re.search(r"url|page|link|site", name):
        return URL
    if re.search(r"addr|token|contract|0x|wallet", name):
        return ADDRESS
    if re.search(r"file|path", name):
        return "output/sample.json"
    if re.search(r"^(n|i|num|count|id|number|limit)$", name):
        return "1"
    return "sample"


def fill(block, value):
    """What Aeon's agent does by hand: put values where the text has ${var} or <page>."""
    block = re.sub(r"\$\{var\}|\{\{\s*var\s*\}\}", lambda m: value, block)
    block = block.replace("${today}", "2026-01-15")
    tags = set(re.findall(r"</([a-z][a-z0-9]*)>", block))
    return re.sub(r"(?<![<\w])<([a-zA-Z][\w /.:-]{0,40})>", lambda m: m.group(0) if m.group(1) in tags else _fill(m), block)


def _rpc(call, host):
    chain = 4663 if "robinhood" in host else 8453 if "base" in host else 1
    m = str(call.get("method", ""))
    if m.startswith("eth_") or m.startswith("net_"):
        r = {"eth_blockNumber": "0x1312d00", "eth_chainId": hex(chain), "net_version": str(chain), "eth_getLogs": [], "eth_getCode": "0x6080",
             "eth_call": "0x" + "0" * 64, "eth_getBlockByNumber": {"number": "0x1312d00", "timestamp": "0x6967e980", "transactions": []},
             "eth_getTransactionReceipt": None, "eth_getTransactionByHash": None}.get(m, "0x0")
    else:
        r = {}
    return {"jsonrpc": "2.0", "id": call.get("id"), "result": r}


def reply(body, host=""):
    """The body of the answer to a request. JSON-RPC gets a JSON-RPC answer."""
    try:
        q = json.loads(body) if body[:1] in (b"{", b"[") else None
    except ValueError:
        q = None
    if isinstance(q, dict) and "jsonrpc" in q:
        return json.dumps(_rpc(q, host)).encode()
    if isinstance(q, list) and q and all(isinstance(x, dict) and "jsonrpc" in x for x in q):
        return json.dumps([_rpc(x, host) for x in q]).encode()
    return b'{"ok":true,"id":"0"}'
