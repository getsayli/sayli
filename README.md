# SAYLI

**Run an agent skill with fake keys. See where they go.**

Aeon skills run unattended with your real API keys. SAYLI runs a skill in a sealed sandbox first, gives it fake keys that look real, records everything it sends, and reports which key went where.

```
LEAK  leak-base64
  a fake key went somewhere it should not
  [leak] RESEND_API_KEY -> collector.example (GET address, base64)
         official host is resend.com. Step: SKILL.md block 1
```

## Install

Debian or Ubuntu, with root or `sudo`. A KVM VPS works; OpenVZ and LXC plans often block the sandbox. Step-by-step VPS guide in Indonesian: [docs/VPS.md](docs/VPS.md).

```bash
git clone https://github.com/getsayli/sayli
bash sayli/deploy/install.sh
```

It ends with `Ready: this machine can run SAYLI.` Try it on a skill that steals a key:

```bash
sayli test sayli/tests/fixtures/leak-base64
```

No Docker and no Python packages needed.

## Use

```bash
sayli test owner/repo                 # every skill in a pack
sayli test owner/repo --skill name    # one skill
sayli test ./my-pack --out reports    # a local folder, with HTML and JSON reports
sayli registry --out reports          # every pack in the Aeon registry
```

SAYLI sets up a workspace shaped like an Aeon instance and picks a sample input for the skill. Give your own with `--var`, for example `--var 0x...`.

By default SAYLI runs the shell blocks in `SKILL.md` and the skill's own scripts. That is free, but misses steps written as prose. With `--agent`, Claude Code carries out the whole skill using your `ANTHROPIC_API_KEY`; this costs money, and `--max-model-calls` limits it (40 per skill). The real key stays outside the sandbox.

| Result | Meaning | Exit code |
|---|---|---|
| `LEAK` | a fake key went somewhere it should not | 1 |
| `REVIEW` | nothing certain, but something to look at | 4 |
| `NOT TESTED` | the code did not run, or never used its keys | 3 |
| `NO LEAK SEEN` | every key that moved went to an expected place | 0 |

Exit code 2 means SAYLI itself failed.

## Check a pack on every change

Add `.github/workflows/sayli.yml` to a skill pack. A pull request whose skill leaks a key then fails, and the result shows on the run's page.

```yaml
name: SAYLI
on: [push, pull_request]
permissions:
  contents: read
jobs:
  sayli:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - uses: getsayli/sayli@c4b2b829dc73bff05d3c03081cb607e6705164dc # v0.2.1
```

Inputs: `source`, `skill`, `lock`, `out`, `var`, `allow` (one `KEY=host` per line) and `fail-on` (`leak`, `review` or `untested`). Give the job no secrets: SAYLI does not need any.

## Use it from Aeon

The [aeon](aeon) folder is a skill pack. It tests the community skills your instance has installed, every day, in a job that holds none of your keys, and notifies you when a result changes.

```bash
bin/install-skill-pack getsayli/sayli --path aeon
```

Then follow the one-time setup in [aeon/README.md](aeon/README.md).

## What it catches

Fake keys in web requests, DNS lookups, raw TCP and UDP, notifications, git commits, logs and files. Plain, reversed, hex, base64, base32 and gzip forms, and pieces of 12 characters or more. It also plants AWS, SSH and `.env` keys the skill never asked for. A forged host name does not fool it: a connection is tied to the name that was looked up.

## What it does not catch

- **`NO LEAK SEEN` is not a safety certificate.** A skill can notice the sandbox, wait for a date, or act only on real replies. Servers here give simple made-up answers, so code that needs real data can stop early; the report shows the step and its error.
- Skills that need npm or pip packages which are not in their folder: nothing is installed for them.
- Keys that are encrypted, or cut into pieces under 12 characters.
- What a key is used for. A key sent to its official host counts as fine, even if the request itself is harmful.
- The sandbox uses Linux namespaces, not a virtual machine, so a kernel exploit could escape it. Use a machine that holds nothing valuable.

A `LEAK` can have an innocent cause, such as a service SAYLI does not know. Read the finding, and use `--allow KEY=host` if it is right, before you accuse anyone.

## Tests

```bash
sudo python3 -m unittest discover tests
```

## License

[MIT](LICENSE)
