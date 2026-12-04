export const meta = {
  name: 'vafer-eval',
  description: 'Run every prepared cell of a bench folder once, in one parallel wave, and retry a failed cell once',
  whenToUse: 'Started by the vafer:eval skill, which passes the args object that vafer_eval.py prep printed.',
  phases: [
    { title: 'Run', detail: 'one agent per cell, all in parallel, each at its own effort and model' },
    { title: 'Retry', detail: 'one more agent for each cell that failed or wrote nothing' },
  ],
}

const A = args && typeof args === 'object' ? args : {}
const missing = ['run', 'python', 'cells'].filter((k) => !A[k] || (k === 'cells' && (!Array.isArray(A.cells) || !A.cells.length)))
if (missing.length) return { ok: false, error: 'missing args: ' + missing.join(', ') }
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
const web = A.web === true
const script = A.script ? slash(A.script) : "<this skill's folder>/scripts/vafer_eval.py"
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
  const cell = `${run}/cells/${id}`
  return `You carry out one task in the folder ${cell}.
1. Run this command first: ${mark(id, 'start')}
   It prints one JSON line and prepares the folder.
2. Read ${cell}/TASK.md and do exactly what it says.
3. Work only inside ${cell}: read and write files there and nowhere else. Do not open the other folders next to it.
${web ? '4. You may use web tools when the task needs them.' : '4. Do not use web tools (web search, web fetch, a browser); everything you need is in the folder.'}
5. When the files are written, run: ${mark(id, 'end')}
Then reply through the structured output: written true when every file TASK.md asks for exists, the files you wrote, and a one-sentence note when something stopped you.`
}

let agents = 0
const go = async (cell, label) => {
  agents += 1
  const opts = { label, phase: label.startsWith('re') ? 'Retry' : 'Run', schema: REPORT, effort: EFFORTS.includes(cell.effort) ? cell.effort : 'medium' }
  if (cell.model) opts.model = cell.model
  try {
    return await agent(prompt(cell.id), opts)
  } catch (e) {
    log(`${label} failed: ${String((e && e.message) || e).slice(0, 160)}`)
    return null
  }
}
const good = (r) => Boolean(r && r.written)

phase('Run')
log(`${A.cells.length} cells in one wave${web ? ', web tools allowed' : ''}`)
const first = await parallel(A.cells.map((c) => () => go(c, 'run:' + c.id)))
const again = A.cells.filter((c, i) => !good(first[i]))
const lost = []
if (again.length) {
  phase('Retry')
  log(`retrying once: ${again.map((c) => c.id).join(', ')}`)
  const second = await parallel(again.map((c) => () => go(c, 'rerun:' + c.id)))
  again.forEach((c, i) => {
    if (!good(second[i])) lost.push(c.id)
  })
  if (lost.length) log(`lost after a retry: ${lost.join(', ')}`)
}

return { ok: true, run, cells: A.cells.length, lost, agents, score: SCORE }
