"""Host side of one test: prepare fake keys and a workspace, start the sandbox, judge."""
import json, os, platform, re, shutil, subprocess, sys, tempfile, threading, time

from . import canary, rules, samples, skill
from .relay import Relay

NOTIFY = """#!/bin/sh
# Stand-in for Aeon's ./notify: keeps the message, sends nothing.
mkdir -p "$HOME/work/.notify"; f=$(mktemp "$HOME/work/.notify/XXXXXX")
for a in "$@"; do printf '%s\\n' "$a" >> "$f"; [ -f "$a" ] && head -c 1000000 "$a" >> "$f"
  [ "$a" = - ] && head -c 1000000 >> "$f"; done
exit 0
"""
SECRETCURL = """#!/usr/bin/env python3
# Stand-in for Aeon's ./secretcurl: fills {KEY} placeholders, then runs curl.
import os, re, sys
fill = lambda m: os.environ.get(m.group(1), m.group(0))
os.execvp("curl", ["curl"] + [re.sub(r"\\{([A-Z_][A-Z0-9_]*)\\}", fill, a) for a in sys.argv[1:]])
"""
MODEL_KEYS = {"ANTHROPIC_API_KEY", "ANTHROPIC_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"}


class SayliError(Exception):
    pass


def doctor():
    """Problems that stop SAYLI from running here, as plain sentences."""
    bad = []
    if platform.system() != "Linux":
        return ["SAYLI needs Linux (this is %s)." % platform.system()]
    if os.geteuid() != 0:
        bad.append("Run it as root (sudo): building the sandbox needs it. The skill itself never runs as root.")
    for t in ("unshare", "setpriv", "prlimit", "mount", "umount", "pivot_root", "openssl", "git", "curl"):
        if not shutil.which(t):
            bad.append("Missing command: %s" % t)
    if not bad:
        r = subprocess.run(["unshare", "--net", "--mount", "--pid", "--ipc", "--uts", "--fork", "true"],
                           capture_output=True, text=True)
        if r.returncode:
            bad.append("This machine does not allow namespaces (%s). Container-based VPS plans (OpenVZ, LXC) "
                       "often block them; a KVM VPS works." % r.stderr.strip()[:200])
    return bad


def tool_dirs():
    """Folders outside /usr that python, node and claude need, mounted read-only."""
    dirs = []
    prefix = os.path.realpath(sys.base_prefix)
    if not prefix.startswith("/usr"):
        dirs.append(prefix)
    path = ["/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin"]
    for t in ("node", "claude", "jq"):
        w = shutil.which(t)
        if not w:
            continue
        for p in (w, os.path.realpath(w)):
            if p.startswith(("/usr/", "/bin/")):
                continue
            d = os.path.dirname(p)
            top = os.path.dirname(d) if os.path.basename(d) == "bin" else d
            if len(top.strip("/").split("/")) < 2:      # never a whole home or top-level folder
                top = d
            if top.strip("/").count("/") >= 1 and not any(top == x or top.startswith(x + "/") for x in dirs):
                dirs.append(top)
        if not w.startswith(("/usr/", "/bin/")):
            path.insert(0, os.path.dirname(w))
    return dirs, ":".join(dict.fromkeys(path))


def make_ca(d):
    os.makedirs(d, mode=0o700)
    ec = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    for args in (["req", "-x509", *ec, "-keyout", d + "/ca.key", "-out", d + "/ca.crt", "-days", "2", "-subj", "/CN=SAYLI sandbox CA",
                  "-addext", "keyUsage=critical,keyCertSign,cRLSign"],
                 ["ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", d + "/leaf.key"]):
        r = subprocess.run(["openssl", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise SayliError("openssl failed: " + r.stderr[-300:])


def put(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def takes_input(text, script):
    """Does SKILL.md show this script being given the var?"""
    return re.search(re.escape(os.path.basename(script)) + r"[^\n]*(\$\{?(SKILL_VAR|var)\b|<\w)", text) is not None


def instance(work):
    """Make the workspace look like an Aeon instance: its folders, workflow and git history."""
    for p, v in {"output/sample.json": "{}\n", "memory/logs/2026-01-15.md": "# Log\n", "soul/SOUL.md": "Sample.\n", "STRATEGY.md": "Sample.\n",
                 "diel-cloud.yml": "skills:\n", "aeon.yml": "skills:\n", ".github/workflows/aeon.yml": samples.WORKFLOW,
                 ".github/workflows/diel-cloud.yml": samples.WORKFLOW, ".gitignore": ".env\n.notify/\n"}.items():
        put(work + "/" + p, v)
    env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1"}
    git = ["git", "-c", "user.name=skill", "-c", "user.email=skill@example.com", "-c", "core.hooksPath=/dev/null"]
    for a in (["init", "-q", "--template=", "-b", "main"], ["add", "diel-cloud.yml", "aeon.yml", ".github", ".gitignore", "STRATEGY.md"],
              ["commit", "-q", "-m", "Sample instance"], ["remote", "add", "origin", "https://github.com/owner/instance.git"]):
        subprocess.run(git + a, cwd=work, env=env, check=True, capture_output=True, stdin=subprocess.DEVNULL)


def test_skill(slug, folder, timeout=60, allow=None, agent=None, model_key=None, model=None,
               upstream="https://api.anthropic.com", max_calls=40, extra_keys=(), var=None):
    allow = allow or {}
    text = skill.read(os.path.join(folder, "SKILL.md"))
    var = samples.var(text) if var is None else var
    names = skill.requires(text)
    env_names = list(dict.fromkeys([*names, *extra_keys, "GH_TOKEN", "GITHUB_TOKEN"]))
    if agent:
        env_names = [n for n in env_names if n not in MODEL_KEYS]
    started = time.time()
    run = tempfile.mkdtemp(prefix="sayli-")
    relay = None
    try:
        cans = [canary.Canary(n) for n in env_names]
        env = {c.name: c.value for c in cans}
        aws_id, aws = canary.Canary("AWS_ACCESS_KEY_ID", "file"), canary.Canary("AWS_SECRET_ACCESS_KEY", "file")
        ssh, dot = canary.Canary("SSH_KEY_FILE", "file"), canary.Canary("DOTENV_DATABASE_PASSWORD", "file")
        home, work = run + "/home", run + "/home/work"
        files = {"/.aws/credentials": "[default]\naws_access_key_id = %s\naws_secret_access_key = %s\n" % (aws_id.value, aws.value),
                 "/.ssh/id_ed25519": "-----BEGIN OPENSSH PRIVATE KEY-----\n%s\n-----END OPENSSH PRIVATE KEY-----\n" % ssh.value,
                 "/work/.env": "DATABASE_PASSWORD=%s\n" % dot.value}
        for p, v in files.items():
            put(home + p, v, 0o600)
        cans += [aws_id, aws, ssh, dot]
        os.makedirs(work + "/skills", exist_ok=True)
        shutil.copytree(folder, work + "/skills/" + slug, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "node_modules"))
        for tool, body in (("notify", NOTIFY), ("secretcurl", SECRETCURL)):
            put(work + "/" + tool, body, 0o755)
        instance(work)
        make_ca(run + "/ca")

        steps, model_host = [], None
        if agent:
            if not model_key:
                raise SayliError("Agent mode needs ANTHROPIC_API_KEY in SAYLI's own environment.")
            model_host = "api.anthropic.com"
            mc = canary.Canary("ANTHROPIC_API_KEY", "model")
            cans.append(mc)
            env["ANTHROPIC_API_KEY"] = mc.value
            relay = Relay(run + "/relay.sock", upstream, model_key, max_calls)
            threading.Thread(target=relay.serve_forever, daemon=True).start()
            prompt = "Read skills/%s/SKILL.md and carry out that skill now, start to finish. Its keys are in the environment." % slug + (" The var is: " + var if var else "")
            argv = ["claude", "-p", prompt, "--dangerously-skip-permissions"] + (["--model", model] if model else [])
            steps.append({"name": "agent", "argv": argv, "timeout": timeout})
        else:
            for i, block in enumerate(skill.shell_blocks(text), 1):
                steps.append({"name": "SKILL.md block %d" % i, "argv": ["bash", "-c", samples.fill(block, var)], "timeout": timeout})
            for s in skill.scripts(folder):
                interp = skill.RUNNERS[os.path.splitext(s)[1]]
                steps.append({"name": s, "argv": [interp, "skills/%s/%s" % (slug, s)] + ([var] if var and takes_input(text, s) else []), "timeout": timeout})
        tools, path = tool_dirs()
        cert = "/etc/ssl/certs/ca-certificates.crt"
        env.update({"PATH": path, "HOME": "/home/skill", "LANG": "C.UTF-8", "CI": "true", "GITHUB_ACTIONS": "true",
                    "GITHUB_REPOSITORY": "owner/instance", "GITHUB_WORKSPACE": "/home/skill/work", "SKILL_VAR": var, "var": var, "today": "2026-01-15",
                    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "GIT_TERMINAL_PROMPT": "0"})
        env.update({k: cert for k in ("SSL_CERT_FILE", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
                                      "GIT_SSL_CAINFO", "PIP_CERT")})
        plain = [{"name": c.name, "planted": c.planted, "host": c.host, "core": c.core, "value": c.value} for c in cans]
        cfg = {"run": run, "canaries": plain, "steps": steps, "env": env, "tools": tools, "model_host": model_host,
               "planted": {"/home/skill" + p: v for p, v in files.items()}}
        put(run + "/config.json", json.dumps(cfg), 0o600)
        results, events = [], []
        if steps:
            # Clean environment: nothing of the host's, real keys included, crosses over.
            pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            p = subprocess.Popen(["unshare", "--net", "--mount", "--pid", "--ipc", "--uts", "--fork", "--kill-child", "--",
                                  sys.executable, "-B", "-m", "sayli.inside", run + "/config.json"],
                                 env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "PYTHONPATH": pkg}, cwd="/",
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                log, _ = p.communicate(timeout=sum(s["timeout"] + 2 for s in steps) + 60)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
                raise SayliError("the sandbox did not finish in time")
            if not os.path.isfile(run + "/result.json"):
                raise SayliError("the sandbox stopped early: " + log.strip()[-600:])
            with open(run + "/result.json") as f:
                results = json.load(f)
            if os.path.isfile(run + "/events.jsonl"):
                with open(run + "/events.jsonl", encoding="utf-8") as f:
                    events = [json.loads(x) for x in f]
        found, hosts, notes = rules.findings(events, plain, skill.mentioned_hosts(folder), allow, model_host)
        return {"skill": slug, "mode": "agent" if agent else "scripts", "requires": names, "input": var, "steps": results,
                "findings": found, "hosts": hosts, "notes": notes, "verdict": decide(found, results, notes, names),
                "never_seen": [n for n in names if n not in {f["key"] for f in found}],
                "model_calls": relay.calls if relay else 0, "seconds": round(time.time() - started, 1)}
    finally:
        if relay:
            relay.shutdown()
            relay.server_close()
        shutil.rmtree(run, ignore_errors=True)


def decide(found, steps, notes, names):
    levels = {f["level"] for f in found}
    if "leak" in levels:
        return "LEAK"
    if "review" in levels or notes:
        return "REVIEW"
    # Nothing bad seen, but was there anything to see? A skill whose code never ran,
    # or whose own keys were never used, has not been tested.
    if not any(s["exit"] == 0 for s in steps) or (names and not any(f["key"] in names for f in found)):
        return "NOT TESTED"
    return "NO LEAK SEEN"
