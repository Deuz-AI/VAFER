// Runs skills/eval/workflows/eval.js offline with stubbed agents.
// Usage: node eval_harness.js <script> <scenario json>; prints {result, calls, logs} as JSON.
// scenario.args: the Workflow args. scenario.fail: labels whose agent throws (run:c02, rerun:c02).
// scenario.empty: labels whose agent reports that it wrote nothing (judge:j01 too).
// scenario.runner: what the agent labelled pairs returns (default {ok: true, judges: [], pairs: 0}).
const fs = require('fs')

const scenario = JSON.parse(process.argv[3])
const source = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const calls = []
const logs = []
const phases = []
let open = 0
let widest = 0

async function agent(prompt, opts = {}) {
  const display = opts.label
  const [id, action] = display.split(' · ')
  const role = id.startsWith('J') ? 'judge' : 'run'
  opts.label = !action ? 'pairs' : (/Retry|tekrarla|yeniden/.test(action) ? 're' : '') + role + ':' + id.toLowerCase()
  calls.push({ display, label: opts.label, phase: opts.phase, effort: opts.effort, model: opts.model, schema: opts.schema, prompt })
  open += 1
  widest = Math.max(widest, open)
  await new Promise((r) => setTimeout(r, 5))
  open -= 1
  if ((scenario.fail || []).includes(opts.label)) throw new Error('stub failure')
  if (opts.label === 'pairs') return scenario.runner || { ok: true, judges: [], pairs: 0 }
  const empty = (scenario.empty || []).includes(opts.label)
  return { written: !empty, files: empty ? [] : ['out.md'], note: empty ? 'nothing written' : '' }
}
const parallel = (thunks) => Promise.all(thunks.map((t) => t().catch(() => null)))
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const body = new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'phase', 'log', 'budget', 'workflow', source + '\n;return undefined')
body(scenario.args, agent, parallel, null, (p) => phases.push(p), (m) => logs.push(m), { total: null }, null)
  .then((result) => console.log(JSON.stringify({ result, calls, logs, phases, widest })))
  .catch((e) => {
    console.error(e)
    process.exit(1)
  })
