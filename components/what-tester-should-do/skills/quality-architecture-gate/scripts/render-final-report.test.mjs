#!/usr/bin/env node

import assert from 'node:assert/strict'
import crypto from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const skillRoot = path.dirname(scriptDir)
const fixture = path.join(skillRoot, 'templates', 'report-data.example.json')
const temporaryRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'pomaster-cdf-report-'))
const output = path.join(temporaryRoot, 'final-report.html')

try {
  const result = spawnSync(process.execPath, [path.join(scriptDir, 'render-final-report.mjs'), '--input', fixture, '--output', output], {
    encoding: 'utf8',
  })
  assert.equal(result.status, 0, result.stderr || result.stdout)

  const html = fs.readFileSync(output, 'utf8')
  assert.match(html, /控件数据流审计/)
  assert.match(html, /CONTROL_DATA_FLOW_STATIC/)
  assert.match(html, /CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION/)
  assert.match(html, /静态 proven 只表示配置分母内结构链闭合/)
  assert.match(html, /未执行/)

  const cdfSection = html.slice(html.indexOf('<h2>控件数据流审计</h2>'), html.indexOf('<h2>P0\/P1 核心问题</h2>'))
  assert.doesNotMatch(cdfSection, /status pass/)

  // P6-2: the report-data shape is a contract (exit 3; --lenient warns and renders).
  const example = JSON.parse(fs.readFileSync(fixture, 'utf8'))
  const writeData = (name, value) => {
    const file = path.join(temporaryRoot, name)
    fs.writeFileSync(file, JSON.stringify(value), 'utf8')
    return file
  }
  const render = (file, ...extra) => spawnSync(process.execPath, [path.join(scriptDir, 'render-final-report.mjs'), '--input', file, '--output', path.join(temporaryRoot, 'shape.html'), ...extra], { encoding: 'utf8' })
  const noDecision = structuredClone(example)
  delete noDecision.decision
  const missing = render(writeData('no-decision.json', noDecision))
  assert.equal(missing.status, 3, missing.stderr)
  assert.match(missing.stderr, /decision\.status/)
  const future = structuredClone(example)
  future.schemaVersion = '9.9'
  const unsupported = render(writeData('future.json', future))
  assert.equal(unsupported.status, 3, unsupported.stderr)
  assert.match(unsupported.stderr, /schemaVersion/)
  const lenient = render(writeData('lenient.json', noDecision), '--lenient')
  assert.equal(lenient.status, 0, lenient.stderr)
  assert.match(lenient.stderr, /--lenient/)

  // P6-1: --finalize-invocation writes the receipt the index reads.
  const reportDir = path.join(temporaryRoot, 'invocation')
  fs.mkdirSync(reportDir)
  const data = structuredClone(example)
  data.artifacts = { ...data.artifacts, resultCheck: 'result-check.md', finalReport: 'final-report.html' }
  fs.writeFileSync(path.join(reportDir, 'report-data.json'), JSON.stringify(data), 'utf8')
  fs.writeFileSync(path.join(reportDir, 'result-check.md'), '# result\n', 'utf8')
  const incomplete = spawnSync(process.execPath, [path.join(scriptDir, 'render-final-report.mjs'), '--input', path.join(reportDir, 'report-data.json'), '--finalize-invocation', '--task-id', 'task-1'], { encoding: 'utf8' })
  assert.equal(incomplete.status, 2, incomplete.stderr)
  const finalized = spawnSync(process.execPath, [
    path.join(scriptDir, 'render-final-report.mjs'), '--input', path.join(reportDir, 'report-data.json'),
    '--finalize-invocation', '--task-id', 'task-1', '--review-range', 'base..head', '--repository-revision', 'abc123',
    '--generated-at', '2026-10-23T00:00:00Z',
  ], { encoding: 'utf8' })
  assert.equal(finalized.status, 0, finalized.stderr)
  const invocation = JSON.parse(fs.readFileSync(path.join(reportDir, 'invocation.json'), 'utf8'))
  for (const key of ['skill_id', 'owner_component', 'task_id', 'review_range', 'repository_revision', 'generated_at', 'authority', 'result', 'source_digest', 'artifact_sha256', 'artifact_roles', 'supersedes']) {
    assert.ok(key in invocation, key)
  }
  assert.deepEqual(invocation.artifact_roles, { report: 'result-check.md', summary: 'final-report.html' })
  const digest = file => crypto.createHash('sha256').update(fs.readFileSync(path.join(reportDir, file))).digest('hex')
  assert.equal(invocation.artifact_sha256['result-check.md'], digest('result-check.md'))
  assert.equal(invocation.artifact_sha256['final-report.html'], digest('final-report.html'))
  assert.equal(invocation.source_digest, digest('report-data.json'))
  assert.equal(invocation.authority, 'snapshot')
  console.log('[render-final-report.test] PASS')
} finally {
  fs.rmSync(temporaryRoot, { recursive: true, force: true })
}
