// Runs skills/build/workflows/build.js offline with stubbed agents.
// Usage: node build_harness.js <script> <scenario json>; prints {result, calls, logs} as JSON.
// scenario.start: what the start runner returns (the script's start JSON); null makes the runner fail.
// scenario.gateFails: {T1: 2} fails T1 at its first two gates. scenario.gateError: a refusal from the first gate.
const fs = require('fs')

const scenario = JSON.parse(process.argv[3])
const source = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const calls = []
const logs = []
const fails = { ...(scenario.gateFails || {}) }

async function agent(prompt, opts = {}) {
  calls.push({ label: opts.label, phase: opts.phase, effort: opts.effort, model: opts.model, prompt })
  const [kind, who] = String(opts.label).split(':')
  if ((scenario.fail || []).includes(opts.label)) throw new Error('stub failure')
  if (kind === 'start') return scenario.start
  if (kind === 'impl' || kind === 'fix') {
    const blocked = (scenario.blocked || []).includes(opts.label)
    return { status: blocked ? 'blocked' : 'done', files: [], rulings: [`${opts.label} decided X because Y; cost if wrong Z`], note: blocked ? 'cannot' : '' }
  }
  if (kind === 'gate' || kind === 'regate') {
    if (scenario.gateError && kind === 'gate') return { ok: false, error: scenario.gateError, results: [], passed: [], failed: [], stray: [] }
    const ids = prompt.match(/--tasks (\S+)/)[1].split(',')
    const results = ids.map((task) => {
      const failed = (fails[task] || 0) > 0
      if (failed) fails[task] -= 1
      return failed
        ? { task, status: 'fail', commit: null, exit: 1, reason: 'exit 1', log: `run/logs/${task}.log` }
        : { task, status: 'pass', commit: 'c0ffee' + task, exit: 0, log: `run/logs/${task}.log` }
    })
    const failed = results.filter((r) => r.status === 'fail').map((r) => r.task)
    return { ok: !failed.length, results, failed, passed: ids.filter((t) => !failed.includes(t)), stray: scenario.stray || [] }
  }
  if (kind === 'review') return { package_error: '', suite_exit: 0, suite_last_line: 'OK', commits: 3, findings: 1, declined: 0 }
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
