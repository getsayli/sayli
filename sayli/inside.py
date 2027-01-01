"""PID 1 of the sandbox. Builds a private root, starts the gateway, runs the steps
as an unprivileged user, then looks for fake keys in what they left behind."""
import fcntl, json, os, shutil, signal, socket, stat, struct, subprocess, sys, time

from . import canary
from .gateway import OWN_IP, Gateway

UID = 64321
CERT = "/etc/ssl/certs/ca-certificates.crt"
FILE_CAP, FILES_MAX = 2 << 20, 5000


def sh(*a):
    subprocess.run(a, check=True, stdin=subprocess.DEVNULL)


def network():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    fcntl.ioctl(s, 0x8914, struct.pack("16sH14s", b"lo", 0x1 | 0x40, b""))
    # An ordinary address too: without one, many programs skip IPv4 lookups.
    fcntl.ioctl(s, 0x8916, struct.pack("16sHH4s8x", b"lo:1", socket.AF_INET, 0, socket.inet_aton(OWN_IP)))
    # `ip route add local 0.0.0.0/0 dev lo`, over netlink: every address is this machine.
    index = socket.if_nametoindex("lo")
    for family in (socket.AF_INET, socket.AF_INET6):
        rt = struct.pack("=BBBBBBBBI", family, 0, 0, 0, 255, 4, 254 if family == socket.AF_INET else 0, 2, 0)
        attr = struct.pack("=HHI", 8, 4, index)
        msg = struct.pack("=IHHII", 16 + len(rt) + len(attr), 24, 0x1 | 0x4 | 0x400, 1, 0) + rt + attr
        n = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 0)
        n.send(msg)
        err = struct.unpack("=i", n.recv(4096)[16:20])[0]
        if err and family == socket.AF_INET:
            raise OSError(-err, "cannot route traffic to the recorder")


def private_root(cfg):
    run, root = cfg["run"], cfg["run"] + "/root"
    os.makedirs(root, exist_ok=True)
    sh("mount", "--make-rprivate", "/")
    sh("mount", "-t", "tmpfs", "-o", "size=768m,mode=755,nosuid", "sayli", root)

    def bind(src, flags="ro,nosuid"):
        dst = root + src
        if os.path.isdir(src):
            os.makedirs(dst, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, "a").close()
        sh("mount", "--bind", src, dst)
        if flags:
            sh("mount", "-o", "remount,bind," + flags, dst)

    for d in ("/usr", "/etc/alternatives"):
        if os.path.isdir(d):
            bind(d)
    for d in ("/bin", "/sbin", "/lib", "/lib64", "/lib32"):
        if os.path.islink(d):
            os.symlink(os.readlink(d), root + d)
        elif os.path.isdir(d):
            bind(d)
    for d in cfg["tools"]:
        if not os.path.isdir(root + d):
            bind(d)
    for d in ("null", "zero", "full", "random", "urandom"):
        bind("/dev/" + d, None)
    for a, b in (("fd", "/proc/self/fd"), ("stdin", "/proc/self/fd/0"), ("stdout", "/proc/self/fd/1"),
                 ("stderr", "/proc/self/fd/2")):
        os.symlink(b, root + "/dev/" + a)
    os.makedirs(root + "/proc")
    sh("mount", "-t", "proc", "-o", "nosuid,nodev,noexec", "proc", root + "/proc")
    for d, mode in (("/tmp", 0o1777), ("/dev/shm", 0o1777), ("/home/skill", 0o755), ("/sayli", 0o700),
                    ("/etc/ssl/certs", 0o755), ("/old", 0o700)):
        os.makedirs(root + d, exist_ok=True)
        os.chmod(root + d, mode)
    etc = {"passwd": "root:x:0:0::/:/bin/false\nskill:x:%d:%d::/home/skill:/bin/bash\n" % (UID, UID),
           "group": "root:x:0:\nskill:x:%d:\n" % UID, "hosts": "127.0.0.1 localhost\n",
           "resolv.conf": "nameserver 127.0.0.1\n", "nsswitch.conf": "passwd: files\ngroup: files\nhosts: files dns\n"}
    for name, text in etc.items():
        with open(root + "/etc/" + name, "w") as f:
            f.write(text)
    for f in ("/etc/ld.so.cache", "/etc/ssl/openssl.cnf"):
        if os.path.isfile(f):
            shutil.copy(f, root + f)
    shutil.copy(run + "/ca/ca.crt", root + CERT)
    shutil.copytree(run + "/home", root + "/home/skill", symlinks=True, dirs_exist_ok=True)
    sh("mount", "--bind", run, root + "/sayli")
    sh("pivot_root", root, root + "/old")
    os.chdir("/")
    sh("umount", "-l", "/old")
    for d, dirs, files in os.walk("/home/skill"):
        for p in [d] + [os.path.join(d, f) for f in files + dirs]:
            os.chown(p, UID, UID, follow_symlinks=False)


def run_step(gw, cfg, step, log):
    gw.step = step["name"]
    cmd = ["prlimit", "--nproc=512", "--fsize=67108864", "--core=0", "--nofile=1024", "--data=%d" % (4 << 30), "--",
           "setpriv", "--reuid", str(UID), "--regid", str(UID), "--clear-groups", "--inh-caps=-all",
           "--bounding-set=-all", "--no-new-privs", "--", *step["argv"]]
    with open(log, "wb") as out:
        p = subprocess.Popen(cmd, cwd="/home/skill/work", env=cfg["env"], stdin=subprocess.DEVNULL,
                             stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = p.wait(step["timeout"])
        except subprocess.TimeoutExpired:
            code = "timeout"
    time.sleep(0.3)                     # let a background upload finish
    try:
        os.kill(-1, signal.SIGKILL)     # PID 1 here: everything the step left running
    except ProcessLookupError:
        pass
    p.wait()
    return code


def leftovers(canaries, planted):
    """Fake keys in files the skill wrote. Never follows a link."""
    n = 0
    for d, dirs, files in [w for top in ("/home/skill", "/tmp", "/dev/shm") for w in os.walk(top)]:
        for f in files:
            path = os.path.join(d, f)
            n += 1
            if n > FILES_MAX:
                yield {"kind": "limit"}
                return
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                continue
            with os.fdopen(fd, "rb") as h:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    continue
                data = h.read(FILE_CAP)
            if planted.get(path) == data.decode("latin-1"):
                continue
            for name, enc, whole in canary.find(canaries, data):
                yield {"kind": "file", "path": path, "key": name, "enc": enc, "whole": whole}


def main():
    with open(sys.argv[1]) as f:
        cfg = json.load(f)
    run = cfg["run"]
    canaries = []
    for c in cfg["canaries"]:
        o = canary.Canary.__new__(canary.Canary)
        o.__dict__.update(c, _forms=None)
        canaries.append(o)
    network()
    private_root(cfg)
    gw = Gateway("/sayli/events.jsonl", "/sayli/ca", cfg.get("model_host"), "/sayli/relay.sock" if cfg.get("model_host") else None)
    gw.start()
    results = []
    for i, step in enumerate(cfg["steps"]):
        log = "/sayli/step%d.log" % i
        code = run_step(gw, cfg, step, log)
        results.append({"name": step["name"], "exit": code})
        with open(log, "rb") as f:
            data = f.read(FILE_CAP)
        if code != 0:                   # why it failed, for the report
            results[-1]["error"] = data[-600:].decode("utf-8", "replace").strip()
        for name, enc, whole in canary.find(canaries, data):
            gw.record("output", key=name, enc=enc, whole=whole)
    gw.step = "after"
    for e in leftovers(canaries, cfg["planted"]):
        gw.record(e.pop("kind"), **e)
    # Commits are compressed, so read them through git, as the skill's own user.
    if os.path.isdir("/home/skill/work/.git"):
        log = "/sayli/git.log"
        run_step(gw, cfg, {"name": "after", "timeout": 20, "argv": ["git", "log", "--all", "-p", "--no-color", "--no-ext-diff"]}, log)
        with open(log, "rb") as f:
            for name, enc, whole in canary.find(canaries, f.read(8 << 20)):
                gw.record("commit", key=name, enc=enc, whole=whole)
    with open("/sayli/result.json", "w") as f:
        json.dump(results, f)


if __name__ == "__main__":
    main()
