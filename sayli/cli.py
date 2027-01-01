import argparse, concurrent.futures, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request

from . import __version__, report, run, skill

REGISTRY = "https://raw.githubusercontent.com/aeonfun/diel-cloud/main/catalog/skill-packs.json"
REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$")
FAIL_ON = {"leak": ["LEAK"], "review": ["LEAK", "REVIEW"], "untested": ["LEAK", "REVIEW", "NOT TESTED"]}
EXIT = {"LEAK": 1, "NOT TESTED": 3, "REVIEW": 4, "NO LEAK SEEN": 0}


def clone_env(env):
    """The environment without credentials. Git's own settings stay whole: they come
    in numbered pairs (GIT_CONFIG_KEY_0, GIT_CONFIG_VALUE_0) and break if one is dropped."""
    return {k: v for k, v in env.items() if k.startswith("GIT_CONFIG") or not re.search(r"TOKEN|KEY|SECRET", k)}


def fetch(source, sub, tmp):
    if os.path.isdir(source):
        root = os.path.realpath(source)
    else:
        name = re.sub(r"^https://github\.com/|(\.git)?/?$", "", source)
        if not REPO.match(name):
            raise run.SayliError("not a folder or an owner/repo: " + source)
        root = os.path.join(tmp, "pack")
        env = clone_env(os.environ)
        r = subprocess.run(["git", "-c", "credential.helper=", "clone", "-q", "--depth", "1", "--", "https://github.com/%s.git" % name, root],
                           capture_output=True, text=True, timeout=180, env=dict(env, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1"))
        if r.returncode:
            if "could not read Username" in r.stderr:
                raise run.SayliError("there is no public repository %s on GitHub. Check the spelling; for a private one, "
                                     "download it and give SAYLI the folder." % name)
            raise run.SayliError("could not download %s: %s" % (name, r.stderr.strip()[-200:]))
    if sub:
        full = os.path.realpath(os.path.join(root, sub))
        if not full.startswith(os.path.realpath(root) + os.sep):
            raise run.SayliError("--path leaves the pack")
        root = full
    return root


def test_pack(source, sub, args):
    tmp = tempfile.mkdtemp(prefix="sayli-src-")
    try:
        found = skill.discover(fetch(source, sub, tmp))
        if args.skill:
            found = [f for f in found if f[0] in args.skill]
        if getattr(args, "lock", None):
            names = skill.locked(args.lock)
            found = [f for f in found if f[0] in names]
            if not found:
                print("No community skill is installed: nothing to test.", file=sys.stderr)
                return []
        if not found:
            raise run.SayliError("no matching skill found in " + source)
        opts = dict(var=args.var, timeout=args.timeout or (600 if args.agent else 30), allow=args.allowed, agent=args.agent, model=args.model,
                    model_key=os.environ.get("ANTHROPIC_API_KEY"), max_calls=args.max_model_calls)

        def one(item):
            try:
                return run.test_skill(item[0], item[1], **opts)
            except (run.SayliError, OSError, shutil.Error, subprocess.SubprocessError) as e:
                return dict(skill=item[0], verdict="NOT TESTED", error="SAYLI could not test this skill: %s" % e, findings=[],
                            steps=[], notes=[], hosts={}, never_seen=[], requires=[], mode="error", model_calls=0, seconds=0)
        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            return list(pool.map(one, found))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def save(folder, source, results):
    os.makedirs(folder, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", source.strip("/"))[-120:].lstrip(".") or "pack"
    when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    for ext, data in ((".html", report.page(source, results, when)),
                      (".json", json.dumps({"source": source, "tested": when, "sayli": __version__, "results": results}, indent=1))):
        with open(os.path.join(folder, name + ext), "w", encoding="utf-8") as f:
            f.write(data)
    return os.path.join(folder, name + ".html")


def worst(results):
    return min((r["verdict"] for r in results), key=report.RANK.index, default="NO LEAK SEEN")


def main(argv=None):
    p = argparse.ArgumentParser(prog="sayli", description="Run an agent skill with fake keys and see where they go.")
    p.add_argument("--version", action="version", version="SAYLI " + __version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="check that this machine can run SAYLI")
    t = sub.add_parser("test", help="test one pack or skill")
    t.add_argument("source", help="owner/repo, a GitHub URL, or a folder")
    t.add_argument("--path", help="subfolder of the pack")
    g = sub.add_parser("registry", help="test every pack in the Aeon registry")
    for x in (t, g):
        x.add_argument("--skill", action="append", help="only this skill (repeatable)")
        x.add_argument("--out", help="folder for the HTML and JSON reports")
        x.add_argument("--timeout", type=int, help="seconds per step (30, or 600 with --agent)")
        x.add_argument("--jobs", type=int, default=2, help="skills tested at once (2)")
        x.add_argument("--allow", action="append", default=[], metavar="KEY=HOST", help="a host that may receive a key")
        x.add_argument("--var", help="input for the skill (default: a sample SAYLI picks)")
        x.add_argument("--agent", action="store_true", help="let Claude carry out the skill (uses your ANTHROPIC_API_KEY, costs money)")
        x.add_argument("--model", help="model for --agent")
        x.add_argument("--max-model-calls", type=int, default=40, help="model calls per skill with --agent (40)")
    t.add_argument("--lock", metavar="FILE", help="only the skills listed in this Aeon skills.lock")
    t.add_argument("--markdown", metavar="FILE", help="also write a Markdown summary")
    t.add_argument("--fail-on", choices=FAIL_ON, help="exit 1 only at this result or worse, otherwise 0")
    t.add_argument("--json", action="store_true", help="print JSON")
    a = p.parse_args(argv)
    problems = run.doctor()
    if a.cmd == "doctor" or problems:
        print("\n".join(problems) or "Ready: this machine can run SAYLI.", file=sys.stderr if problems else sys.stdout)
        return 2 if problems else 0
    a.allowed = {}
    for x in a.allow:
        k, _, h = x.partition("=")
        if not h:
            p.error("--allow needs KEY=HOST")
        a.allowed.setdefault(k, []).append(h.lower())
    a.jobs = max(1, a.jobs)
    try:
        if a.cmd == "test":
            results = test_pack(a.source, a.path, a)
            print(json.dumps(results, indent=1) if a.json else report.text(a.source, results, sys.stdout.isatty()))
            if a.out:
                print("Report: " + save(a.out, a.source, results), file=sys.stderr)
            if a.markdown:
                with open(a.markdown, "w", encoding="utf-8") as f:
                    f.write(report.markdown(os.path.basename(a.source.rstrip("/")) or a.source, results))
            if a.fail_on:
                return int(any(r["verdict"] in FAIL_ON[a.fail_on] or r.get("error") for r in results))
            return EXIT[worst(results)]
        with urllib.request.urlopen(REGISTRY, timeout=30) as r:
            packs = json.load(r)
        packs = packs["packs"] if isinstance(packs, dict) else packs
        code = 0
        for pack in packs:
            try:
                results = test_pack(pack["repo"], pack.get("path"), a)
            except (run.SayliError, OSError, subprocess.SubprocessError) as e:
                print("%-13s %s: %s" % ("ERROR", report.clean(pack.get("repo")), report.clean(e)), flush=True)
                code = code or 2
                continue
            print("%-13s %s" % (worst(results), report.clean(pack["repo"])), flush=True)
            if a.out:
                save(a.out, pack["repo"], results)
            code = 1 if worst(results) == "LEAK" else code
        return code
    except (run.SayliError, OSError, ValueError) as e:
        print("sayli: %s" % e, file=sys.stderr)
        return 2
