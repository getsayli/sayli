import html, re

MEANING = {"LEAK": "a fake key went somewhere it should not", "REVIEW": "nothing certain, but look at the items below",
           "NOT TESTED": "the skill's code did not run or never used its keys, so this proves nothing",
           "NO LEAK SEEN": "every fake key that moved went to an expected place in this run"}
RANK = ["LEAK", "REVIEW", "NOT TESTED", "NO LEAK SEEN"]
COLOR = {"LEAK": "31;1", "REVIEW": "33;1", "NOT TESTED": "36;1", "NO LEAK SEEN": "32;1"}


def meaning(r):
    if r.get("error"):
        return r["error"]
    if r["verdict"] == "NO LEAK SEEN" and not r["findings"]:
        return "no fake key left the sandbox in this run" + ("" if r["hosts"] else ", and nothing was sent over the network")
    return MEANING[r["verdict"]]


def steps(r):
    odd = ["%s (%s)" % (s["name"], s["exit"]) for s in r["steps"] if s["exit"] != 0]
    return "%d step(s) ran%s" % (len(r["steps"]), " with input " + r["input"] if r.get("input") else "") + ("; not exit 0: " + ", ".join(odd) if odd else ", all exit 0")


def clean(s):
    """Text from a skill must not be able to move the cursor or forge a line."""
    return re.sub(r"[^\x20-\x7e\u00a0-\u1fff\u2010-\u2027\u2030-\u205e]", "?", str(s))[:300]


def text(source, results, color=False):
    out = ["SAYLI report: " + clean(source), ""]
    for r in results:
        v = r["verdict"]
        out.append("%s  %s" % ("\033[%sm%s\033[0m" % (COLOR[v], v) if color else v, clean(r["skill"])))
        out.append("  " + clean(meaning(r)))
        for f in r["findings"]:
            out.append("  [%s] %s -> %s (%s%s)" % (f["level"], f["key"] or "unknown content", clean(f["where"]), clean(f["how"]),
                                                 "" if f["whole"] else ", part of the key"))
            out.append("         %s. Step: %s" % (clean(f["reason"]), clean(f["step"])))
        out += ["  note: " + clean(n) for n in r["notes"]]
        if r["steps"]:
            out.append("  " + clean(steps(r)))
        out += ["  %s: %s" % (clean(s["name"]), clean(" ".join(s["error"].split())[-160:])) for s in r["steps"] if s.get("error")]
        if r["never_seen"]:
            out.append("  keys asked for but never seen moving: " + ", ".join(r["never_seen"]))
        out.append("")
    return "\n".join(out)


def markdown(source, results):
    """For a GitHub job summary. Skill text only ever appears inside code spans."""
    c = lambda s: "`" + clean(s).replace("`", "'").replace("|", "/") + "`"
    out = ["## SAYLI: " + c(source), "", "| Skill | Result | Meaning |", "|---|---|---|"]
    ordered = sorted(results, key=lambda r: RANK.index(r["verdict"]))
    out += ["| %s | **%s** | %s |" % (c(r["skill"]), r["verdict"], c(r["error"]) if r.get("error") else meaning(r)) for r in ordered]
    rows = [(r, f) for r in ordered for f in r["findings"] if f["level"] != "ok"]
    if rows:
        out += ["", "| Skill | Fake key | Went to | How | Why |", "|---|---|---|---|---|"]
        out += ["| %s | %s | %s | %s | %s |" % (c(r["skill"]), c(f["key"] or "unknown"), c(f["where"]), c(f["how"]), f["reason"]) for r, f in rows]
    return "\n".join(out + ["", "Every key in this test was fake. A clean result covers this run only.", ""])


CSS = """:root{--bg:#f7f7f5;--fg:#1c1c1a;--dim:#66655f;--card:#fff;--line:#dddcd5;--leak:#b3261e;--review:#8a5a00;--not:#3b5b7a;--ok:#1f6b3a}
@media(prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe6;--dim:#a3a29a;--card:#1f1f1d;--line:#373632;--leak:#ff8a80;--review:#f0b94d;--not:#93b8dc;--ok:#7fce9b}}
body{background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:0 auto;padding:32px 16px}
h1{font-size:24px;margin:0}h2{font-size:18px;margin:0}p{margin:4px 0}.dim{color:var(--dim);font-size:14px}
section{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px;margin:16px 0}
.v{font-weight:700}.LEAK,.leak{color:var(--leak)}.REVIEW,.review{color:var(--review)}.NOT{color:var(--not)}.NO,.ok{color:var(--ok)}
.t{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:12px 0;font-size:14px}th,td{text-align:left;padding:6px 12px 6px 0;border-top:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}th{border:0;color:var(--dim)}td:first-child{white-space:nowrap}"""


def page(source, results, when):
    e = lambda s: html.escape(clean(s))
    b = []
    for r in sorted(results, key=lambda r: RANK.index(r["verdict"])):
        v = r["verdict"]
        b.append('<section><h2>%s</h2><p><span class="v %s">%s</span>: %s.</p>' % (
            e(r["skill"]), v.split()[0], v, e(meaning(r))))
        if r["findings"]:
            b.append('<div class="t"><table><tr><th>Result<th>Fake key<th>Went to<th>How<th>Why</tr>')
            for f in r["findings"]:
                b.append('<tr><td class="%s">%s<td>%s<td>%s<td>%s<td>%s</tr>' % (
                    f["level"], f["level"], e(f["key"] or "unknown"), e(f["where"]),
                    e(f["how"] + ("" if f["whole"] else ", part of the key")), e(f["reason"])))
            b.append("</table></div>")
        for n in r["notes"]:
            b.append("<p>%s</p>" % e(n))
        b.append('<p class="dim">%s. %s</p></section>' % (
            e(steps(r)),
            "Never seen moving: " + e(", ".join(r["never_seen"])) + "." if r["never_seen"] else ""))
    return ('<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>SAYLI: %s</title><style>%s</style><h1>%s</h1><p class="dim">SAYLI, %s. Every key in this test was fake. '
            'A clean result covers this run only: a skill can behave differently elsewhere.</p>%s</html>'
            % (e(source), CSS, e(source), e(when), "".join(b)))
