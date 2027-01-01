# SAYLI for Aeon

Community skills run unattended with your real API keys. This pack tests the ones you installed with fake keys, every day, and tells you when a result changes.

## Install

In your Aeon repository:

```bash
bin/install-skill-pack getsayli/sayli --path aeon
mkdir -p .github/workflows
cp skills/sayli-check/sayli.yml .github/workflows/sayli.yml
git add -A
git commit -m "Test community skills with SAYLI"
git push
```

Then set `enabled: true` for `sayli-check` in `diel-cloud.yml`. No keys are needed.

If you installed the pack from the dashboard, you still have to add `.github/workflows/sayli.yml` yourself: Aeon's token may not write workflow files.

## How it works

1. The `sayli` workflow runs daily at 05:20 UTC, and when a push to `main` or a pull request changes `skills/` or `skills.lock`. It tests only the skills in `skills.lock`, so Aeon's own skills are left out. The job has read access to the repository and no secrets.
2. The `sayli-check` skill reads that result at 06:50 UTC and notifies you if a skill's result changed.

GitHub does not start workflows for pull requests and pushes made with Aeon's default token. A pack installed that way is tested at the next daily run, or at once from **Actions > sayli > Run workflow**. Test a new pack before you enable its skills.

## Limits

- `NO LEAK SEEN` is not a safety certificate: a skill can notice the sandbox and behave.
- The free mode runs a skill's code, not the steps written as prose. Those skills show as `NOT TESTED`.
- The workflow fails on `LEAK`. A leak can have an innocent cause, so read the finding before you accuse anyone.

More in the [SAYLI README](https://github.com/getsayli/sayli#what-it-does-not-catch).
