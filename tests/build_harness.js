// Runs skills/build/workflows/build.js offline and plays its agents.
// Usage: node build_harness.js <script> <scenario json>; prints {result, calls, logs} as JSON.
// Labels in a scenario: start, impl:T1, fix:T1 (second attempt), redo:T1 (an attempt after its review rejected T1), record:T1 (the runner that settles an attempt),
// check:T1, review, correct (the one fix of its findings), record:R1, recheck (the review of that fix).
//   fail: [label]        the agent dies; in integration mode after the command it was told to run
//   none: [label]        an implementer that ends without running the gate
//   rejects: {T1: 1}     the first reviews of T1, one or more, say met false
// Without edits every answer is made up:
//   start                what the start runner returns; null makes the runner fail
//   gateFails: {T1: 2}   T1 fails its first two gates; R1 is the correction.   redoFails: the same after a rejection.   refused: {label: message}   a command exited 2
//   recorded: [T1]       the ledger holds a pass for T1 when the runner asks.   recordError: message
//   recordStray: [file]  changes that the script names when the runner asks
//   stray, review, recheck   fields for the answers of implementers and of the two reviewers
// With edits the real script runs: the commands come from the prompts and from the briefs they print.
//   edits: {T1: {file: text}, R1: {...}}, or a list with one such object per attempt. The agent of R1
//          makes the attempts of its list itself, as its brief says
//   evidence: criteria for review.json.   findings: those of the first review.   litter: {label: file}   an undeclared file left after the gate
const fs = require('fs')
const path = require('path')
const { spawnSync } = require('child_process')

const scenario = JSON.parse(process.argv[3])
const source = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const calls = []
const logs = []
const fails = { ...(scenario.gateFails || {}) }
const redoFails = { ...(scenario.redoFails || {}) }
const checks = {}
const attempts = {}
const listed = (key, label) => (scenario[key] || []).includes(label)
const ROLE = { impl: 'implement', fix: 'implement', redo: 'implement', check: 'check', review: 'review', correct: 'fix', recheck: 'review' }

// What this review of a task has against it, or '' when it accepts it.
function objection(who) {
  checks[who] = (checks[who] || 0) + 1
  return checks[who] <= ((scenario.rejects || {})[who] || 0) ? `${who} lacks point ${checks[who]}` : ''
}

// The first line of a prompt or brief that calls this command of the script, without the launcher.
function commandIn(text, command) {
  const marker = `vafer_build.py" ${command} `
  const line = text.split('\n').find((s) => s.includes(marker))
  if (!line) throw new Error('missing command ' + command)
  return [...line.split(marker)[1].matchAll(/"([^"]*)"|(\S+)/g)].map((m) => m[1] ?? m[2])
}

function briefCommand(kind, who, prompt) {
  const [run, role, ...rest] = commandIn(prompt, 'brief')
  const wanted = who && who !== 'R1' ? `--task ${who}` : ''
  if (role !== ROLE[kind] || rest.join(' ') !== wanted) throw new Error(`wrong brief for ${kind} ${who}: ${role} ${rest.join(' ')}`)
  return [run, role, ...rest]
}

function runScript(command, tokens) {
  const { repo, script } = scenario.args
  const proc = spawnSync(scenario.python, [script, command, ...tokens], { cwd: repo, encoding: 'utf8' })
  if (![0, 1, 2].includes(proc.status)) throw new Error(proc.stdout + proc.stderr)
  const text = proc.stdout.replace(/\r\n/g, '\n')
  return { code: proc.status, text, json: command === 'brief' && !proc.status ? null : JSON.parse(text) }
}

// Integration mode substitutes fixture edits and review observations only.
function integrationStep(kind, who, prompt, call) {
  const { repo } = scenario.args
  const follow = (text, command) => runScript(command, commandIn(text, command))
  if (kind === 'start') return follow(prompt, 'start').json
  if (kind === 'record') return follow(prompt, 'gate').json
  const brief = runScript('brief', briefCommand(kind, who, prompt))
  const error = brief.json && brief.json.error
  call.brief = brief.text
  if (kind === 'check') {
    if (error) return { met: false, error }
    const against = objection(who)
    const found = (re) => brief.text.match(re)[1]
    const red = fs.readFileSync(found(/without the change: (.+-removed\.log)$/m), 'utf8').trim().split('\n').pop()
    const review = { task: who, commit: found(/^Commit: (\w+)$/m), independent: true, reviewer: 'fixture', met: !against,
      red, evidence: against || 'checked fixture assertions' }
    fs.writeFileSync(found(/^- Write (.+-review\.json) /m), JSON.stringify(review))
    const { pending_reviews: open } = follow(brief.text, 'status').json
    return against ? { met: false, reason: against } : { met: !open.includes(who) }
  }
  if (kind === 'review' || kind === 'recheck') {
    const nothing = { suite_exit: null, suite_last_line: '', findings: 0, declined: 0, verdict: 'INCOMPLETE', to_fix: 0 }
    if (error) return { ...nothing, package_error: error }
    const pkg = follow(brief.text, 'package').json
    if (pkg.error) return { ...nothing, package_error: pkg.error }
    const proof = Object.fromEntries(Object.keys(pkg.proof.weak).map((t) => [t, { met: true, evidence: 'read the test of ' + t }]))
    const findings = (kind === 'review' && scenario.findings) || []
    const record = { head: pkg.head, criteria: scenario.evidence || {}, proof, findings, declined: [] }
    fs.writeFileSync(brief.text.match(/Write (.+review\.json)$/m)[1], JSON.stringify(record))
    const report = follow(brief.text, 'status').json
    return { ...nothing, package_error: '', suite_exit: pkg.suite.exit, suite_last_line: pkg.suite.last_line,
      findings: findings.length, verdict: report.result, to_fix: report.to_fix }
  }
  if (error) return { gate: 'refused', reason: error, stray: [], rulings: [] }
  const all = [].concat(scenario.edits[who])
  const edit = () => {
    attempts[who] = (attempts[who] || 0) + 1
    for (const [name, data] of Object.entries(all[attempts[who] - 1])) {
      const file = path.resolve(repo, name)
      if (path.relative(repo, file).startsWith('..') || !brief.text.includes(name)) throw new Error(name)
      fs.mkdirSync(path.dirname(file), { recursive: true })
      fs.writeFileSync(file, data)
    }
  }
  edit()
  if (listed('none', call.label)) return { gate: 'none', reason: '', stray: [], rulings: [] }
  let gate = follow(brief.text, 'gate')
  while (kind === 'correct' && gate.code === 1 && attempts[who] < all.length) {
    edit()
    gate = follow(brief.text, 'gate')
  }
  const litter = (scenario.litter || {})[call.label]
  if (litter) fs.writeFileSync(path.join(repo, litter), 'x')
  if (listed('fail', call.label)) throw new Error('stub failure')
  const [result] = gate.json.results || [{}]
  return { gate: ['pass', 'fail', 'refused'][gate.code], reason: gate.json.error || result.reason || '', stray: gate.json.stray || [], rulings: [] }
}

const PHASES = { 'Prepare the workspace': 'start', 'Implement the plan': 'impl', 'Repair failed checks': 'fix',
  'Review risky changes': 'check', 'Review the branch': 'review', 'Fix review findings': 'correct' }

async function agent(prompt, opts = {}) {
  const display = opts.label
  const [first, action] = display.split(' · ')
  if (!PHASES[opts.phase]) throw new Error('unexpected phase ' + opts.phase)
  let kind = /^(Record the result|Sonucu)/.test(action || '') ? 'record' : PHASES[opts.phase]
  if (kind === 'fix' && /^(Answer|İncelemeye)/.test(action)) kind = 'redo'
  if (kind === 'correct' && /^(Record|Düzeltmenin)/.test(display)) kind = 'record'
  if (kind === 'correct' && /^(Review|Düzeltmeyi)/.test(display)) kind = 'recheck'
  const who = action ? first : opts.phase === 'Fix review findings' && kind !== 'recheck' ? 'R1' : ''
  const label = who && kind !== 'correct' ? kind + ':' + who : kind
  const call = { display, label, phase: opts.phase, effort: opts.effort, model: opts.model, prompt }
  calls.push(call)
  if (scenario.edits) return integrationStep(kind, who, prompt, call)
  if (ROLE[kind]) briefCommand(kind, who, prompt)
  if (listed('fail', label)) throw new Error('stub failure')
  if (kind === 'start') return scenario.start
  const refusal = (scenario.refused || {})[label]
  if (kind === 'check') {
    if (refusal) return { met: false, error: refusal }
    const against = objection(who)
    return { met: !against, reason: against }
  }
  if (kind === 'review' || kind === 'recheck') {
    return { package_error: '', suite_exit: 0, suite_last_line: 'OK', findings: 1, declined: 0, verdict: 'PASS', to_fix: 0, ...scenario[kind] }
  }
  if (kind === 'record') {
    if (scenario.recordError) return { ok: false, error: scenario.recordError }
    const tokens = commandIn(prompt, 'gate')
    const task = tokens.includes('--fix') ? 'R1' : tokens[tokens.indexOf('--blocked') + 1]
    const pass = listed('recorded', task)
    return { ok: pass, results: [{ task, status: pass ? 'pass' : 'fail', reason: pass ? '' : 'implementer blocked' }], stray: scenario.recordStray || [] }
  }
  const rulings = [`${label} decided X because Y; cost if wrong Z`]
  if (refusal) return { gate: 'refused', reason: refusal, stray: [], rulings }
  if (listed('none', label)) return { gate: 'none', reason: 'ran out of ideas', stray: [], rulings }
  const left = kind === 'redo' ? redoFails : fails
  const failed = (left[who] || 0) > 0
  if (failed) left[who] -= 1
  return { gate: failed ? 'fail' : 'pass', reason: failed ? 'exit 1' : '', stray: scenario.stray || [], rulings }
}
const parallel = (thunks) => Promise.all(thunks.map((t) => t().catch(() => null)))
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const body = new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'phase', 'log', 'budget', 'workflow', source + '\n;return undefined')
body(scenario.args, agent, parallel, null, () => {}, (m) => logs.push(m), { total: null }, null)
  .then((result) => console.log(JSON.stringify({ result, calls, logs })))
  .catch((e) => {
    console.error(e)
    process.exit(1)
  })
