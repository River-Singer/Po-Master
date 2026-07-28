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

function walk(dir, extensions, result = []) {
  if (!fs.existsSync(dir)) return result;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (['node_modules', 'dist', 'build', 'coverage', '.git'].includes(entry.name)) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, extensions, result);
    else if (extensions.includes(path.extname(entry.name))) result.push(full);
  }
  return result;
}

function normalize(p) {
  return p.replaceAll('\\\\', '/').replaceAll('\\', '/');
}

function extractImports(text) {
  const imports = [];
  const patterns = [
    /\bimport\s+(?:[^'";]+?\s+from\s+)?['"]([^'"]+)['"]/g,
    /\bexport\s+[^'";]+?\s+from\s+['"]([^'"]+)['"]/g,
    /\bimport\(\s*['"]([^'"]+)['"]\s*\)/g,
    /\brequire\(\s*['"]([^'"]+)['"]\s*\)/g,
  ];
  for (const re of patterns) {
    for (const match of text.matchAll(re)) imports.push(match[1]);
  }
  return imports;
}

function resolveImport(spec, importer, alias, projectRoot) {
  for (const [prefix, target] of Object.entries(alias ?? {})) {
    if (spec.startsWith(prefix)) return path.resolve(projectRoot, target, spec.slice(prefix.length));
  }
  if (spec.startsWith('.')) return path.resolve(path.dirname(importer), spec);
  return null;
}

function getLayer(file, sourceRoot, layers) {
  const rel = normalize(path.relative(sourceRoot, file));
  const first = rel.split('/')[0];
  return layers.includes(first) ? first : null;
}

function moduleKey(file, sourceRoot, layer) {
  const parts = normalize(path.relative(sourceRoot, file)).split('/');
  if (['domains', 'features'].includes(layer)) return parts.length > 1 ? `${layer}/${parts[1]}` : layer;
  if (layer === 'shared') return parts.length > 1 ? `${layer}/${parts[1]}` : layer;
  return layer;
}

function isPublicEntryImport(target, sourceRoot, targetLayer) {
  const rel = normalize(path.relative(sourceRoot, target));
  const parts = rel.split('/');
  if (!['domains', 'features', 'shared'].includes(targetLayer)) return true;
  if (parts.length < 2) return true;
  const rest = parts.slice(2).join('/');
  return rest === '' || rest === 'index' || rest === 'index.ts' || rest === 'index.js';
}

const args = parseArgs(process.argv);
if (!args.config) {
  console.error('Usage: node import-boundary-scan.mjs --config config/quality-gate.example.json [--root .]');
  process.exit(2);
}

const projectRoot = path.resolve(args.root ?? '.');
const config = JSON.parse(fs.readFileSync(path.resolve(args.config), 'utf8')).architecture;
const sourceRoot = path.resolve(projectRoot, config.sourceRoot ?? 'src');
const files = walk(sourceRoot, config.extensions ?? ['.ts', '.tsx', '.js', '.jsx', '.vue']);
const violations = [];

for (const file of files) {
  const sourceLayer = getLayer(file, sourceRoot, config.layers ?? []);
  if (!sourceLayer) continue;
  const text = fs.readFileSync(file, 'utf8');
  for (const spec of extractImports(text)) {
    const target = resolveImport(spec, file, config.alias ?? {}, projectRoot);
    if (!target) continue;
    const targetLayer = getLayer(target, sourceRoot, config.layers ?? []);
    if (!targetLayer) continue;
    const allowed = config.allowedDependencies?.[sourceLayer] ?? [];
    if (!allowed.includes(targetLayer)) {
      violations.push({ type: 'direction', file, spec, sourceLayer, targetLayer });
      continue;
    }

    const sourceModule = moduleKey(file, sourceRoot, sourceLayer);
    const targetModule = moduleKey(target, sourceRoot, targetLayer);
    const crossModule = sourceModule !== targetModule;
    if (crossModule && (config.publicEntryLayers ?? []).includes(targetLayer) && !isPublicEntryImport(target, sourceRoot, targetLayer)) {
      violations.push({ type: 'deep-import', file, spec, sourceLayer, targetLayer, targetModule });
    }
  }
}

if (violations.length === 0) {
  console.log(`PASS: scanned ${files.length} source files, no import boundary violations found.`);
  process.exit(0);
}

console.error(`FAIL: ${violations.length} import boundary violation(s).`);
for (const v of violations) {
  console.error(`- [${v.type}] ${normalize(path.relative(projectRoot, v.file))}: ${v.spec} (${v.sourceLayer} -> ${v.targetLayer})`);
}
console.error('\nNote: this is a regex-based static pre-scan. Review aliases, barrels, dynamic imports and semantic ownership manually.');
process.exit(1);
