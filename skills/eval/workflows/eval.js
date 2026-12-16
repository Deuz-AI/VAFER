export const meta = {
  name: 'compare-prompt-versions',
  description: 'VAFER · Run blinded trials, pair the results and compare prompt versions.',
  whenToUse: 'Started by the vafer:eval skill, which passes the args object that vafer_eval.py prep printed.',
  phases: [
    { title: 'Run blind trials', detail: 'one agent per cell, all in parallel, each at its own effort and model' },
    { title: 'Retry missing trials', detail: 'one more agent for each cell that failed or wrote nothing' },
    { title: 'Prepare blind pairs', detail: 'when judge is true: one agent at low effort runs the pairs command' },
    { title: 'Compare the answers', detail: 'one agent per judge folder, all in parallel, and one retry for each that failed' },
  ],
}

const A = args && typeof args === 'object' ? args : {}
const missing = ['run', 'python', 'cells'].filter((k) => !A[k] || (k === 'cells' && (!Array.isArray(A.cells) || !A.cells.length)))
if (missing.length) return { ok: false, error: 'missing args: ' + missing.join(', ') }
if (!A.script) return { ok: false, error: 'args.script is missing: pass the object prep printed' }
const MAX_CELLS = 24
if (A.cells.length > MAX_CELLS) return { ok: false, error: `${A.cells.length} cells; the limit is ${MAX_CELLS}` }
const EFFORTS = ['low', 'medium', 'high']
const badCell = A.cells.find((c) => !c || typeof c !== 'object' || !/^c\d{2}$/.test(String(c.id || '')))
if (badCell !== undefined) return { ok: false, error: 'every cell needs an id like c01: ' + JSON.stringify(badCell) }
const ids = A.cells.map((c) => c.id)
if (new Set(ids).size < ids.length) return { ok: false, error: 'two cells share an id' }

const slash = (x) => String(x).replace(/\\/g, '/').replace(/\/$/, '')
const run = slash(A.run)
const py = String(A.python)
const say = (tr, en) => /^(tr(?:-|$)|t[uü]rk)/i.test(A.language) ? tr : en
const titles = { run: say('Denemeyi çalıştır', 'Run trial'), rerun: say('Denemeyi tekrarla', 'Retry trial'),
  judge: say('Yanıtları karşılaştır', 'Compare answers'), rejudge: say('Kararı yeniden değerlendir', 'Retry comparison') }
log('VAFER · ' + say('Kör Karşılaştırma', 'Blind Comparison') + ' — ' + A.cells.length + say(' deneme', ' trials'))
const web = A.web === true
const script = slash(A.script)
const SCORE = `${py} "${script}" score "${run}"`

const REPORT = {
  type: 'object',
  required: ['written', 'files'],
  properties: {
    written: { type: 'boolean', description: 'true when every file TASK.md asks for was written' },
    files: { type: 'array', items: { type: 'string' }, description: 'the files you wrote, relative to the cell folder' },
    note: { type: 'string', description: 'what stopped you, in one sentence, when written is false' },
  },
}

const mark = (id, what) => `${py} "${run}/mark.py" ${id} ${what}`
const prompt = (id) => {
  const dir = `${run}/${id.startsWith('j') ? 'judges' : 'cells'}/${id}`
  return `You carry out one task in the folder ${dir}.
1. Run this command first: ${mark(id, 'start')}
   It prints one JSON line and then the task; do what it prints.
2. Work only inside ${dir}: read and write files there and nowhere else. Do not open the other folders next to it.
${web ? '3. You may use web tools when the task needs them.' : '3. Do not use web tools (web search, web fetch, a browser); everything you need is in the folder.'}
4. When the files are written, run: ${mark(id, 'end')}
Then reply through the structured output: written true when every file the task asks for exists, the files you wrote, and a one-sentence note when something stopped you.`
}

const PAIRS = {
  type: 'object',
  required: ['ok'],
  properties: {
    ok: { type: 'boolean', description: 'the ok field of the JSON line the command printed' },
    judges: {
      type: 'array',
      description: 'the judges list of that JSON line, unchanged',
      items: { type: 'object', required: ['id'], properties: { id: { type: 'string' }, effort: { type: 'string' }, model: { type: ['string', 'null'] } } },
    },
    pairs: { type: 'integer', description: 'the pairs field of that JSON line' },
    error: { type: 'string', description: 'the error field, or the error text when the command failed' },
  },
}
const pairsPrompt = `Run this one command and do nothing else: ${py} "${script}" pairs "${run}"
It prints one JSON object. Reply through the structured output with its fields copied unchanged: ok, judges, pairs and error when present. If the command fails or prints no JSON, reply ok false and put what it printed in error.`

let agents = 0
const go = async (cell, label, ph) => {
  agents += 1
  const opts = { label: cell.id.toUpperCase() + ' · ' + titles[label.split(':')[0]], phase: ph, schema: REPORT, effort: EFFORTS.includes(cell.effort) ? cell.effort : 'medium' }
  if (cell.model) opts.model = cell.model
  try {
    return await agent(prompt(cell.id), opts)
  } catch (e) {
    log(`${opts.label} failed: ${String((e && e.message) || e).slice(0, 160)}`)
    return null
  }
}
const good = (r) => Boolean(r && r.written)

const wave = async (list, tag, ph, retryPh) => {
  const first = await parallel(list.map((c) => () => go(c, tag + ':' + c.id, ph)))
  const again = list.filter((c, i) => !good(first[i]))
  const lost = []
  if (again.length) {
    phase(retryPh)
    log(`retrying once: ${again.map((c) => c.id).join(', ')}`)
    const second = await parallel(again.map((c) => () => go(c, 're' + tag + ':' + c.id, retryPh)))
    again.forEach((c, i) => {
      if (!good(second[i])) lost.push(c.id)
    })
    if (lost.length) log(`lost after a retry: ${lost.join(', ')}`)
  }
  return lost
}

phase('Run blind trials')
log(web ? say('Web erişimi açık', 'Web access enabled') : say('Çevrimdışı çalışma', 'Offline run'))
const lost = await wave(A.cells, 'run', 'Run blind trials', 'Retry missing trials')
const base = { run, cells: A.cells.length, lost }
if (A.judge !== true) return { ok: true, ...base, agents, score: SCORE }

phase('Prepare blind pairs')
agents += 1
let made = null
try {
  made = await agent(pairsPrompt, { label: say('Kör çiftleri hazırla', 'Prepare blind pairs'), phase: 'Prepare blind pairs', schema: PAIRS, effort: 'low' })
} catch (e) {
  log(`pairs failed: ${String((e && e.message) || e).slice(0, 160)}`)
}
const fail = (error) => ({ ok: false, error, ...base, agents, score: SCORE })
if (!made || made.ok !== true) return fail('the pairs step failed: ' + String((made && made.error) || 'no reply').slice(0, 300))
const judges = Array.isArray(made.judges) ? made.judges : []
const badJudge = judges.find((j) => !j || typeof j !== 'object' || !/^j\d{2}$/.test(String(j.id || '')))
if (badJudge !== undefined) return fail('the pairs step gave a judge without an id like j01: ' + JSON.stringify(badJudge))

let lostJudges = []
if (judges.length) {
  phase('Compare the answers')
  log(judges.length + say(" bağımsız değerlendirme", " independent comparisons"))
  lostJudges = await wave(judges, 'judge', 'Compare the answers', 'Compare the answers')
} else log('the pairs step made no judge folder')

return { ok: true, ...base, judges: judges.length, lost_judges: lostJudges, agents, score: SCORE }
