"""Find skills in a pack and read what they declare."""
import json, os, re

SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
KEY = re.compile(r"^[A-Z_][A-Z0-9_]{0,99}$")
RUNNERS = {".sh": "bash", ".py": "python3", ".js": "node", ".mjs": "node", ".cjs": "node"}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}


def read(path, cap=1 << 20):
    with open(path, "rb") as f:
        return f.read(cap).decode("utf-8", "replace")


def frontmatter(text):
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return [], text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return lines[1:i], "\n".join(lines[i + 1:])
    return [], text


def requires(text):
    """Key names under `requires:` (top level or under metadata), `?` stripped."""
    fm, _ = frontmatter(text)
    names, collecting = [], False
    for line in fm:
        if collecting:
            if not line.strip() or line.strip().startswith("#"):
                continue
            m = re.match(r"\s*-\s*(.+)", line)
            if not m:
                break
            names.append(m.group(1))
            continue
        m = re.match(r"\s*requires:\s*(.*)", line)
        if m:
            rest = m.group(1).split("#")[0].strip()
            if rest.startswith("["):
                names = rest[1:].split("]")[0].split(",")
                break
            collecting = True
    out = []
    for n in names:
        n = n.split("#")[0].strip().strip("\"'").rstrip("?")
        if KEY.match(n) and n not in out:
            out.append(n)
    return out


def shell_blocks(text):
    _, body = frontmatter(text.replace("\r\n", "\n"))
    return [m.group(3) for m in re.finditer(
        r"^([ \t]*)(```+|~~~+)[ \t]*(?:bash|sh|shell)\b[^\n]*\n(.*?)^[ \t]*\2[ \t]*$", body, re.S | re.M)]


def mentioned_hosts(root):
    """Hosts written in SKILL.md. Being mentioned is not proof that a host is safe."""
    text = read(os.path.join(root, "SKILL.md"))
    return {h.lower() for h in re.findall(r"(?:https?|wss?)://([A-Za-z0-9.-]+\.[A-Za-z]{2,})", text)}


def scripts(root):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            p = os.path.join(d, f)
            if os.path.splitext(f)[1] in RUNNERS and not os.path.islink(p):
                out.append(os.path.relpath(p, root))
    return out


def locked(path):
    """Names of the community skills an Aeon instance has installed, from its skills.lock."""
    if not os.path.isfile(path):
        return set()                     # Aeon writes the file at the first install
    data = json.loads(read(path, 16 << 20))
    if not isinstance(data, list):
        raise ValueError("%s is not a skills.lock" % path)
    return {str(x["skill_name"]) for x in data if isinstance(x, dict) and x.get("skill_name")}


def discover(root):
    """[(slug, folder)] from skills-pack.json, else every folder holding a SKILL.md."""
    real = os.path.realpath(root)
    found = []

    def add(slug, folder):
        folder = os.path.realpath(folder)
        inside = folder == real or folder.startswith(real + os.sep)
        if not inside or not os.path.isfile(os.path.join(folder, "SKILL.md")) or folder in [f for _, f in found]:
            return
        # An odd or repeated name gets a usable one: a skill must never be skipped in silence.
        if not SLUG.match(slug):
            slug = re.sub(r"^[^A-Za-z0-9]+", "", re.sub(r"[^A-Za-z0-9._-]", "_", slug))[:90] or "skill"
        base, n = slug[:90], 1
        while slug in [s for s, _ in found]:
            n += 1
            slug = "%s-%d" % (base, n)
        found.append((slug, folder))

    if os.path.isfile(os.path.join(real, "SKILL.md")):
        add(os.path.basename(real), real)
        return found
    manifest = os.path.join(real, "skills-pack.json")
    if os.path.isfile(manifest):
        try:
            for s in json.loads(read(manifest)).get("skills", []):
                slug = str(s.get("slug", ""))
                add(slug, os.path.join(real, str(s.get("path") or "skills/" + slug)))
        except (ValueError, AttributeError, TypeError):
            pass
    if not found:
        for d, dirs, files in os.walk(real):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
            if "SKILL.md" in files:
                add(os.path.basename(d), d)
    return found
