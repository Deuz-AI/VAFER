export const meta = {
  name: 'build-and-verify',
  description: 'VAFER · Implement the approved plan, check each task and review the finished branch.',
  whenToUse: 'Started by the vafer:build skill, which passes the plan, repo, run folder and script paths as args.',
  phases: [
    { title: 'Prepare the workspace', detail: 'lint the plan, create the branch, resume from the ledger' },
    { title: 'Implement the plan', detail: 'one writer at a time in the current checkout' },
    { title: 'Test each change', detail: 'the script runs each Run line with and without the change, then commits' },
    { title: 'Repair failed checks', detail: 'one fixer per failed task, then one re-gate' },
    { title: 'Review risky changes', detail: 'check the task commit against its requirements' },
    { title: 'Review the branch', detail: 'package the branch, run the suite, one reviewer reads the diff' },
  ],
}

const A = args && typeof args === 'object' ? args : {}
const missing = ['plan', 'repo', 'run', 'script'].filter((k) => !A[k])
if (missing.length) return { ok: false, workflow_ok: false, error: 'missing args: ' + missing.join(', ') }

const L = A.limits || {} // task cap for smoke tests
const slash = (x) => String(x).replace(/\\/g, '/').replace(/\/$/, '')
const [plan, repo, run, script] = [A.plan, A.repo, A.run, A.script].map(slash)
const py = A.python || 'python'
const width = 1 // Shared checkout, one writer.
const say = (tr, en) => /^(tr(?:-|$)|t[uü]rk)/i.test(A.language) ? tr : en
const short = s => String(s || '').replace(/\s+/g, ' ').trim().slice(0, 50)
const heading = 'VAFER · ' + say('Plandan Teslime', 'Build & Verify')
log(heading + ' — ' + short(A.title || run.split('/').pop().replace(/^\d{4}-\d\d-\d\d-/, '').replace(/[-_]/g, ' ')))
const cmd = (rest) => `${py} "${script}" ${rest}`
const STATUS = cmd(`status "${run}"`)

const str = (description) => (description ? { type: 'string', description } : { type: 'string' })
const int = (description) => ({ type: ['integer', 'null'], description })
const list = (items, description) => (description ? { type: 'array', description, items } : { type: 'array', items })
const obj = (required, properties) => ({ type: 'object', required, properties })
const strs = list(str())

const TASK = obj(['id', 'title', 'files', 'needs', 'run', 'do', 'risk'], {
  id: str(), title: str(), files: strs, needs: strs, consumes: strs, produces: strs, covers: strs, run: str(), effort: str(), risk: str(), do: str(),
})
const START = obj(['ok'], {
  ok: { type: 'boolean' },
  error: str('the error text when the script refused'),
  flags: list(obj(['kind'], { kind: str(), task: { type: ['string', 'null'] }, detail: str() })),
  goal: str(), suite: str(), spec: str(), branch: str(), base: str(), created_branch: { type: 'boolean' },
  tasks: list(TASK), waves: list(strs), done: strs, pending_reviews: strs, parked: strs, retrying: strs, criteria: strs,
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
const brief = (t) => `You implement one task of a build plan in the git working tree ${repo}.
Goal of the whole plan: ${S.goal}${S.spec ? `\nSpec: ${S.spec} (read the parts that concern your task)` : ''}
Plan: ${plan}

Task ${t.id}: ${t.title}
${(t.covers || []).length ? 'Acceptance criteria to exercise in tests: ' + t.covers.join(', ') : ''}
Files you may create, edit or delete (relative to the repo): ${t.files.join(', ')}
${(t.consumes || []).length ? `Uses from earlier tasks, already committed: ${t.consumes.join(', ')}\n` : ''}${(t.produces || []).length ? `Later tasks will use: ${t.produces.join(', ')}\n` : ''}Test command, run from the repo root: ${t.run}
What to build:
${t.do}

How to work
- Edit only the files listed above.
- Write or update the test first, see it fail for the expected reason, then write the code. Run the test command until it exits 0.
- After you finish, the gate reruns the test command with your non-test files put back to their old version, and a new Python function may be emptied. It refuses a test that still passes, unless the plan exempts the task. So the test has to assert the new behaviour itself.
- Do not write secrets to files or logs. Do not create worktrees or sibling directories.
- Do not commit, stage, stash, reset, check out or clean anything in git. A script runs your test command after you finish and commits your files only when it exits 0.
- When the brief leaves a choice open, choose, and report it as a ruling. If a needed change lies outside your files, do not make it: reply blocked and name the file.
Reply through the structured output.`

const fixBrief = (t, r, stray) => `${brief(t)}

This task already failed its gate: ${r.reason || 'it did not finish'}.${r.log ? ` The gate log is ${slash(r.log)}; read its end first.` : ''}${stray.length ? `\nChanged files no task declared: ${stray.join(', ')}. If your task needs one of them, reply blocked and name it.` : ''}
Use vafer:debug here without launching a workflow. Reproduce the failure, trace the first divergence, test a root cause hypothesis and write a failing regression test before applying the smallest fix. If the reason says that the test proves nothing, the code may be right: make the test assert what the change does. One attempt in your files only. If unreproduced or blocked, report blocked.
Write a short account of the cause or uncertainty, evidence, changes and test result to ${run}/logs/${t.id}-debug.md. This is the only extra file allowed.`

const reviewBrief = () => `You review a finished build branch. You do not fix anything.
Plan: ${plan}${S && S.spec ? `\nSpec: ${S.spec}` : ''}
1. Run ${cmd(`package "${run}"`)}
   It writes ${run}/diff.patch and ${run}/stat.txt for the branch and runs the plan's Suite command, then prints one JSON object. Its proof field lists what happened to each task's test without the change. If it refuses (ok false), reply with its error and stop.
2. Read the plan, its spec if present, stat.txt and diff.patch. Check each task's Do for missed requirements, bugs, tests that cannot fail and unexpected changes.
3. For each spec criterion (${(S.criteria || []).join(', ') || 'none'}), check the actual implementation and test assertion. Record each in criteria, e.g. {"AC1":{"met":true,"evidence":"tests/test_export.py:12 test_empty checks header"}}. Use met false with evidence for a violation. Omit unproven IDs and explain them in declined. Use {} for old plans.
   For each task under proof.weak, the script could not show that its test notices the change. Read that test and record the task under proof, e.g. {"T2":{"met":true,"evidence":"tests/test_export.py:14 compares the new header"}}. Use met false with evidence if the test would pass without the change.
   For each task under proof.exempt, judge the reason given. If a test could have noticed the change, record met false with evidence for it.
   Write ${run}/review.json with your file tool (UTF-8): {"head":"<full head from package>", "criteria":{}, "proof":{}, "findings": [{"file": "<path relative to the repo>", "line": <line number on the new side of the diff>, "severity": "low|medium|high", "claim": "<one sentence>", "evidence": "<the code or test output that shows it>"}], "declined": ["<what you chose not to judge, and why>"]}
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

phase('Prepare the workspace')
S = await ask(RUNNER(`start "${run}" "${plan}" "${repo}" --width ${width}`, 'It lints the plan, refuses a dirty tree, creates the branch and resumes from the ledger.'), { label: say('Çalışma alanını denetle', 'Check the workspace'), phase: 'Prepare the workspace', schema: START, effort: 'low' })
if (!S) return { ok: false, workflow_ok: false, error: 'the start runner did not report', run, agents }
if (!S.ok || (S.flags || []).length) {
  return { ok: false, workflow_ok: false, error: S.error || 'the plan has lint flags; fix them and launch again', flags: S.flags || [], run, agents }
}
;(S.tasks || []).forEach((t) => (byId[t.id] = { ...t, effort: ['low', 'medium', 'high'].includes(t.effort) ? t.effort : 'medium' }))
const declared = new Set(Object.values(byId).flatMap((t) => t.files))
done.push(...(S.done || []))
parked.push(...(S.parked || []))
const retrying = new Set(S.retrying || [])
let waves = (S.waves || []).flat().filter(id => byId[id]).map(id => [id])
const order = waves.flat()
const dropped = L.tasks ? order.slice(L.tasks) : []
if (dropped.length) {
  waves = waves.map((w) => w.filter((id) => !dropped.includes(id))).filter((w) => w.length)
  log(`limits: building ${order.length - dropped.length} of ${order.length} tasks; dropped ${dropped.join(', ')}`)
}
log(short(S.goal) + ' · ' + (order.length - dropped.length) + say(' görev · ', ' tasks · ') + S.branch)

const reviewTask = async id => {
  phase('Review risky changes')
  const prompt = `Independently review ${id} in ${plan}. Read its passing commit in ${run}/ledger.jsonl, the commit diff, spec and passing test log. The failing evidence is ${run}/logs/${id}-removed.log, where the gate ran the test without the change, and ${id}-emptied.log if it exists. For a task the ledger marks exempt there is none: judge the reason given.
Check scope, assertions and quality. Never edit project files. Write only ${run}/logs/${id}-review.json with {"task":"${id}","commit":"<full task SHA>","reviewer":"task-reviewer","independent":true,"met":true,"red":"<observed failure, or the exemption reason>","evidence":"<file and assertion>"}. If evidence is missing or a requirement fails, set met false.
Run ${STATUS}
Return met true only after confirming the task is absent from pending_reviews, even on exit 1. Return false on a missing or invalid status.`
  const result = await ask(prompt, {label: id + ' · ' + say('Değişikliği incele', 'Review change'), phase: 'Review risky changes', schema: obj(['met'], {met: {type:'boolean'}}), effort: 'high'})
  return result && result.met === true
}
for (const id of S.pending_reviews || []) {
  if (!await reviewTask(id)) return { ...state({dropped}), ok: false, result: 'INCOMPLETE', error: 'review required for ' + id }
}
for (const [id] of waves) {
  const t = byId[id]
  const held = new Set(parked.flatMap(x => byId[x].files.map(p => p.toLowerCase())))
  if (t.needs.some(x => parked.includes(x) || skipped.includes(x)) || t.files.some(f => held.has(f.toLowerCase()))) {
    skipped.push(id)
    continue
  }
  let failure = { log: run + '/logs/' + id + '.log' }
  for (let attempt = retrying.has(id) ? 1 : 0; attempt <= 1; attempt++) {
    const step = attempt ? 'Repair failed checks' : 'Implement the plan'
    phase(step)
    const action = attempt ? say('Düzelt', 'Fix') : say('Uygula', 'Implement')
    const work = await ask(attempt ? fixBrief(t, failure, [...stray]) : brief(t),
      {label: [id, action, short(t.title)].filter(Boolean).join(' · '), phase: step, schema: WORK, effort: attempt ? 'high' : t.effort})
    keep(id, work)
    const blocked = !work || work.status !== 'done'
    phase('Test each change')
    const label = id + ' · ' + (attempt ? say('Testleri tekrarla', 'Rerun tests') : say('Testleri çalıştır', 'Run tests'))
    const g = await ask(RUNNER(`gate "${run}" --tasks ${id}${blocked ? ' --blocked ' + id : ''}`, 'Record the result.'),
      {label, phase: 'Test each change', schema: GATE, effort: 'low'})
    if (!g || g.error) return { ...state({dropped}), ok: false, error: 'gate refused: ' + (g && g.error || 'missing result') }
    for (const f of g.stray || []) if (!declared.has(f)) stray.add(f)
    failure = (g.results || []).find(x => x.task === id)
    if (!failure) return { ...state({dropped}), ok: false, error: 'missing gate record for ' + id }
    if (!blocked && g.ok && failure.status === 'pass') {
      done.push(id)
      if (t.risk === 'high' && !await reviewTask(id)) return { ...state({dropped}), ok: false, result: 'INCOMPLETE', error: 'review required for ' + id }
      break
    }
    if (attempt) parked.push(id)
  }
}

let review = null
if (A.review === false) log(say('İnceleme kapalı', 'Review disabled'))
else if (S.verified || !done.length) log(say('Yeni değişiklik yok', 'No new changes to review'))
else {
  phase('Review the branch')
  review = await ask(reviewBrief(), { label: say('Dalın tamamını incele', 'Review the full branch'), phase: 'Review the branch', schema: REVIEW, effort: 'high' })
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
