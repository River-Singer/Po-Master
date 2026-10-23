#!/usr/bin/env node

import assert from 'node:assert/strict'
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
  console.log('[render-final-report.test] PASS')
} finally {
  fs.rmSync(temporaryRoot, { recursive: true, force: true })
}
