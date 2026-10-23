#!/usr/bin/env node

import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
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

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;')
}

function statusLabel(status) {
  const labels = {
    PASS: '通过',
    CONDITIONAL_PASS: '有条件通过',
    FAIL: '不通过',
    UNVERIFIED: '无法判定',
    WARN: '警告',
    WARNING: '警告',
    NOT_RUN: '未执行',
    NOT_APPLICABLE: '不适用',
    PENDING: '待确认',
    CONFIRMED: '已确认',
    IN_PROGRESS: '执行中',
    BLOCKED: '阻塞',
    SKIPPED_BY_CONFIRMATION: '用户未选择',
  }
  return labels[status] ?? status ?? '未知'
}

function statusClass(status) {
  if (status === 'PASS') return 'pass'
  if (status === 'CONDITIONAL_PASS' || status === 'WARN' || status === 'WARNING' || status === 'PENDING' || status === 'IN_PROGRESS') return 'warn'
  if (status === 'FAIL') return 'fail'
  return 'neutral'
}

function fmtPercent(value) {
  return typeof value === 'number' ? `${value.toFixed(1)}%` : '—'
}

function rows(items, renderer, emptyMessage = '暂无数据') {
  if (!Array.isArray(items) || items.length === 0) {
    return `<tr><td colspan="6" class="empty">${escapeHtml(emptyMessage)}</td></tr>`
  }
  return items.map(renderer).join('\n')
}

function fmtMetrics(metrics) {
  if (!metrics || typeof metrics !== 'object' || Array.isArray(metrics)) return '-'
  const entries = Object.entries(metrics)
  if (entries.length === 0) return '-'
  return entries.map(([key, value]) => {
    if (value && typeof value === 'object') return `${escapeHtml(key)}=${escapeHtml(JSON.stringify(value))}`
    return `${escapeHtml(key)}=${escapeHtml(value)}`
  }).join('；')
}

function renderHtml(data) {
  const project = data.project ?? {}
  const execution = data.execution ?? {}
  const lifecycle = data.lifecycle ?? {}
  const scopeConfirmation = lifecycle.scopeConfirmation ?? {}
  const testScope = data.testScope ?? {}
  const categories = Array.isArray(testScope.categories) ? testScope.categories : []
  const businessCases = testScope.businessCases ?? {}
  const decision = data.decision ?? {}
  const counts = data.counts ?? {}
  const coverage = data.coverage ?? {}
  const gates = Array.isArray(data.gates) ? data.gates : []
  const topIssues = Array.isArray(data.topIssues) ? data.topIssues : []
  const unverified = Array.isArray(data.unverified) ? data.unverified : []
  const performanceReport = data.performanceReport ?? {}
  const perfSections = Array.isArray(performanceReport.sections) ? performanceReport.sections : []
  const controlDataFlow = data.controlDataFlow ?? {}
  const controlDataFlowStatic = controlDataFlow.static ?? {}
  const controlDataFlowRuntime = controlDataFlow.runtimeConfirmation ?? {}
  const controlDataFlowBlindspots = Array.isArray(controlDataFlowStatic.blindspots) ? controlDataFlowStatic.blindspots : []

  const generatedAt = execution.completedAt || new Date().toISOString()
  const title = `${project.name || '前端项目'}质量与架构验收报告`

  return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>${escapeHtml(title)}</title>
  <style>
    :root { color-scheme: light; --bg:#f5f7fb; --card:#fff; --text:#172033; --muted:#65708a; --line:#dfe4ee; --pass:#087a55; --warn:#9a6700; --fail:#b42318; --neutral:#596579; }
    * { box-sizing: border-box; }
    body { margin:0; font-family: Inter, "Segoe UI", "PingFang SC", "Microsoft YaHei", Arial, sans-serif; color:var(--text); background:var(--bg); line-height:1.55; }
    main { max-width:1200px; margin:0 auto; padding:32px 24px 64px; }
    header { background:linear-gradient(135deg,#111827,#25324a); color:white; border-radius:18px; padding:30px; box-shadow:0 16px 40px rgba(17,24,39,.16); }
    h1 { margin:0 0 8px; font-size:30px; }
    h2 { margin:0 0 16px; font-size:20px; }
    h3 { margin:0 0 10px; font-size:16px; }
    p { margin:0; }
    .meta { display:flex; flex-wrap:wrap; gap:8px 18px; margin-top:16px; color:#d9e0ec; font-size:13px; }
    .decision { display:flex; align-items:flex-start; justify-content:space-between; gap:20px; margin-top:22px; }
    .decision-copy { max-width:820px; }
    .badge { display:inline-flex; align-items:center; border-radius:999px; padding:6px 12px; font-weight:700; font-size:13px; }
    .badge.pass { color:#d1fae5; background:rgba(6,95,70,.62); }
    .badge.warn { color:#fef3c7; background:rgba(146,64,14,.62); }
    .badge.fail { color:#fee2e2; background:rgba(153,27,27,.68); }
    .badge.neutral { color:#e5e7eb; background:rgba(75,85,99,.7); }
    .summary { margin-top:10px; font-size:17px; }
    .stage { margin-top:8px; font-size:14px; color:#d9e0ec; }
    .grid { display:grid; gap:16px; }
    .grid-4 { grid-template-columns:repeat(4,minmax(0,1fr)); }
    .grid-3 { grid-template-columns:repeat(3,minmax(0,1fr)); }
    .section { margin-top:22px; }
    .card { background:var(--card); border:1px solid var(--line); border-radius:15px; padding:20px; box-shadow:0 5px 18px rgba(23,32,51,.05); }
    .metric { font-size:28px; font-weight:800; margin-top:6px; }
    .label { color:var(--muted); font-size:13px; }
    .p0 { color:var(--fail); } .p1 { color:#c2410c; } .p2 { color:var(--warn); } .p3 { color:var(--neutral); }
    table { width:100%; border-collapse:collapse; font-size:13px; }
    th, td { text-align:left; padding:11px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
    th { color:#3f4b61; background:#f8fafc; font-weight:700; }
    tr:last-child td { border-bottom:none; }
    .status { font-weight:700; white-space:nowrap; }
    .status.pass { color:var(--pass); } .status.warn { color:var(--warn); } .status.fail { color:var(--fail); } .status.neutral { color:var(--neutral); }
    .empty { text-align:center; color:var(--muted); padding:24px; }
    .pill { display:inline-block; border-radius:999px; padding:2px 8px; font-size:12px; font-weight:700; background:#eef2f7; }
    .issue-title { font-weight:700; }
    .small { color:var(--muted); font-size:12px; }
    .note { color:var(--muted); font-size:13px; margin-top:10px; }
    footer { margin-top:24px; text-align:center; color:var(--muted); font-size:12px; }
    @media (max-width:900px) { .grid-4,.grid-3 { grid-template-columns:repeat(2,minmax(0,1fr)); } .decision { flex-direction:column; } }
    @media (max-width:560px) { main { padding:16px 12px 40px; } header { padding:22px; } .grid-4,.grid-3 { grid-template-columns:1fr; } h1 { font-size:24px; } table { display:block; overflow:auto; } }
    @media print { body { background:white; } main { max-width:none; padding:0; } header,.card { box-shadow:none; break-inside:avoid; } .section { break-inside:avoid; } }
  </style>
</head>
<body>
<main>
  <header>
    <h1>${escapeHtml(title)}</h1>
    <p>前端质量、架构边界、测试覆盖、API 职责、性能体验与发布门禁综合汇报</p>
    <div class="meta">
      <span>分支：${escapeHtml(project.branch || '—')}</span>
      <span>提交：${escapeHtml(project.commit || '—')}</span>
      <span>版本：${escapeHtml(project.version || '—')}</span>
      <span>环境：${escapeHtml(project.environment || '—')}</span>
      <span>完成时间：${escapeHtml(generatedAt)}</span>
    </div>
    <div class="decision">
      <div class="decision-copy">
        <span class="badge ${statusClass(decision.status)}">${escapeHtml(statusLabel(decision.status))}</span>
        <p class="summary">${escapeHtml(decision.summary || '尚未形成最终结论。')}</p>
        <p class="stage">可进入阶段：${escapeHtml(decision.releaseStage || '不可放行')}</p>
      </div>
    </div>
  </header>

  <section class="section grid grid-3">
    <div class="card"><div class="label">生命周期阶段</div><div class="metric" style="font-size:18px">${escapeHtml(lifecycle.phase || 'PRE_TEST_ANALYSIS')}</div></div>
    <div class="card"><div class="label">范围确认</div><div class="metric" style="font-size:18px"><span class="status ${statusClass(scopeConfirmation.status)}">${escapeHtml(statusLabel(scopeConfirmation.status || 'PENDING'))}</span></div></div>
    <div class="card"><div class="label">范围版本</div><div class="metric">${Number(lifecycle.scopeVersion || 0)}</div></div>
  </section>

  <section class="section card">
    <h2>本次测试类别与子范围</h2>
    <table>
      <thead><tr><th>ID</th><th>测试类别</th><th>是否确认</th><th>状态</th><th>确认子范围</th><th>执行统计</th></tr></thead>
      <tbody>
        ${rows(categories, item => `<tr><td><span class="pill">${escapeHtml(item.id || '—')}</span></td><td>${escapeHtml(item.name || '')}</td><td>${item.selected ? '是' : '否'}</td><td><span class="status ${statusClass(item.status)}">${escapeHtml(statusLabel(item.status || 'NOT_RUN'))}</span></td><td>${escapeHtml((item.subScopes || []).join('；') || '—')}</td><td>候选 ${Number(item.candidate || 0)} / 确认 ${Number(item.confirmed || 0)} / 执行 ${Number(item.executed || 0)} / 通过 ${Number(item.passed || 0)} / 失败 ${Number(item.failed || 0)} / 阻塞 ${Number(item.blocked || 0)} / 排除 ${Number(item.skipped || 0)}</td></tr>`, '尚未建立测试类别范围')}
      </tbody>
    </table>
    <p class="note">BUSINESS 用例：候选 ${Number(businessCases.candidate || 0)}，确认 ${Number(businessCases.confirmed || 0)}，执行 ${Number(businessCases.executed || 0)}，通过 ${Number(businessCases.passed || 0)}，失败 ${Number(businessCases.failed || 0)}，阻塞 ${Number(businessCases.blocked || 0)}，未运行 ${Number(businessCases.notRun || 0)}，排除 ${Number(businessCases.excluded || 0)}。</p>
  </section>

  <section class="section grid grid-4">
    <div class="card"><div class="label">P0 阻断</div><div class="metric p0">${Number(counts.p0 || 0)}</div></div>
    <div class="card"><div class="label">P1 高风险</div><div class="metric p1">${Number(counts.p1 || 0)}</div></div>
    <div class="card"><div class="label">P2 一般问题</div><div class="metric p2">${Number(counts.p2 || 0)}</div></div>
    <div class="card"><div class="label">P3 改进建议</div><div class="metric p3">${Number(counts.p3 || 0)}</div></div>
  </section>

  <section class="section card">
    <h2>质量门禁</h2>
    <table>
      <thead><tr><th>门禁</th><th>状态</th><th>结果</th><th>证据</th></tr></thead>
      <tbody>
        ${rows(gates, gate => `<tr><td>${escapeHtml(gate.name || '未命名')}</td><td><span class="status ${statusClass(gate.status)}">${escapeHtml(statusLabel(gate.status))}</span></td><td>${escapeHtml(gate.details || gate.summary || '')}</td><td>${escapeHtml(gate.evidence || '—')}</td></tr>`, '尚未记录质量门禁')}
      </tbody>
    </table>
  </section>

  <section class="section grid grid-3">
    <div class="card"><h3>架构边界</h3><span class="status ${statusClass(data.architecture?.status)}">${escapeHtml(statusLabel(data.architecture?.status))}</span><p class="note">${escapeHtml(data.architecture?.summary || '暂无结论')}</p></div>
    <div class="card"><h3>API 与前后端职责</h3><span class="status ${statusClass(data.apiBoundary?.status)}">${escapeHtml(statusLabel(data.apiBoundary?.status))}</span><p class="note">${escapeHtml(data.apiBoundary?.summary || '暂无结论')}</p></div>
    <div class="card"><h3>性能与用户体验</h3><span class="status ${statusClass(data.performanceUx?.status)}">${escapeHtml(statusLabel(data.performanceUx?.status))}</span><p class="note">${escapeHtml(data.performanceUx?.summary || '暂无结论')}</p></div>
  </section>

  <section class="section card">
    <h2>性能报告 (Performance Report)</h2>
    <div style="margin-bottom:12px">
      <span class="status ${statusClass(performanceReport.status)}">${escapeHtml(statusLabel(performanceReport.status || 'NOT_RUN'))}</span>
      <span class="note" style="margin-left:8px">${escapeHtml(performanceReport.summary || '尚未执行性能测试。')}</span>
    </div>
    <table>
      <thead><tr><th>章节</th><th>状态</th><th>指标</th><th>说明</th></tr></thead>
      <tbody>
        ${rows(perfSections, item => `<tr><td><strong>${escapeHtml(item.title || item.id || '-')}</strong></td><td><span class="status ${statusClass(item.status)}">${escapeHtml(statusLabel(item.status || 'NOT_RUN'))}</span></td><td>${fmtMetrics(item.metrics)}</td><td>${escapeHtml(item.summary || '')}</td></tr>`, '尚未建立性能测试章节')}
      </tbody>
    </table>
    <p class="note">性能预算按页类型差异化（performance-budget.yaml）；分层性能责任见 31-performance-protocol（app/platform/api/domain/feature/shared）。Bundle 分析可由 scan_frontend_performance.py 采集 dist/ 产物；浏览器运行 / 内存 / 大数据 / 网络需接入 Playwright / Lighthouse / Chrome DevTools Protocol 等工具。NOT_RUN 不计入通过率。</p>
  </section>

  <section class="section card">
    <h2>覆盖率</h2>
    <div class="grid grid-3">
      <div><div class="label">Lines</div><div class="metric">${fmtPercent(coverage.lines)}</div></div>
      <div><div class="label">Statements</div><div class="metric">${fmtPercent(coverage.statements)}</div></div>
      <div><div class="label">Functions</div><div class="metric">${fmtPercent(coverage.functions)}</div></div>
      <div><div class="label">Branches</div><div class="metric">${fmtPercent(coverage.branches)}</div></div>
      <div><div class="label">Changed Lines</div><div class="metric">${fmtPercent(coverage.changedLines)}</div></div>
      <div><div class="label">Changed Branches</div><div class="metric">${fmtPercent(coverage.changedBranches)}</div></div>
    </div>
  </section>

  <section class="section card">
    <h2>控件数据流审计</h2>
    <div style="margin-bottom:12px">
      <span class="status ${statusClass(controlDataFlow.status)}">${escapeHtml(statusLabel(controlDataFlow.status || 'NOT_RUN'))}</span>
      <span class="note" style="margin-left:8px">${escapeHtml(controlDataFlow.summary || '尚未执行控件数据流审计。')}</span>
    </div>
    <p class="note">静态 proven 只表示配置分母内结构链闭合，不表示用户旅程运行成功；runtime 未执行时保持未验证。</p>
    <h3 style="margin-top:16px">CONTROL_DATA_FLOW_STATIC（ARCH）</h3>
    <table>
      <thead><tr><th>状态</th><th>候选</th><th>确认</th><th>执行</th><th>Proven</th><th>Broken / Unknown / N/A</th><th>证据</th></tr></thead>
      <tbody><tr><td><span class="status ${statusClass(controlDataFlowStatic.status)}">${escapeHtml(statusLabel(controlDataFlowStatic.status || 'NOT_RUN'))}</span></td><td>${Number(controlDataFlowStatic.candidate || 0)}</td><td>${Number(controlDataFlowStatic.confirmed || 0)}</td><td>${Number(controlDataFlowStatic.executed || 0)}</td><td>${Number(controlDataFlowStatic.proven || 0)}</td><td>${Number(controlDataFlowStatic.broken || 0)} / ${Number(controlDataFlowStatic.unknown || 0)} / ${Number(controlDataFlowStatic.notApplicable || 0)}</td><td>${escapeHtml(controlDataFlowStatic.evidence || '—')}</td></tr></tbody>
    </table>
    <h3 style="margin-top:16px">CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION（SMOKE/BUSINESS）</h3>
    <table>
      <thead><tr><th>状态</th><th>候选</th><th>确认</th><th>执行</th><th>通过</th><th>失败 / 阻塞 / 未运行</th><th>证据</th></tr></thead>
      <tbody><tr><td><span class="status ${statusClass(controlDataFlowRuntime.status)}">${escapeHtml(statusLabel(controlDataFlowRuntime.status || 'NOT_RUN'))}</span></td><td>${Number(controlDataFlowRuntime.candidate || 0)}</td><td>${Number(controlDataFlowRuntime.confirmed || 0)}</td><td>${Number(controlDataFlowRuntime.executed || 0)}</td><td>${Number(controlDataFlowRuntime.passed || 0)}</td><td>${Number(controlDataFlowRuntime.failed || 0)} / ${Number(controlDataFlowRuntime.blocked || 0)} / ${Number(controlDataFlowRuntime.notRun || 0)}</td><td>${escapeHtml(controlDataFlowRuntime.evidence || '—')}</td></tr></tbody>
    </table>
    <h3 style="margin-top:16px">静态盲区与所需补证</h3>
    <table>
      <thead><tr><th>control_ref</th><th>原因</th><th>所需 runtime probe</th></tr></thead>
      <tbody>${rows(controlDataFlowBlindspots, item => `<tr><td>${escapeHtml(item.controlRef || item.control_ref || '—')}</td><td>${escapeHtml(item.reason || '')}</td><td>${escapeHtml(item.requiredProbe || item.required_probe || '')}</td></tr>`, '无已记录盲区，或尚未执行静态审计')}</tbody>
    </table>
  </section>

  <section class="section card">
    <h2>P0/P1 核心问题</h2>
    <table>
      <thead><tr><th>ID</th><th>级别</th><th>问题</th><th>影响</th><th>Owner</th><th>最小修复</th></tr></thead>
      <tbody>
        ${rows(topIssues.filter(issue => ['P0','P1'].includes(issue.severity)), issue => `<tr><td>${escapeHtml(issue.id || '—')}</td><td><span class="pill">${escapeHtml(issue.severity || '—')}</span></td><td><span class="issue-title">${escapeHtml(issue.title || '')}</span></td><td>${escapeHtml(issue.impact || '')}</td><td>${escapeHtml(issue.owner || '待确认')}</td><td>${escapeHtml(issue.fix || '')}</td></tr>`, '无 P0/P1 问题，或尚未完成检查')}
      </tbody>
    </table>
  </section>

  <section class="section card">
    <h2>未验证项</h2>
    <table>
      <thead><tr><th>项目</th><th>原因</th><th>风险</th><th>所需证据</th></tr></thead>
      <tbody>
        ${rows(unverified, item => `<tr><td>${escapeHtml(item.item || item.name || '')}</td><td>${escapeHtml(item.reason || '')}</td><td>${escapeHtml(item.risk || '')}</td><td>${escapeHtml(item.requiredEvidence || item.evidence || '')}</td></tr>`, '无未验证项')}
      </tbody>
    </table>
  </section>

  <footer>
    完整技术结果见 <strong>result-check.md</strong>；本报告由 report-data.json 生成，所有结论必须与技术报告一致。
  </footer>
</main>
</body>
</html>`
}

// P6-2 (PM-OUT-01): the report-data contract is checked before rendering, so
// a version label is a contract, not decoration.
export const SUPPORTED_SCHEMA_VERSIONS = new Set(['1.1'])

export function assertShape(data) {
  const problems = []
  const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value)
  if (!isObject(data)) return ['report-data 必须是 JSON 对象']
  if (!SUPPORTED_SCHEMA_VERSIONS.has(String(data.schemaVersion))) {
    problems.push(`schemaVersion ${JSON.stringify(data.schemaVersion)} 不受支持（支持：${[...SUPPORTED_SCHEMA_VERSIONS].join(', ')}）`)
  }
  if (!isObject(data.lifecycle) || typeof data.lifecycle.phase !== 'string' || !data.lifecycle.phase) problems.push('缺少 lifecycle.phase')
  if (!isObject(data.testScope) || !Array.isArray(data.testScope.categories)) problems.push('缺少 testScope.categories[]')
  if (!isObject(data.decision) || typeof data.decision.status !== 'string' || !data.decision.status) problems.push('缺少 decision.status')
  for (const key of ['p0', 'p1', 'p2', 'p3']) {
    if (!isObject(data.counts) || typeof data.counts[key] !== 'number') problems.push(`缺少 counts.${key}（数字）`)
  }
  for (const key of ['static', 'runtimeConfirmation']) {
    if (!isObject(data.controlDataFlow) || !isObject(data.controlDataFlow[key])) problems.push(`缺少 controlDataFlow.${key}`)
  }
  return problems
}

// P6-1 (PM-OUT-02): the invocation receipt the index reads, written by the
// script instead of by hand.  Role files come from report-data.artifacts.
const RESULT_BY_STATUS = {
  PASS: 'passed',
  CONDITIONAL_PASS: 'needs_review',
  FAIL: 'blocked',
  BLOCKED: 'blocked',
  UNVERIFIED: 'needs_review',
  NOT_APPLICABLE: 'not_applicable',
}

function sha256File(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')
}

export function buildInvocation({ reportDir, inputFile, data, taskId, reviewRange, repositoryRevision, generatedAt, supersedes }) {
  const artifacts = data.artifacts ?? {}
  const report = String(artifacts.resultCheck || 'result-check.md')
  const summary = String(artifacts.finalReport || 'final-report.html')
  const hashes = {}
  for (const name of [report, summary]) {
    const file = path.join(reportDir, name)
    if (!fs.existsSync(file)) throw new Error(`invocation 角色文件不存在: ${name}`)
    hashes[name] = sha256File(file)
  }
  return {
    schema_version: 1,
    document_type: 'role-skill-invocation',
    skill_id: 'quality-architecture-gate',
    owner_component: 'what-tester-should-do',
    task_id: taskId,
    review_range: reviewRange,
    repository_revision: repositoryRevision,
    generated_at: generatedAt,
    authority: 'snapshot',
    result: RESULT_BY_STATUS[data.decision?.status] ?? 'needs_review',
    source_digest: sha256File(inputFile),
    artifact_sha256: hashes,
    artifact_roles: { report, summary },
    supersedes: supersedes ?? [],
  }
}

function main() {
  const args = parseArgs(process.argv.slice(2))
  const input = path.resolve(String(args.input || 'report-data.json'))
  const output = path.resolve(String(args.output || path.join(path.dirname(input), 'final-report.html')))

  if (!fs.existsSync(input)) {
    console.error(`[render-final-report] 输入文件不存在: ${input}`)
    process.exit(2)
  }

  let data
  try {
    data = JSON.parse(fs.readFileSync(input, 'utf8'))
  } catch (error) {
    console.error(`[render-final-report] JSON 读取失败: ${error.message}`)
    process.exit(2)
  }

  const problems = assertShape(data)
  if (problems.length > 0) {
    if (!args.lenient) {
      console.error(`[render-final-report] report-data 形状不合契约（exit 3；旧报告可加 --lenient）:\n- ${problems.join('\n- ')}`)
      process.exit(3)
    }
    console.error(`[render-final-report] 警告（--lenient）: report-data 形状不合契约:\n- ${problems.join('\n- ')}`)
  }

  fs.mkdirSync(path.dirname(output), { recursive: true })
  fs.writeFileSync(output, renderHtml(data), 'utf8')
  console.log(`[render-final-report] 已生成: ${output}`)

  if (args['finalize-invocation']) {
    const missing = ['task-id', 'review-range', 'repository-revision'].filter(key => typeof args[key] !== 'string' || !args[key])
    if (missing.length > 0) {
      console.error(`[render-final-report] --finalize-invocation 需要 ${missing.map(key => `--${key}`).join(' ')}`)
      process.exit(2)
    }
    const reportDir = path.dirname(input)
    let invocation
    try {
      invocation = buildInvocation({
        reportDir,
        inputFile: input,
        data,
        taskId: args['task-id'],
        reviewRange: args['review-range'],
        repositoryRevision: args['repository-revision'],
        generatedAt: typeof args['generated-at'] === 'string' ? args['generated-at'] : new Date().toISOString(),
      })
    } catch (error) {
      console.error(`[render-final-report] ${error.message}`)
      process.exit(2)
    }
    const target = path.join(reportDir, 'invocation.json')
    fs.writeFileSync(target, `${JSON.stringify(invocation, null, 2)}\n`, 'utf8')
    console.log(`[render-final-report] 已生成: ${target}`)
  }
}

const invokedDirectly = process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))
if (invokedDirectly) main()
