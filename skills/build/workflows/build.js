export const meta = {
  name: 'vafer-build',
  description: 'Carry out a written plan: parallel implementers per wave, a script gate that commits on exit 0, one fix retry, one reviewer',
  whenToUse: 'Started by the vafer:build skill, which passes the plan, repo, run folder and script paths as args.',
  phases: [
    { title: 'Start', detail: 'lint the plan, create the branch, resume from the ledger' },
    { title: 'Build', detail: 'one implementer per task of a wave, in parallel' },
    { title: 'Gate', detail: 'the script runs each Run line and commits on exit 0' },
    { title: 'Fix', detail: 'one fixer per failed task, then one re-gate' },
    { title: 'Review', detail: 'package the branch, run the suite, one reviewer reads the diff' },
  ],
}

const A = args && typeof args === 'object' ? args : {}
const missing = ['plan', 'repo', 'run', 'script'].filter((k) => !A[k])
if (missing.length) return { ok: false, workflow_ok: false, error: 'missing args: ' + missing.join(', ') }

const L = A.limits || {} // limits shrinks a run for smoke tests: {wave_width, tasks}
const slash = (x) => String(x).replace(/\\/g, '/').replace(/\/$/, '')
const [plan, repo, run, script] = [A.plan, A.repo, A.run, A.script].map(slash)
const py = A.python || 'python'
const width = Math.max(1, Math.min(6, L.wave_width || 6))
const cmd = (rest) => `${py} "${script}" ${rest}`
const STATUS = cmd(`status "${run}"`)

const str = (description) => (description ? { type: 'string', description } : { type: 'string' })
const int = (description) => ({ type: ['integer', 'null'], description })
const list = (items, description) => (description ? { type: 'array', description, items } : { type: 'array', items })
const obj = (required, properties) => ({ type: 'object', required, properties })
const strs = list(str())

const TASK = obj(['id', 'title', 'files', 'needs', 'run', 'do'], {
  id: str(), title: str(), files: strs, needs: strs, consumes: strs, produces: strs, covers: strs, run: str(), effort: str(), do: str(),
})
const START = obj(['ok'], {
  ok: { type: 'boolean' },
  error: str('the error text when the script refused'),
  flags: list(obj(['kind'], { kind: str(), task: { type: ['string', 'null'] }, detail: str() })),
  goal: str(), suite: str(), spec: str(), branch: str(), base: str(), created_branch: { type: 'boolean' },
  tasks: list(TASK), waves: list(strs), done: strs, parked: strs, retrying: strs, criteria: strs,
  verified: { type: 'boolean' }, est_agents: { type: 'integer' }, est_minutes: { type: 'integer' },
})
const GATE = obj(['ok', 'results', 'failed', 'passed', 'stray'], {
  ok: { type: 'boolean' },
  error: str('the error text when the script refused'),
  results: list(obj(['task', 'status'], { task: str(), status: { type: 'string', enum: ['pass', 'fail'] }, commit: { type: ['string', 'null'] }, exit: int(), reason: str(), log: str() })),
  failed: strs, passed: strs, stray: strs,
})
const WORK = obj(['status', 'files', 'rulings'], {
  status: { type: 'string', enum: ['done', 'blocked'] },
  files: list(str(), 'files you changed, relative to the repo'),
  rulings: list(str(), "each choice the brief left open, as 'decided X because Y; cost if wrong Z'"),
  note: str('blocked: what stops you, in one sentence'),
})
const REVIEW = obj(['package_error', 'suite_exit', 'suite_last_line', 'commits', 'findings', 'declined', 'verdict'], {
  verdict: { type: 'string', enum: ['PASS', 'FAIL', 'INCOMPLETE'] },
  package_error: str('the error text when package refused; empty otherwise'),
  suite_exit: int('the suite exit code; null on a timeout or when package refused'),
  suite_last_line: str(), commits: { type: 'integer' }, findings: { type: 'integer' }, declined: { type: 'integer' },
})

const RUNNER = (rest, what) => `You run one command and report its output. Do not edit files, run git or repeat the command.
Command: ${cmd(rest)}
${what} It can take several minutes: give your shell tool its longest timeout, or run it in the background and wait for it to end.
It prints one JSON object on stdout. Copy its fields into the structured output exactly as printed. If it printed no JSON, reply with ok false and the error text you saw.`

let S = null // the start output: tasks, waves, branch, base
const byId = {}
const brief = (t, siblings) => `You implement one task of a build plan in the git working tree ${repo}.
Goal of the whole plan: ${S.goal}${S.spec ? `\nSpec: ${S.spec} (read the parts that concern your task)` : ''}
Plan: ${plan}

Task ${t.id}: ${t.title}
${(t.covers || []).length ? 'Acceptance criteria to exercise in tests: ' + t.covers.join(', ') : ''}
Files you may create, edit or delete (relative to the repo): ${t.files.join(', ')}
${(t.consumes || []).length ? `Uses from earlier tasks, already committed: ${t.consumes.join(', ')}\n` : ''}${(t.produces || []).length ? `Later tasks will use: ${t.produces.join(', ')}\n` : ''}Test command, run from the repo root: ${t.run}
What to build:
${t.do}

How to work
- Edit only the files listed above. ${siblings.length ? `Other implementers are editing ${siblings.join(', ')} in the same tree right now; leave those files alone.` : ''}
- Write or update the test first, see it fail, then write the code. Run the test command until it exits 0.
- Do not commit, stage, stash, reset, check out or clean anything in git. A script runs your test command after you finish and commits your files only when it exits 0.
- When the brief leaves a choice open, choose, and report it as a ruling. If a needed change lies outside your files, do not make it: reply blocked and name the file.
Reply through the structured output.`

const fixBrief = (t, r, siblings, stray) => `${brief(t, siblings)}

This task already failed its gate: ${r.reason || 'it did not finish'}.${r.log ? ` The gate log is ${slash(r.log)}; read its end first.` : ''}${stray.length ? `\nChanged files no task declared: ${stray.join(', ')}. If your task needs one of them, reply blocked and name it.` : ''}
Use vafer:debug here without launching a workflow. Reproduce the failure, trace the first divergence, test a root cause hypothesis and write a failing regression test before applying the smallest fix. One attempt in your files only. If unreproduced or blocked, report blocked.
Write a short account of the cause or uncertainty, evidence, changes and test result to ${run}/logs/${t.id}-debug.md. This is the only extra file allowed.`

const reviewBrief = () => `You review a finished build branch. You do not fix anything.
Plan: ${plan}${S && S.spec ? `\nSpec: ${S.spec}` : ''}
1. Run ${cmd(`package "${run}"`)}
   It writes ${run}/diff.patch and ${run}/stat.txt for the branch and runs the plan's Suite command, then prints one JSON object. If it refuses (ok false), reply with its error and stop.
2. Read the plan, its spec if present, stat.txt and diff.patch. Check each task's Do for missed requirements, bugs, tests that cannot fail and unexpected changes.
3. For each spec criterion (${(S.criteria || []).join(', ') || 'none'}), check the actual implementation and test assertion. Record each in criteria, e.g. {"AC1":{"met":true,"evidence":"tests/test_export.py:12 test_empty checks header"}}. Use met false with evidence for a violation. Omit unproven IDs and explain them in declined. Use {} for old plans.
   Write ${run}/review.json with your file tool (UTF-8): {"head":"<full head from package>", "criteria":{}, "findings": [{"file": "<path relative to the repo>", "line": <line number on the new side of the diff>, "severity": "low|medium|high", "claim": "<one sentence>", "evidence": "<the code or test output that shows it>"}], "declined": ["<what you chose not to judge, and why>"]}
   Report only what the diff shows, on lines the diff changes; a script drops findings outside the diff. An empty findings list is the right answer when nothing is wrong.
4. Run ${STATUS}
   Copy its result into verdict even on exit 1. Use INCOMPLETE if verification is missing or refused.
Reply through the structured output with the suite result from step 1, your counts and verdict.`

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
const keep = (task, r) => r && (r.rulings || []).forEach((x) => rulings.push({ task, ruling: x }))
const byNumber = (ids) => [...ids].sort((a, b) => Number(a.slice(1)) - Number(b.slice(1)))
const state = (extra) => ({ workflow_ok: false, run, branch: S ? S.branch : '', base: S ? S.base : '', done: byNumber(done), parked, skipped, rulings, stray: [...stray], agents, status: STATUS, ...extra })

phase('Start')
S = await ask(RUNNER(`start "${run}" "${plan}" "${repo}" --width ${width}`, 'It lints the plan, refuses a dirty tree, creates the branch and resumes from the ledger.'), { label: 'start', phase: 'Start', schema: START, effort: 'low' })
if (!S) return { ok: false, workflow_ok: false, error: 'the start runner did not report', run, agents }
if (!S.ok || (S.flags || []).length) {
  return { ok: false, workflow_ok: false, error: S.error || 'the plan has lint flags; fix them and launch again', flags: S.flags || [], run, agents }
}
;(S.tasks || []).forEach((t) => (byId[t.id] = { ...t, effort: ['low', 'medium', 'high'].includes(t.effort) ? t.effort : 'medium' }))
const declared = new Set(Object.values(byId).flatMap((t) => t.files))
done.push(...(S.done || []))
parked.push(...(S.parked || []))
const retrying = new Set(S.retrying || [])
let waves = (S.waves || []).map((w) => w.filter((id) => byId[id]))
const order = waves.flat()
const dropped = L.tasks ? order.slice(L.tasks) : []
if (dropped.length) {
  waves = waves.map((w) => w.filter((id) => !dropped.includes(id))).filter((w) => w.length)
  log(`limits: building ${order.length - dropped.length} of ${order.length} tasks; dropped ${dropped.join(', ')}`)
}
log(`${order.length - dropped.length} tasks in ${waves.length} waves on ${S.branch}${done.length ? `; already done: ${done.join(', ')}` : ''}`)

const gate = async (ids, label, blocked) => {
  const flags = blocked.length ? ' --blocked ' + blocked.join(',') : ''
  const g = await ask(RUNNER(`gate "${run}" --tasks ${ids.join(',')}${flags}`, 'It records blocked tasks without committing and gates the others.'), { label, phase: 'Gate', schema: GATE, effort: 'low' })
  if (g && !g.ok && g.error) return { refused: g.error }
  ;((g && g.stray) || []).filter((f) => !declared.has(f)).forEach((f) => stray.add(f)) // a task's own files are not stray
  const res = {}
  ids.forEach((id) => {
    const r = ((g && g.results) || []).find((x) => x.task === id)
    res[id] = r || { task: id, status: 'fail', reason: g ? 'missing from the gate report' : 'the gate runner did not report' }
  })
  return { res }
}

let n = 0
for (const wave of waves) {
  n += 1
  const off = new Set([...parked, ...skipped])
  const held = new Set(parked.flatMap((x) => byId[x].files.map((p) => p.toLowerCase())))
  const ids = wave.filter((id) => {
    if (!byId[id].needs.some((x) => off.has(x)) && !byId[id].files.some((f) => held.has(f.toLowerCase()))) return true
    skipped.push(id)
    return false
  })
  if (!ids.length) continue
  const files = (id) => ids.filter((x) => x !== id).flatMap((x) => byId[x].files)
  phase('Build')
  const work = await parallel(ids.map((id) => () => retrying.has(id)
    ? ask(fixBrief(byId[id], { log: run + '/logs/' + id + '.log' }, files(id), [...stray]), { label: 'fix:' + id, phase: 'Build', schema: WORK, effort: 'high' })
    : ask(brief(byId[id], files(id)), { label: 'impl:' + id, phase: 'Build', schema: WORK, effort: byId[id].effort })))
  const failed = {}
  ids.forEach((id, i) => {
    keep(id, work[i])
    if (!work[i] || work[i].status !== 'done') failed[id] = { task: id, status: 'fail', reason: work[i] ? 'the implementer was blocked: ' + (work[i].note || '') : 'the implementer did not finish' }
  })
  phase('Gate')
  const first = await gate(ids, 'gate:w' + n, Object.keys(failed))
  if (first.refused) return { ok: false, error: 'gate refused: ' + first.refused, ...state({ dropped }) }
  ids.filter((id) => !failed[id]).forEach((id) => (first.res[id].status === 'pass' ? done.push(id) : (failed[id] = first.res[id])))
  const retry = Object.keys(failed).filter((id) => !retrying.has(id))
  parked.push(...Object.keys(failed).filter((id) => retrying.has(id)))
  if (!retry.length) continue
  phase('Fix')
  log(`wave ${n}: ${retry.join(', ')} failed; one fixer each`)
  const fixes = await parallel(retry.map((id) => () => ask(fixBrief(byId[id], failed[id], files(id), [...stray]), { label: 'fix:' + id, phase: 'Fix', schema: WORK, effort: 'high' })))
  retry.forEach((id, i) => keep(id, fixes[i]))
  const blocked = retry.filter((id, i) => !fixes[i] || fixes[i].status !== 'done')
  const g = await gate(retry, 'regate:w' + n, blocked)
  if (g.refused) return { ok: false, error: 'gate refused: ' + g.refused, ...state({ dropped }) }
  retry.forEach((id) => (!blocked.includes(id) && g.res[id].status === 'pass' ? done.push(id) : parked.push(id)))
  if (parked.length) log(`parked after one retry: ${parked.join(', ')}`)
}
if (skipped.length) log(`skipped, as they need or share a file with a parked task: ${skipped.join(', ')}`)

let review = null
if (A.review === false) log('review: off')
else if (S.verified || !done.length) log('review: already verified or no commits')
else {
  phase('Review')
  review = await ask(reviewBrief(), { label: 'review', phase: 'Review', schema: REVIEW, effort: 'high' })
}
const reviewed = review && !review.package_error
const complete = done.length > 0 && !parked.length && !skipped.length && !dropped.length && !stray.size
const verdict = S.verified ? 'PASS' : !reviewed ? 'INCOMPLETE' : review.suite_exit ? 'FAIL' : review.verdict
const ok = Boolean(complete && verdict === 'PASS' && (S.verified || (reviewed && review.suite_exit === 0)))
return {
  ...state({ dropped }),
  workflow_ok: Boolean(A.review === false || S.verified || !done.length || reviewed),
  ok, result: ok ? 'PASS' : parked.length || verdict === 'FAIL' ? 'FAIL' : 'INCOMPLETE',
  suite: review && !review.package_error ? { exit: review.suite_exit, last_line: review.suite_last_line } : null,
  review: review ? { findings: review.findings, declined: review.declined, error: review.package_error || '' } : null,
}
