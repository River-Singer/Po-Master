#!/usr/bin/env node

import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

function parseArgs(argv) {
  const args = {}
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i]
    if (!token.startsWith('--')) continue
    const key = token.slice(2)
    const value = argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[++i] : true
    args[key] = value
  }
  return args
}

function pad(value) {
  return String(value).padStart(2, '0')
}

function localTimestamp(date = new Date()) {
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}-${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`
}

function uniqueDirectory(basePath) {
  if (!fs.existsSync(basePath)) return basePath
  let index = 2
  while (fs.existsSync(`${basePath}-${pad(index)}`)) index += 1
  return `${basePath}-${pad(index)}`
}

const args = parseArgs(process.argv.slice(2))
const root = path.resolve(String(args.root || '.'))
const timestamp = String(args.timestamp || localTimestamp())

if (!/^\d{8}-\d{6}$/.test(timestamp)) {
  console.error('[create-report-output] --timestamp 必须为 YYYYMMDD-HHmmss')
  process.exit(2)
}

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const skillRoot = path.resolve(scriptDir, '..')
const outputRoot = path.join(root, 'outputs', 'skill-invocations')
const reportDir = uniqueDirectory(path.join(outputRoot, `${timestamp}-quality-architecture-gate`))
const evidenceDirs = ['logs', 'coverage', 'screenshots', 'network', 'artifacts']

fs.mkdirSync(reportDir, { recursive: true })
fs.mkdirSync(path.join(reportDir, 'planning'), { recursive: true })
for (const name of evidenceDirs) {
  fs.mkdirSync(path.join(reportDir, 'evidence', name), { recursive: true })
}

const reportTemplate = path.join(skillRoot, 'templates', 'frontend-quality-gate-report.md')
const dataTemplate = path.join(skillRoot, 'templates', 'report-data.example.json')
const planningTemplates = [
  ['pre-test-analysis.md', 'pre-test-analysis.md'],
  ['test-cases.md', 'test-cases.md'],
  ['test-scope-confirmation.md', 'test-scope-confirmation.md'],
]

const requiredTemplates = [reportTemplate, dataTemplate, ...planningTemplates.map(([source]) => path.join(skillRoot, 'templates', source))]
if (requiredTemplates.some(file => !fs.existsSync(file))) {
  console.error('[create-report-output] 缺少报告或 planning 模板，请确认 Skill 文件完整')
  process.exit(2)
}

const now = new Date().toISOString()
let markdown = fs.readFileSync(reportTemplate, 'utf8')
markdown = `<!-- 报告目录: ${path.relative(root, reportDir).replaceAll('\\', '/')} -->\n<!-- 创建时间: ${now} -->\n\n${markdown}`
fs.writeFileSync(path.join(reportDir, 'result-check.md'), markdown, 'utf8')

for (const [sourceName, targetName] of planningTemplates) {
  const source = path.join(skillRoot, 'templates', sourceName)
  const target = path.join(reportDir, 'planning', targetName)
  let content = fs.readFileSync(source, 'utf8')
  content = `<!-- 报告目录: ${path.relative(root, reportDir).replaceAll('\\', '/')} -->\n<!-- 创建时间: ${now} -->\n\n${content}`
  fs.writeFileSync(target, content, 'utf8')
}

const reportData = JSON.parse(fs.readFileSync(dataTemplate, 'utf8'))
reportData.project.path = root
reportData.execution.startedAt = now
reportData.artifacts.preTestAnalysis = 'planning/pre-test-analysis.md'
reportData.artifacts.testCases = 'planning/test-cases.md'
reportData.artifacts.scopeConfirmation = 'planning/test-scope-confirmation.md'
reportData.artifacts.resultCheck = 'result-check.md'
reportData.artifacts.finalReport = 'final-report.html'
reportData.artifacts.evidenceRoot = 'evidence/'
fs.writeFileSync(path.join(reportDir, 'report-data.json'), `${JSON.stringify(reportData, null, 2)}\n`, 'utf8')

const renderer = path.join(scriptDir, 'render-final-report.mjs')
const renderArgs = [renderer, '--input', path.join(reportDir, 'report-data.json'), '--output', path.join(reportDir, 'final-report.html')]
// P6-1: with task binding supplied, the renderer also writes invocation.json
// (re-run render-final-report.mjs --finalize-invocation after filling the report).
const binding = ['task-id', 'review-range', 'repository-revision']
if (binding.every(key => typeof args[key] === 'string' && args[key])) {
  renderArgs.push('--finalize-invocation', ...binding.flatMap(key => [`--${key}`, args[key]]))
}
const render = spawnSync(process.execPath, renderArgs, {
  encoding: 'utf8',
})

if (render.status !== 0) {
  console.error(render.stderr || render.stdout || '[create-report-output] HTML 生成失败')
  process.exit(render.status || 2)
}

console.log(reportDir)
