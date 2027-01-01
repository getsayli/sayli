#!/usr/bin/env node
// Reads the last result of the SAYLI workflow in this repo and says what changed.
// It never runs a skill: that happens in the workflow's own job, which holds no keys.
//
//   node report.mjs [--state FILE]
//
// Exit 0 report printed, 2 GitHub not reachable, 3 workflow not set up, 4 no run yet, 5 run without a report.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';

const RANK = ['LEAK', 'REVIEW', 'NOT TESTED', 'NO LEAK SEEN'];
const STALE_DAYS = 3;
const arg = name => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : undefined; };
const stop = (code, tag, text) => { console.error(`${tag}: ${text}`); process.exit(code); };
const gh = (...a) => execFileSync('gh', a, { encoding: 'utf8', maxBuffer: 32 << 20, stdio: ['ignore', 'pipe', 'pipe'] });
// The report quotes names chosen by a skill's author, and an agent reads this output.
// Only the characters a name or host needs get through, and never free text.
const plain = (s, n = 80) => String(s ?? '').replace(/[^A-Za-z0-9._:/-]+/g, '_').slice(0, n);

const repo = process.env.GITHUB_REPOSITORY || '';
if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) stop(2, 'SAYLI_NO_REPO', 'GITHUB_REPOSITORY is not set');

let runs;
try {
  runs = JSON.parse(gh('api', `repos/${repo}/actions/workflows/sayli.yml/runs?status=completed&per_page=20`)).workflow_runs;
} catch (e) {
  if (/404/.test(String(e.stderr))) stop(3, 'SAYLI_NOT_SET_UP', '.github/workflows/sayli.yml is not on the default branch');
  stop(2, 'SAYLI_GITHUB_DOWN', 'could not read the workflow runs');
}
// A pull request can change what its own run reports, so it does not count.
const run = (runs || []).find(r => ['schedule', 'push', 'workflow_dispatch'].includes(r.event));
if (!run) stop(4, 'SAYLI_NO_RUN', 'the workflow has not finished a run yet');

const url = `https://github.com/${repo}/actions/runs/${Number(run.id)}`;
const days = (Date.now() - Date.parse(run.created_at)) / 864e5;
if (!(days < STALE_DAYS)) {
  console.log(`SAYLI STALE\n\nThe last SAYLI test is ${Math.floor(days)} days old. GitHub may have paused the schedule: open the Actions tab and enable "sayli".\n\n${url}`);
  process.exit(0);
}

const dir = mkdtempSync(join(tmpdir(), 'sayli-'));
let results;
try {
  gh('run', 'download', String(Number(run.id)), '--repo', repo, '--name', 'sayli-report', '--dir', dir);
  results = JSON.parse(readFileSync(join(dir, readdirSync(dir).find(f => f.endsWith('.json'))), 'utf8')).results;
  if (!Array.isArray(results)) throw new Error('no results');
} catch {
  stop(5, 'SAYLI_NO_REPORT', `the last run left no report: ${url}`);
} finally {
  rmSync(dir, { recursive: true, force: true });
}

const now = {};
for (const r of results) {
  const bad = (r.findings || []).filter(f => f.level !== 'ok').map(f => `${plain(f.key || 'unknown', 60)} -> ${plain(f.where)}`);
  now[plain(r.skill)] = { verdict: RANK.includes(r.verdict) ? r.verdict : 'NOT TESTED', bad: [...new Set(bad)].sort() };
}
const file = arg('--state');
let before = {};
if (file && existsSync(file)) { try { before = JSON.parse(readFileSync(file, 'utf8')).skills || {}; } catch { /* start over */ } }
const changed = Object.keys(now).filter(k => JSON.stringify(now[k]) !== JSON.stringify(before[k]))
  .sort((a, b) => RANK.indexOf(now[a].verdict) - RANK.indexOf(now[b].verdict));
if (file) { mkdirSync(dirname(file), { recursive: true }); writeFileSync(file, JSON.stringify({ run: Number(run.id), skills: now }, null, 1) + '\n'); }

const count = RANK.map(v => `${Object.values(now).filter(x => x.verdict === v).length} ${v}`).join(', ');
const out = [changed.length ? 'SAYLI CHANGED' : 'SAYLI QUIET', '', `${Object.keys(now).length} community skills tested with fake keys: ${count}.`];
if (changed.length) out.push('');
for (const k of changed) {
  out.push(`- **${now[k].verdict}** \`${k}\`${before[k] && before[k].verdict !== now[k].verdict ? ` (was ${RANK.includes(before[k].verdict) ? before[k].verdict : 'unknown'})` : ''}`);
  for (const b of now[k].bad.slice(0, 5)) out.push(`  - \`${b}\``);
  if (now[k].bad.length > 5) out.push(`  - and ${now[k].bad.length - 5} more`);
}
out.push('', `Full result: ${url}`);
console.log(out.join('\n'));
