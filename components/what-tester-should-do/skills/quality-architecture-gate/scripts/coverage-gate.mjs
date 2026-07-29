#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';

function parseArgs(argv) {
  const out = {};
  for (let i = 2; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg.startsWith('--')) {
      out[arg.slice(2)] = argv[i + 1];
      i += 1;
    }
  }
  return out;
}

function normalize(p) {
  return p.replaceAll('\\\\', '/').replaceAll('\\', '/');
}

function globToRegExp(glob) {
  const value = normalize(glob);
  let out = '^';
  for (let i = 0; i < value.length; i += 1) {
    const ch = value[i];
    if (ch === '*') {
      if (value[i + 1] === '*') {
        if (value[i + 2] === '/') {
          out += '(?:.*/)?';
          i += 2;
        } else {
          out += '.*';
          i += 1;
        }
      } else {
        out += '[^/]*';
      }
    } else if (ch === '?') {
      out += '[^/]';
    } else {
      out += /[.+^${}()|[\]\\]/.test(ch) ? `\\${ch}` : ch;
    }
  }
  out += '$';
  return new RegExp(out);
}

function matchesAny(file, patterns = []) {
  return patterns.some((p) => globToRegExp(p).test(file));
}

function emptyMetric() {
  return { total: 0, covered: 0, skipped: 0, pct: 100 };
}

function emptySummary() {
  return {
    lines: emptyMetric(),
    statements: emptyMetric(),
    functions: emptyMetric(),
    branches: emptyMetric(),
  };
}

function addMetric(target, metric) {
  target.total += Number(metric?.total ?? 0);
  target.covered += Number(metric?.covered ?? 0);
  target.skipped += Number(metric?.skipped ?? 0);
  target.pct = target.total === 0 ? 100 : Number(((target.covered / target.total) * 100).toFixed(2));
}

function addSummary(target, summary) {
  for (const key of ['lines', 'statements', 'functions', 'branches']) {
    addMetric(target[key], summary[key]);
  }
}

function printSummary(name, summary, thresholds) {
  let failed = false;
  console.log(`\n[${name}]`);
  for (const key of ['lines', 'statements', 'functions', 'branches']) {
    const pct = Number(summary[key]?.pct ?? 100);
    const threshold = Number(thresholds?.[key] ?? 0);
    const ok = pct >= threshold;
    failed ||= !ok;
    console.log(`${ok ? 'PASS' : 'FAIL'} ${key.padEnd(10)} ${pct.toFixed(2)}% >= ${threshold}%`);
  }
  return failed;
}

const args = parseArgs(process.argv);
if (!args.summary || !args.config) {
  console.error('Usage: node coverage-gate.mjs --summary coverage/coverage-summary.json --config config/quality-gate.example.json');
  process.exit(2);
}

const summaryPath = path.resolve(args.summary);
const configPath = path.resolve(args.config);
if (!fs.existsSync(summaryPath) || !fs.existsSync(configPath)) {
  console.error('Coverage summary or config file not found.');
  process.exit(2);
}

const raw = JSON.parse(fs.readFileSync(summaryPath, 'utf8'));
const config = JSON.parse(fs.readFileSync(configPath, 'utf8')).coverage;
const files = Object.entries(raw)
  .filter(([name]) => name !== 'total')
  .map(([name, value]) => [normalize(path.relative(process.cwd(), name)), value])
  .filter(([name]) => !matchesAny(name, config.exclude ?? []));

let failed = false;
const total = emptySummary();
for (const [, value] of files) addSummary(total, value);
failed ||= printSummary('total', total, config.total ?? {});

for (const group of config.groups ?? []) {
  const groupSummary = emptySummary();
  const matched = files.filter(([name]) => matchesAny(name, group.include ?? []));
  for (const [, value] of matched) addSummary(groupSummary, value);
  console.log(`Matched files: ${matched.length}`);
  failed ||= printSummary(group.name, groupSummary, group.thresholds ?? {});
}

if (config.executableThresholds) {
  const defaultExecutableExclude = ['**/*.d.ts', '**/types.ts', '**/index.ts'];
  const executableExclude = config.executableExclude ?? defaultExecutableExclude;
  const executableFiles = files.filter(([name]) => !matchesAny(name, executableExclude));
  const excludedCount = files.length - executableFiles.length;

  const totalExecutable = emptySummary();
  for (const [, value] of executableFiles) addSummary(totalExecutable, value);
  const statementsPct = Number(totalExecutable.statements?.pct ?? 100);
  console.log(`\nexecutable coverage: ${statementsPct.toFixed(2)}% (excluded ${excludedCount} declaration files)`);
  failed ||= printSummary('executable/total', totalExecutable, config.executableThresholds.total ?? {});

  for (const group of config.executableThresholds.groups ?? []) {
    const groupSummary = emptySummary();
    const matched = executableFiles.filter(([name]) => matchesAny(name, group.include ?? []));
    for (const [, value] of matched) addSummary(groupSummary, value);
    console.log(`Matched executable files: ${matched.length}`);
    failed ||= printSummary(`executable/${group.name}`, groupSummary, group.thresholds ?? {});
  }
}

if (failed) {
  console.error('\nCoverage gate failed.');
  process.exit(1);
}
console.log('\nCoverage gate passed.');
