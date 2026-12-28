export const meta = {
  name: 'build-and-verify',
  description: 'VAFER · Implement the approved plan, check each task and review the finished branch.',
  whenToUse: 'Started by the vafer:build skill, which passes the plan, repo, run folder and script paths as args.',
  phases: [
    { title: 'Prepare the workspace', detail: 'lint the plan, create the branch, resume from the ledger' },
    { title: 'Implement the plan', detail: 'one agent per task writes it and runs the gate, which tests it with and without the change and commits' },
    { title: 'Repair failed checks', detail: 'one fresh agent for a task that failed its first gate or that its review sent back' },
    { title: 'Review risky changes', detail: 'check the task commit against its requirements; a rejected task is built and checked once more' },
    { title: 'Review the branch', detail: 'package the branch, run the suite, one reviewer reads the diff' },
    { title: 'Fix review findings', detail: 'only when the review leaves points open: one agent corrects them in at most two attempts, one reviews the correction' },
  ],
}

const A = args && typeof args === 'object' ? args : {}
const missing = ['plan', 'repo', 'run', 'script'].filter((k) => !A[k])
if (missing.length) return { ok: false, workflow_ok: false, error: 'missing args: ' + missing.join(', ') }

const trailers = [].concat(A.trailer == null ? [] : A.trailer) // by the rule of trailer_lines() in vafer_build.py
const malformed = trailers.filter((x) => !/^[A-Za-z0-9-]+: (?=.*\S)[^"`$\\\n\r\v\f\x1c-\x1e\x85\u2028\u2029]+$/.test(x))
if (malformed.length) return { ok: false, workflow_ok: false, error: 'trailer needs one line such as Co-Authored-By: Name <mail>, without double quotes, backticks, dollar signs and backslashes, not ' + JSON.stringify(malformed[0]) }
const L = A.limits || {} // task cap for smoke tests
const slash = (x) => String(x).replace(/\\/g, '/').replace(/\/$/, '')
const [plan, repo, run, script] = [A.plan, A.repo, A.run, A.script].map(slash)
// Like launcher() in vafer_build.py: the path gets forward slashes and only for a space quotes. Without quotes it ends
// with the last word before the options that holds a slash or ends in .exe.
const launcher = (text) => {
  const given = String(text).trim()
  const found = /^"([^"]+)"/.exec(given) || /^(.*(?:[\\/]\S*|\.exe))(?=\s|$)/is.exec(given.split(/\s+-(?=\S)/)[0])
  if (!found) return given
  const path = found[1].replace(/"/g, '').replace(/\\/g, '/')
  return (path.includes('/') && /\s/.test(path) ? `"${path}"` : path) + given.slice(found[0].length)
}
const py = launcher(A.python || 'python')
const say = (tr, en) => /^(tr(?:-|$)|t[uü]rk)/i.test(A.language) ? tr : en
const short = s => String(s || '').replace(/\s+/g, ' ').trim().slice(0, 50)
const heading = 'VAFER · ' + say('Plandan Teslime', 'Build & Verify')
log(heading + ' — ' + short(A.title || run.split('/').pop().replace(/^\d{4}-\d\d-\d\d-/, '').replace(/[-_]/g, ' ')))
const cmd = (rest) => `${py} "${script}" ${rest}`
const STATUS = cmd(`status "${run}"`)

const str = (description) => (description ? { type: 'string', description } : { type: 'string' })
const list = (items, description) => (description ? { type: 'array', description, items } : { type: 'array', items })
const obj = (required, properties) => ({ type: 'object', required, properties })
const bool = { type: 'boolean' }
const strs = list(str())

const TASKS = list(obj(['id', 'title', 'files', 'needs', 'risk', 'effort'], { id: str(), title: str(), files: strs, needs: strs, risk: str(), effort: str() }))
const START = obj(['ok'], {
  ok: bool, error: str('the error text when the script refused'),
  flags: list(obj(['kind'], { kind: str(), task: { type: ['string', 'null'] }, detail: str() })),
  goal: str(), branch: str(), base: str(), verified: bool,
  tasks: TASKS, done: strs, pending_reviews: strs, waiting: TASKS, rejected: strs, parked: strs, held: strs, retrying: strs, unfinished: strs,
})
const GATE = obj(['ok'], {
  ok: bool, error: str('the error text when the script refused'),
  results: list(obj(['task', 'status'], { task: str(), status: { type: 'string', enum: ['pass', 'fail', 'rejected'] }, reason: str() })),
  stray: strs,
})
const WORK = obj(['gate', 'reason', 'stray', 'rulings'], {
  gate: { type: 'string', enum: ['pass', 'fail', 'refused', 'none'], description: 'pass: the gate exited 0. fail: it exited 1, or you recorded a blocked attempt. refused: the brief or the gate exited 2. none: nothing was recorded' },
  reason: str('the reason or error as the script printed it; empty after a pass'),
  stray: list(str(), 'the stray list the gate printed'),
  rulings: list(str(), "each choice the task left open, as 'decided X because Y; cost if wrong Z'"),
})
const CHECK = obj(['met'], { met: bool, reason: str('what is missing when met is false'), error: str('the error text when the brief refused; empty otherwise') })
const REVIEW = obj(['package_error', 'suite_exit', 'suite_last_line', 'findings', 'declined', 'verdict', 'to_fix'], {
  verdict: { type: 'string', enum: ['PASS', 'FAIL', 'INCOMPLETE'], description: 'result as status printed it, also on exit 1; INCOMPLETE when status is missing or refused' },
  to_fix: { type: 'integer', description: 'to_fix as status printed it; 0 when status is missing or refused' },
  package_error: str('the error text when the brief or package refused; empty otherwise'),
  suite_exit: { type: ['integer', 'null'], description: 'the suite exit code package printed; null on a timeout or when package refused' },
  suite_last_line: str(), findings: { type: 'integer', description: 'how many you wrote' }, declined: { type: 'integer', description: 'how many you wrote' },
})

const RUNNER = (rest, what) => `You run one command and report its output. Do not edit files, run git or repeat the command.
Command: ${cmd(rest)}
${what} It can take several minutes: give your shell tool its longest timeout, or run it in the background and wait for it to end.
It prints one JSON object on stdout. Copy its fields into the structured output exactly as printed. If it printed no JSON, reply with ok false and the error text you saw.`

// Every working agent gets its instructions from the script, so a session and Codex can use the same ones.
const ROLES = { implement: 'implementer', check: 'independent reviewer', review: 'reviewer', fix: 'corrector' }
const follow = (role, id) => `You are the ${ROLES[role]} of ${id ? 'task ' + id : 'the finished branch'} in a build run. Run this command:
${cmd(`brief "${run}" ${role}${id ? ' --task ' + id : ''}`)}
Follow the brief it prints from start to finish. It is your instruction for this task.
If it prints a JSON error instead, change nothing and report that error.${role === 'implement' ? ' Only an error that says the task is done counts as a pass.' : ''}`

let S = null // the start output: tasks, branch, base
let agents = 0
const ask = async (prompt, opts) => {
  agents += 1
  try {
    return await agent(prompt, A.model ? { ...opts, model: A.model } : opts)
  } catch (e) {
    log(`${opts.label} failed: ${String((e && e.message) || e).slice(0, 160)}`)
    return null
  }
}

const done = []
const parked = []
const skipped = []
const rulings = []
const stray = new Set()
const byNumber = (ids) => [...ids].sort((a, b) => Number(a.slice(1)) - Number(b.slice(1)))
const state = (extra) => ({ workflow_ok: false, run, branch: S ? S.branch : '', base: S ? S.base : '', done: byNumber(done), parked, skipped, rulings, stray: [...stray], agents, status: STATUS, ...extra })

phase('Prepare the workspace')
S = await ask(RUNNER(`start "${run}" "${plan}" "${repo}" --python "${py.replace(/"/g, '')}"${trailers.map((x) => ` --trailer "${x}"`).join('')}`, 'It lints the plan, refuses a dirty tree, creates the branch and resumes from the ledger.'), { label: say('Çalışma alanını denetle', 'Check the workspace'), phase: 'Prepare the workspace', schema: START, effort: 'low' })
if (!S) return { ok: false, workflow_ok: false, error: 'the start runner did not report', run, agents }
if (!S.ok || (S.flags || []).length) {
  return { ok: false, workflow_ok: false, error: S.error || 'the plan has lint flags; fix them and launch again', flags: S.flags || [], run, agents }
}
const tasks = S.tasks || [] // plan order is build order: one writer, and a task only needs earlier ones
const held = new Set((S.held || []).map((f) => f.toLowerCase())) // files of parked tasks
const declared = new Set([...(S.held || []), ...tasks.flatMap((t) => t.files)])
done.push(...(S.done || []))
parked.push(...(S.parked || []))
const dropped = L.tasks ? tasks.slice(L.tasks).map((t) => t.id) : []
const todo = tasks.filter((t) => !dropped.includes(t.id))
if (dropped.length) log(`limits: building ${todo.length} of ${tasks.length} tasks; dropped ${dropped.join(', ')}`)
log(short(S.goal) + ' · ' + todo.length + say(' görev · ', ' tasks · ') + S.branch)
if ((S.unfinished || []).length) log(say('Yarım kalan düzenlemelerle sürüyor: ', 'Going on with unfinished edits: ') + S.unfinished.join(', '))
const stop = (error) => ({ ...state({ dropped }), ok: false, result: 'INCOMPLETE', error })

// What the gate made of an agent's work, as {gate, reason, stray}. The script's record settles it when the agent ends
// without a result, and also when one that may try again itself reports a failure: then why closes its work.
// flags name the attempt for the script.
const settle = async (work, id, flags, label, step, why) => {
  if (work) (work.rulings || []).forEach((ruling) => rulings.push({ task: id, ruling }))
  const failed = work && work.gate === 'fail'
  if (work && ['pass', 'refused'].includes(work.gate) || failed && !why) return work
  const g = await ask(RUNNER(`gate "${run}" ${flags} --reason "${failed ? why : 'the agent ended without a result'}"`, 'It records a failed attempt, or returns the result the script already has.'),
    { label, phase: step, schema: GATE, effort: 'low' })
  const entry = g && !g.error && (g.results || []).find((x) => x.task === id)
  if (!entry) return { gate: 'refused', reason: (g && g.error) || 'no record of the attempt' }
  if (g.ok && entry.status !== 'fail') return { gate: 'pass', reason: entry.reason, stray: g.stray }
  return { gate: 'fail', reason: (failed && work.reason) || entry.reason, stray: g.stray }
}
const noteStray = (work) => { for (const f of work.stray || []) if (!declared.has(f)) stray.add(f) }

const rejected = new Set(S.rejected || []) // tasks that a review has sent back, which it can do once
// One attempt at a task.
const attempt = async (t, last) => {
  const back = rejected.has(t.id)
  const step = last || back ? 'Repair failed checks' : 'Implement the plan'
  phase(step)
  const action = back ? say('İncelemeye göre düzelt', 'Answer the review') + (last ? say(', son deneme', ', last attempt') : '')
    : last ? say('Düzelt', 'Fix') : say('Uygula', 'Implement')
  const work = await ask(follow('implement', t.id), { label: [t.id, action, short(t.title)].filter(Boolean).join(' · '), phase: step, schema: WORK,
    effort: last || back ? 'high' : ['low', 'medium', 'high'].includes(t.effort) ? t.effort : 'medium' })
  const record = (last ? say('Sonucu yeniden kaydet', 'Record the result again') : say('Sonucu kaydet', 'Record the result'))
    + (back ? say(', incelemeden sonra', ', after the review') : '')
  return settle(work, t.id, '--blocked ' + t.id, t.id + ' · ' + record, step)
}

// Build a task in these attempts, until it is done or parked. Returns why the run has to stop, or ''.
const buildTask = async (t, attempts) => {
  for (const last of attempts) {
    const work = await attempt(t, last)
    if (work.gate === 'refused') return `${t.id} was refused: ${work.reason || 'no message'}`
    noteStray(work)
    if (work.gate === 'pass') {
      done.push(t.id)
      return ''
    }
    log(`${t.id}: ${short(work.reason)}`)
  }
  parked.push(t.id)
  t.files.forEach((f) => held.add(f.toLowerCase()))
  return ''
}

// The independent review of a finished high-risk task. After a first rejection the task is built and reviewed once more.
const reviewTask = async (t) => {
  for (;;) {
    phase('Review risky changes')
    const action = rejected.has(t.id) ? say('Yeni sürümü incele', 'Review the new version') : say('Değişikliği incele', 'Review change')
    const result = await ask(follow('check', t.id), { label: t.id + ' · ' + action, phase: 'Review risky changes', schema: CHECK, effort: 'high' })
    if (result && result.met === true) return ''
    const why = result && (result.error || result.reason) ? ': ' + (result.error || result.reason) : ''
    if (!result || result.error) return `review required for ${t.id}${why}`
    if (rejected.has(t.id)) return `independent reviews rejected ${t.id} twice, see ${run}/logs/${t.id}-review.json${why}`
    log(`${t.id}: ${say('inceleme geri çevirdi', 'the review sent it back')}${short(why)}`)
    rejected.add(t.id)
    done.splice(done.indexOf(t.id), 1)
    const error = await buildTask(t, [false, true])
    if (error || !done.includes(t.id)) return error
  }
}

for (const id of S.pending_reviews || []) {
  const error = await reviewTask((S.waiting || []).find((t) => t.id === id) || { id, title: '', files: [] })
  if (error) return stop(error)
}
const retrying = new Set(S.retrying || [])
for (const t of todo) {
  const id = t.id
  if (t.needs.some((x) => parked.includes(x) || skipped.includes(x)) || t.files.some((f) => held.has(f.toLowerCase()))) {
    skipped.push(id)
    continue
  }
  const error = await buildTask(t, retrying.has(id) ? [true] : [false, true])
    || (t.risk === 'high' && done.includes(id) ? await reviewTask(t) : '')
  if (error) return stop(error)
}

// The one correction of the open points, and its review. The agent makes both attempts. Returns null when the first
// verdict stands: after a failure the tree is back at the reviewed commit, after a refusal the edits are still there.
let fix = null
const correct = async () => {
  const step = 'Fix review findings'
  phase(step)
  const work = await settle(
    await ask(follow('fix'), { label: say('Bulguları düzelt', 'Fix the findings'), phase: step, schema: WORK, effort: 'high' }),
    'R1', '--fix --blocked', say('Düzeltmenin sonucunu kaydet', 'Record the correction'), step,
    'the agent stopped after a failed attempt')
  if (work.gate === 'fail') (work.stray || []).forEach((f) => stray.add(f)) // edits that did not move aside
  else noteStray(work)
  fix = { gate: work.gate, reason: work.reason || '' }
  if (work.gate !== 'pass') {
    log(say('Düzeltme olmadı: ', 'The correction failed: ') + short(work.reason))
    return null
  }
  return { review: await ask(follow('review'), { label: say('Düzeltmeyi incele', 'Review the correction'), phase: step, schema: REVIEW, effort: 'high' }) }
}

let review = null
if (A.review === false) log(say('İnceleme kapalı', 'Review disabled'))
else if (S.verified || !done.length) log(say('Yeni değişiklik yok', 'No new changes to review'))
else {
  phase('Review the branch')
  review = await ask(follow('review'), { label: say('Dalın tamamını incele', 'Review the full branch'), phase: 'Review the branch', schema: REVIEW, effort: 'high' })
  if (review && !review.package_error && review.to_fix > 0 && !parked.length && !skipped.length && !dropped.length) {
    const second = await correct()
    if (second) review = second.review // it judges the new commit, so it replaces the first one even when it failed
  }
}
const reviewed = review && !review.package_error
const complete = done.length > 0 && !parked.length && !skipped.length && !dropped.length && !stray.size
const refused = fix && fix.gate === 'refused' // its edits can still be in the tree
const verdict = S.verified ? 'PASS' : !reviewed ? 'INCOMPLETE' : review.suite_exit ? 'FAIL' : review.verdict
const ok = Boolean(complete && !refused && verdict === 'PASS' && (S.verified || (reviewed && review.suite_exit === 0)))
return {
  ...state({ dropped }),
  workflow_ok: Boolean(A.review === false || S.verified || !done.length || reviewed),
  ok, result: ok ? 'PASS' : refused ? 'INCOMPLETE' : parked.length || verdict === 'FAIL' ? 'FAIL' : 'INCOMPLETE',
  suite: review && !review.package_error ? { exit: review.suite_exit, last_line: review.suite_last_line } : null,
  review: review ? { findings: review.findings, declined: review.declined, to_fix: review.to_fix, error: review.package_error || '' } : null,
  fix, // {gate, reason} of the one correction, or null
}
