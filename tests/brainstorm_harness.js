// Runs skills/brainstorm/workflows/brainstorm.js offline with stubbed agents.
// Usage: node brainstorm_harness.js <script> <scenario json>; prints {result, calls, logs} as JSON.
const fs = require('fs')

const scenario = JSON.parse(process.argv[3])
const source = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const calls = []
const logs = []
const perAgent = scenario.perAgent || 2

async function agent(prompt, opts = {}) {
  const display = opts.label
  const [id] = display.split(' · ')
  const score = {'Değeri puanla':'value','Uygulanabilirliği puanla':'feasibility','Özgünlüğü puanla':'novelty'}
  opts.label = opts.phase === 'Explore perspectives' ? 'idea:' + id : opts.phase === 'Combine ideas' ? 'build:' + id
    : opts.phase === 'Present the shortlist' ? 'write' : /^Rate |puanla$/.test(display) ? 'judge:' + (score[display] || display.slice(5)) : 'curate'
  calls.push({ display, label: opts.label, phase: opts.phase, effort: opts.effort, model: opts.model, prompt })
  const [kind, who] = String(opts.label).split(':')
  if ((scenario.fail || []).includes(opts.label) || (scenario.fail || []).includes(kind)) throw new Error('stub failure')
  if (kind === 'idea' || kind === 'build') {
    return { ideas: Array.from({ length: perAgent }, (_, i) => ({ title: `${kind} ${who}.${i + 1}`, pitch: `pitch of ${kind} ${who}.${i + 1}` })) }
  }
  if (kind === 'curate') {
    // the pool is numbered in the prompt; merge the pairs the scenario names (renamed "merged <n>"), leave out the dropped
    // ones, put the numbers in "twice" into a second group as well, add the "extra" groups as given and rename themes by "names"
    const raw = [...prompt.matchAll(/^(\d+)\. (.+?) — (.+)$/gm)].map((m) => ({ n: Number(m[1]) }))
    const merged = new Map((scenario.merge || []).map(([keep, gone]) => [gone, keep]))
    const dropped = new Set(scenario.drop || [])
    const kept = raw.filter((x) => !merged.has(x.n) && !dropped.has(x.n))
    const groups = kept.map((x) => {
      const from = [x.n, ...[...merged].filter(([, keep]) => keep === x.n).map(([gone]) => gone)]
      return from.length > 1 ? { from, title: `merged ${x.n}` } : { from }
    })
    const size = Math.ceil(groups.length / (scenario.split || 2))
    const names = scenario.names || []
    const themes = ['A', 'B', 'C', 'D'].slice(0, scenario.split || 2).map((t, i) => ({ name: names[i] || 'Theme ' + t, groups: groups.slice(i * size, (i + 1) * size) }))
    themes[1].groups.push(...(scenario.twice || []).map((n) => ({ from: [n] })), ...(scenario.extra || []).map((from) => ({ from })))
    return { themes }
  }
  if (kind === 'judge') {
    const ids = [...prompt.matchAll(/^(\d+)\. /gm)].map((m) => Number(m[1]))
    const table = (scenario.scores || {})[who] || {}
    const scores = ids.filter((id) => !(scenario.skip || []).includes(id)).map((id) => ({ id, score: table[id] || 3, why: table[id] === 5 ? 'strong' : undefined }))
    return (scenario.top || {})[who] ? { scores, top: scenario.top[who] } : { scores }
  }
  if (kind === 'write') {
    // report what a faithful writer would have written under "All ideas", unless the scenario says otherwise
    const all = prompt.split('with the total out of 15:\n')[1].split('\n\nWrite ')[0].split('\n')
    const written = scenario.written || { ideas: all.filter((l) => l.startsWith('- ')).length, themes: all.filter((l) => !l.startsWith('- ')).length }
    return { summary: 'Summary.', picks: [{ title: 'P', line: 'L' }], bold: [], written }
  }
  throw new Error('unexpected label ' + opts.label)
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
