// Runs skills/build/workflows/build.js offline with stubbed agents.
// Usage: node build_harness.js <script> <scenario json>; prints {result, calls, logs} as JSON.
// scenario.start: what the start runner returns (the script's start JSON); null makes the runner fail.
// scenario.gateFails: {T1: 2} fails T1 at its first two gates. scenario.gateError: a refusal from the first gate.
const fs = require('fs')
const path = require('path')
const { spawnSync } = require('child_process')

const scenario = JSON.parse(process.argv[3])
const source = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const calls = []
const logs = []
const fails = { ...(scenario.gateFails || {}) }

// Integration mode substitutes fixture edits and review observations only.
// Run the real Python commands printed in the briefs, without a shell.
function integrationStep(kind, who, prompt) {
  const { repo, script, run } = scenario.args
  const invoke = (command) => {
    const marker = `"${script}" ${command} `
    const line = prompt.split('\n').find((s) => s.includes(marker))
    if (!line) throw new Error('missing command ' + command)
    const tokens = [...line.split(marker)[1].matchAll(/"([^"]+)"|(\S+)/g)].map((m) => m[1] || m[2])
    const proc = spawnSync(scenario.python, [script, command, ...tokens], { cwd: repo, encoding: 'utf8' })
    if (![0, 1].includes(proc.status)) throw new Error(proc.stdout + proc.stderr)
    return JSON.parse(proc.stdout)
  }
  if (kind === 'start') return invoke('start')
  if (kind === 'gate' || kind === 'regate') return invoke('gate')
  if (kind === 'check') {
    const ledger = fs.readFileSync(path.join(run, 'ledger.jsonl'), 'utf8').trim().split('\n').map(JSON.parse)
    const entry = ledger.reverse().find(e => e.task === who)
    const review = {task:who, commit:entry.commit, independent:true, reviewer:'fixture', met:true,
      red: 'fixture failing example', evidence: 'checked fixture assertions'}
    fs.writeFileSync(path.join(run, 'logs', who + '-review.json'), JSON.stringify(review))
    return {met: !invoke('status').pending_reviews.includes(who)}
  }
  if (kind === 'review') {
    const pkg = invoke('package')
    const record = { head: pkg.head, criteria: scenario.evidence, findings: [], declined: [] }
    fs.writeFileSync(path.join(run, 'review.json'), JSON.stringify(record))
    const report = invoke('status')
    return { package_error: '', suite_exit: pkg.suite.exit, verdict: report.result, findings: 0, declined: 0 }
  }
  const edits = scenario.edits[who]
  for (const [name, data] of Object.entries(edits)) {
    const file = path.resolve(repo, name)
    if (path.relative(repo, file).startsWith('..') || !prompt.includes(name)) throw new Error(name)
    fs.mkdirSync(path.dirname(file), { recursive: true })
    fs.writeFileSync(file, data)
    if (name.startsWith('tests/') && prompt.includes(who + '-red.log')) {
      const args = ['-m', 'unittest', 'discover', '-s', 'tests', '-p', path.basename(name)]
      const red = spawnSync(scenario.python, args, {cwd:repo, encoding:'utf8'})
      if (red.status !== 1 || !red.stderr.includes('FAILED')) throw new Error('missing failing test')
      fs.mkdirSync(path.join(run, 'logs'), {recursive:true})
      fs.writeFileSync(path.join(run, 'logs', who + '-red.log'), args.join(' ') + '\n' + red.stderr)
    }
  }
  return { status: 'done', files: Object.keys(edits), rulings: [] }
}

async function agent(prompt, opts = {}) {
  const display = opts.label
  const [id, action] = display.split(' · ')
  const role = { 'Prepare the workspace':'start', 'Implement the plan':'impl', 'Repair failed checks':'fix',
    'Test each change': /Rerun|tekrarla/.test(action) ? 'regate' : 'gate', 'Review risky changes':'check',
    'Review the branch':'review' }[opts.phase]
  opts.label = action ? role + ':' + id : role
  calls.push({ display, label: opts.label, phase: opts.phase, effort: opts.effort, model: opts.model, prompt })
  const [kind, who] = String(opts.label).split(':')
  if (scenario.edits) return integrationStep(kind, who, prompt)
  if ((scenario.fail || []).includes(opts.label)) throw new Error('stub failure')
  if (kind === 'check') return {met:true}
  if (kind === 'start') return scenario.start
  if (kind === 'impl' || kind === 'fix') {
    const blocked = (scenario.blocked || []).includes(opts.label)
    return { status: blocked ? 'blocked' : 'done', files: [], rulings: [`${opts.label} decided X because Y; cost if wrong Z`], note: blocked ? 'cannot' : '' }
  }
  if (kind === 'gate' || kind === 'regate') {
    if (scenario.gateError && kind === 'gate') return { ok: false, error: scenario.gateError, results: [], passed: [], failed: [], stray: [] }
    const ids = prompt.match(/--tasks (\S+)/)[1].split(',')
    const blocked = (prompt.match(/--blocked (\S+)/) || ['', ''])[1].split(',')
    const results = ids.map((task) => {
      const failed = blocked.includes(task) || (fails[task] || 0) > 0
      if (failed) fails[task] -= 1
      return failed
        ? { task, status: 'fail', commit: null, exit: 1, reason: 'exit 1', log: `run/logs/${task}.log` }
        : { task, status: 'pass', commit: 'c0ffee' + task, exit: 0, log: `run/logs/${task}.log` }
    })
    const failed = results.filter((r) => r.status === 'fail').map((r) => r.task)
    return { ok: !failed.length, results, failed, passed: ids.filter((t) => !failed.includes(t)), stray: scenario.stray || [] }
  }
  if (kind === 'review') return { package_error: '', suite_exit: 0, suite_last_line: 'OK', commits: 3, findings: 1, declined: 0, verdict: 'PASS', ...scenario.review }
  throw new Error('unexpected label ' + opts.label + ' ' + who)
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
