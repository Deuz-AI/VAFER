export const meta = {
  name: 'explore-and-rank-ideas',
  description: 'VAFER · Explore ideas from different perspectives and rank the strongest concepts.',
  whenToUse: 'Started by the vafer:brainstorm skill, which passes the topic, goal, context and run folder as args.',
  phases: [
    { title: 'Explore perspectives', detail: 'ideators work alone, each from a different angle' },
    { title: 'Combine ideas', detail: 'builders combine and stretch what is on the table' },
    { title: 'Rank the options', detail: 'a curator merges duplicates; three judges score every idea' },
    { title: 'Present the shortlist', detail: 'the best ideas become short concept cards' },
  ],
}

const A = args && typeof args === 'object' ? args : {}
const missing = ['topic', 'run'].filter((k) => !A[k])
if (missing.length) return { ok: false, error: 'missing args: ' + missing.join(', ') }

// lenses: ideators; ideas: per ideator; builders and built: the build round; picks and bold: what gets a card
const DEPTHS = {
  quick: { lenses: 3, ideas: 8, builders: 0, built: 0, picks: 3, bold: 1 },
  standard: { lenses: 5, ideas: 10, builders: 2, built: 6, picks: 5, bold: 2 },
  deep: { lenses: 8, ideas: 12, builders: 4, built: 6, picks: 7, bold: 3 },
}
const depth = DEPTHS[A.depth] ? A.depth : 'standard'
const D = { ...DEPTHS[depth], ...(A.limits || {}) } // limits shrinks a run for smoke tests
const LENSES = [
  { name: "The user's seat", how: 'Sit where the people affected sit. Start from their pains, their workarounds and the moments they would love.' },
  { name: 'First principles', how: 'Forget how it is done today. Go back to the goal itself and rebuild the answer from scratch.' },
  { name: 'Borrowed from elsewhere', how: 'Other industries, nature, games and history have solved problems of the same shape. Carry their solutions over.' },
  { name: 'Inversion', how: 'Ask how to get the opposite result or fail badly, then flip each answer. Drop one rule that everyone treats as fixed.' },
  { name: 'Extremes', how: 'Solve it with a hundred times the means, with none, in one day, over ten years. Keep what survives the trip back.' },
  { name: 'The pragmatist', how: 'Look for the smallest thing that could be tried this week, and for cheap experiments that would teach the most.' },
  { name: 'The contrarian', how: 'List what the experts in this field take for granted, and build on the chance that they are wrong.' },
  { name: 'The trend rider', how: 'Start from what has only recently become possible, cheap or normal, and ask what it unlocks here.' },
]
const MOVES = [
  { name: 'Combine', how: 'Join two ideas that came from different angles into one idea that is stronger than either.' },
  { name: 'Stretch', how: 'Take a timid idea to its extreme, or shrink a grand one until it could start tomorrow.' },
  { name: 'Repair', how: 'Pick ideas with an obvious flaw and change them until the flaw is gone.' },
  { name: 'Transplant', how: 'Move an idea to a different user, moment, place or medium.' },
]
const CRITERIA = [
  { key: 'value', name: 'value', question: 'If it worked, how much would it move the goal?' },
  { key: 'feasibility', name: 'feasibility', question: 'Could the person asking really do it with the means and limits described?' },
  { key: 'novelty', name: 'novelty', question: 'How far is it from what most people would think of first?' },
]
const run = String(A.run).replace(/\\/g, '/').replace(/\/$/, '')
const lang = A.language || 'the language of the topic'
const turkish = /^(tr(?:-|$)|t[uü]rk)/i.test(lang)
const say = (tr, en) => turkish ? tr : en
const scope = s => String(s).replace(/\s+/g, ' ').trim().slice(0, 52)
log('VAFER · ' + say('Fikir Atölyesi', 'Idea Workshop') + ' — ' + scope(A.topic))
const H = turkish
  ? { picks: 'En iyi fikirler', bold: 'Cesur fikirler', all: 'Bütün fikirler', next: 'Sıradaki adımlar', other: 'Diğer' }
  : { picks: 'Top picks', bold: 'Bold bets', all: 'All ideas', next: 'Next', other: 'Other' }
const custom = Array.isArray(A.lenses) ? A.lenses.map((l) => (typeof l === 'string' ? { name: l, how: '' } : l)).filter((l) => l && l.name) : []
const lenses = (custom.length ? custom.slice(0, 10) : LENSES.slice(0, D.lenses)).map((l, i) => ({ ...l, id: i + 1 }))
const frame = `Topic: ${A.topic}${A.goal ? `\nGoal, what a good idea would achieve: ${A.goal}` : ''}${A.context ? `\nContext and constraints: ${A.context}` : ''}${A.focus ? `\nStay within: ${A.focus}` : ''}`
const avoid = Array.isArray(A.avoid) && A.avoid.length ? `\nAlready on the table from an earlier round; do not repeat these, go beyond them:\n${A.avoid.map((t) => `- ${t}`).join('\n')}` : ''

const str = (description) => (description ? { type: 'string', description } : { type: 'string' })
const list = (items, description) => (description ? { type: 'array', description, items } : { type: 'array', items })
const obj = (required, properties) => ({ type: 'object', required, properties })
const IDEA = { title: str('at most 8 words'), pitch: str('one or two sentences: what it is and why it could work') }
const IDEAS = obj(['ideas'], { ideas: list(obj(['title', 'pitch'], IDEA)) })
const BUILT = obj(['ideas'], { ideas: list(obj(['title', 'pitch'], { ...IDEA, builds_on: list({ type: 'integer' }, 'numbers of the ideas it builds on') })) })
const THEMES = obj(['themes'], {
  themes: list(obj(['name', 'groups'], { name: str('theme name'), groups: list(obj(['from'], { from: list({ type: 'integer' }, 'numbers of the raw ideas in this idea'), title: str('only for a merged group: the clearest title, at most 8 words') })) })),
})
const SCORES = obj(['scores'], {
  scores: list(obj(['id', 'score'], { id: { type: 'integer' }, score: { type: 'integer', description: '1 to 5' }, why: str('at most 12 words, only for a 5 or a 1') })),
  top: list({ type: 'integer' }, 'the ids of your 8 best ideas, best first'),
})
const LINE = list(obj(['title', 'line'], { title: str(), line: str('one sentence for a chat reply') }))
const written = obj(['ideas', 'themes'], { ideas: { type: 'integer' }, themes: { type: 'integer' } })
const WRITE = obj(['summary', 'picks', 'written'], { summary: str('two sentences: where the strongest ideas cluster and what that suggests'), picks: LINE, bold: LINE, written })

const numbered = (pool) => pool.map((x, i) => `${i + 1}. ${x.title} — ${x.pitch}`).join('\n')
const ideaBrief = (lens) => `You are one of several people brainstorming on the same topic, each from a different angle. You work alone: nobody sees your list until everyone has finished, so do not hold back and do not judge your ideas yet.
${frame}${avoid}

Your angle: ${lens.name}. ${lens.how}

Give ${D.ideas} ideas in ${lang}.
- The first ideas that come to mind are the ones everyone has. Give at most two of those, then go further out.
- An idea is a specific thing to make, do or try. "Use AI for reports" is a theme; "a bot that drafts the Friday report from the week's commits" is an idea.
- Make the ideas differ in kind, not in detail.
- Stay inside your angle; others cover the rest. Include one idea that feels too bold.
For each idea give a title of at most 8 words and a pitch of one or two sentences: what it is and why it could work. No tools are needed; answer from your own head.`

const buildBrief = (move, pool) => `A group has brainstormed on a topic, each person alone. Everything on the table is below. Your job is to build on it, not to judge it.
${frame}

On the table:
${numbered(pool)}

Your move: ${move.name}. ${move.how}
Give ${D.built} new ideas in ${lang}, each clearly different from anything on the table. For each: a title of at most 8 words, a pitch of one or two sentences, and the numbers of the ideas it builds on. No tools are needed.`

const curateBrief = (pool) => `Below are ${pool.length} raw ideas from a brainstorm, numbered. Tidy the list without judging it.
${frame}

- Put duplicates and near-duplicates in one group. Two ideas that would be built differently are not duplicates.
- Keep every other idea as a group of one. Drop nothing because it looks weak or odd.
- Sort the groups into 4 to 8 themes, named in ${lang}.
Return the groups by theme as raw numbers only; the ideas keep their own words. Give a title only to a group that merges two or more ideas. Every raw number appears exactly once. No tools are needed.

${numbered(pool)}`

const judgeBrief = (c, ideas) => `Score the ideas of a brainstorm on one criterion only: ${c.name}. ${c.question} Other judges cover the other criteria, so ignore them.
${frame}

Give every idea a whole number from 1 to 5: 5 is outstanding, 3 is average for this list, 1 is poor. Use the whole scale; a list where everything gets 4 tells nobody anything. For a 5 or a 1, add a reason of at most 12 words. Then list the ids of your 8 best ideas on this criterion, best first. No tools are needed.

${ideas.map((x) => `${x.id}. ${x.title} — ${x.pitch}`).join('\n')}`

const card = (x) => `- ${x.title} — ${x.pitch} (${CRITERIA.map((c) => `${c.name} ${x.s[c.key]}`).join(', ')}${x.why.length ? '; ' + x.why.join('; ') : ''})`
const writeBrief = (picks, bold, themes) => `Write up a brainstorm for the person who asked for it, in ${lang}.
${frame}

Every idea was scored from 1 to 5 on value, feasibility and novelty.
Top picks, best first:
${picks.map(card).join('\n')}
Bold bets, the most novel ideas outside the top picks:
${bold.map(card).join('\n') || '- none'}
All ideas by theme, with the total out of 15:
${themes.map((t) => `${t.name}\n${t.ideas.map((x) => `- ${x.title} — ${x.pitch} (${x.total})`).join('\n')}`).join('\n')}

Write ${run}/brainstorm.md with your file tool (UTF-8):
- "# <the topic as a short title>", then two sentences on where the strongest ideas cluster and what that suggests.
- "## ${H.picks}": one card per top pick, with the title as a "### " heading: what it is, concretely, in two or three sentences; why it could work; a first step that can be taken this week; the main risk and the cheapest way to test it.
- "## ${H.bold}": the same card, shorter, for each bold bet.
- "## ${H.all}": every idea by theme, one line each: title — pitch (total).
- "## ${H.next}": two to four questions whose answers would decide between the top picks.${turkish ? '' : ` Translate the four headings when the language is not English.`}
Develop the ideas given and add no new ones. Use plain words and no hype, and leave out how the list was made.
Reply through the structured output: a two-sentence summary, each top pick and each bold bet with its title and one sentence for a chat reply, and how many idea lines and theme names you wrote under "## ${H.all}".`

let agents = 0
const angles = ['Kullanıcı deneyimi', 'Temel ihtiyaçlar', 'Başka alanlardan örnekler', 'Tersinden düşün', 'Uç senaryolar', 'İlk deneme', 'Varsayımları sorgula', 'Yeni fırsatlar']
const moves = ['Fikirleri birleştir', 'Sınırları değiştir', 'Zayıf noktaları düzelt', 'Yeni kullanımlar bul']
const ask = async (prompt, opts) => {
  agents += 1
  try {
    return await agent(prompt, A.model ? { ...opts, model: A.model } : opts)
  } catch (e) {
    log(`${opts.label} failed: ${String((e && e.message) || e).slice(0, 160)}`)
    return null
  }
}
const clean = (r) => ((r && r.ideas) || []).filter((x) => x && x.title && x.pitch).map((x) => ({ title: String(x.title).trim(), pitch: String(x.pitch).trim() }))

phase('Explore perspectives')
log(lenses.length + say(' bakış açısı · ', ' perspectives · ') + D.builders + say(' geliştirici · 3 değerlendirme', ' builders · 3 reviews'))
const first = await parallel(lenses.map((l) => () => ask(ideaBrief(l), { label: l.id + ' · ' + scope(custom.length ? l.name : say(angles[l.id-1], l.name)), phase: 'Explore perspectives', schema: IDEAS, effort: 'medium' })))
const pool = first.flatMap(clean)
if (first.filter(Boolean).length < Math.min(2, lenses.length) || !pool.length) return { ok: false, error: 'too few ideators returned ideas', ideas: pool, agents }

if (D.builders) {
  phase('Combine ideas')
  const built = await parallel(MOVES.slice(0, D.builders).map((m, i) => () => ask(buildBrief(m, pool), { label: (i+1) + ' · ' + say(moves[i], m.name + ' ideas'), phase: 'Combine ideas', schema: BUILT, effort: 'medium' })))
  pool.push(...built.flatMap(clean))
}
log(pool.length + say(" fikir toplandı", " ideas collected"))

phase('Rank the options')
const curated = await ask(curateBrief(pool), { label: say('Benzer fikirleri grupla', 'Group related ideas'), phase: 'Rank the options', schema: THEMES, effort: 'medium' })
// the script rebuilds each idea from its raw entries; a raw number counts at its first place only
const seen = new Set()
const repeats = new Set() // raw numbers placed in more than one group; a number repeated inside one group is read once
const take = (n) => (!pool[n - 1] ? false : seen.has(n) ? (repeats.add(n), false) : seen.add(n))
const rebuild = (g) => {
  const raw = [...new Set((Array.isArray(g && g.from) ? g.from : []).map(Number))].filter(take).map((n) => pool[n - 1])
  return raw.length ? { title: String(g.title || raw[0].title).trim(), pitch: raw.reduce((p, x) => (x.pitch.length > p.length ? x.pitch : p), '') } : null
}
const themes = ((curated && curated.themes) || [])
  .map((t) => ({ name: String(t.name || H.other), ideas: (t.groups || []).map(rebuild).filter(Boolean) }))
  .filter((t) => t.ideas.length)
if (repeats.size) log(`${repeats.size} raw number${repeats.size > 1 ? 's' : ''} appeared in more than one group; each was kept at its first place`)
// nothing is lost: a raw idea the curator did not account for goes back in as it was
const stray = pool.filter((_, i) => !seen.has(i + 1))
if (stray.length) {
  log(curated ? `${stray.length} raw ideas were not accounted for by the curator and were kept as they were` : 'The curator did not finish; the raw ideas are used without merging')
  const other = themes.find((t) => t.name.trim().toLowerCase() === H.other.toLowerCase()) // the curator may have named a theme "Other" itself
  other ? other.ideas.push(...stray) : themes.push({ name: H.other, ideas: stray })
}
let next = 0
themes.forEach((t) => t.ideas.forEach((x) => Object.assign(x, { id: (next += 1), theme: t.name, s: {}, why: [], borda: 0 })))
const ideas = themes.flatMap((t) => t.ideas)

const rotate = (list, by) => list.slice(by).concat(list.slice(0, by)) // each judge reads the list from a different place
const judged = await parallel(
  CRITERIA.map((c, i) => () => ask(judgeBrief(c, rotate(ideas, Math.floor((i * ideas.length) / CRITERIA.length))), { label: say(['Değeri puanla', 'Uygulanabilirliği puanla', 'Özgünlüğü puanla'][i], 'Rate ' + c.name), phase: 'Rank the options', schema: SCORES, effort: 'low' })),
)
const byId = new Map(ideas.map((x) => [x.id, x]))
CRITERIA.forEach((c, i) => {
  ;((judged[i] && judged[i].scores) || []).forEach((row) => {
    const x = byId.get(row.id)
    if (!x) return
    x.s[c.key] = Math.max(1, Math.min(5, Math.round(row.score) || 3))
    if (row.why) x.why.push(`${c.name}: ${row.why}`)
  })
  // a judge's top list breaks ties in the total: 8 points for its first idea down to 1 for its eighth
  ;[...new Set((Array.isArray(judged[i] && judged[i].top) ? judged[i].top : []).map(Number))].slice(0, 8).forEach((id, k) => byId.has(id) && (byId.get(id).borda += 8 - k))
  ideas.forEach((x) => (x.s[c.key] = x.s[c.key] || 3)) // an idea a judge skipped gets the middle score
})
const counts = { raw: pool.length, ideas: ideas.length, themes: themes.length }
const listed = (x) => ({ title: x.title, pitch: x.pitch, theme: x.theme, total: x.total })
if (!judged.some(Boolean)) return { ok: false, error: 'no judge returned scores; the ideas are unranked', ideas: ideas.map(listed), counts, agents }
ideas.forEach((x) => (x.total = CRITERIA.reduce((n, c) => n + x.s[c.key], 0)))
const ranked = [...ideas].sort((a, b) => b.total - a.total || b.borda - a.borda || b.s.value - a.s.value || b.s.novelty - a.s.novelty || a.id - b.id)
// at most half the slots (at least one) go to one theme; when the themes run out, the rest fill in rank order
const spread = (list, n, per = {}) => {
  const first = list.filter((x) => (per[x.theme] = (per[x.theme] || 0) + 1) <= Math.max(1, Math.floor(n / 2))).slice(0, n)
  return first.concat(list.filter((x) => !first.includes(x)).slice(0, n - first.length)).sort((a, b) => list.indexOf(a) - list.indexOf(b))
}
const picks = spread(ranked, D.picks)
const bold = spread(ranked.filter((x) => !picks.includes(x) && x.s.novelty >= 4).sort((a, b) => b.s.novelty - a.s.novelty || b.s.value - a.s.value || a.id - b.id), D.bold)
themes.forEach((t) => t.ideas.sort((a, b) => b.total - a.total || a.id - b.id))

phase('Present the shortlist')
const w = await ask(writeBrief(picks, bold, themes), { label: say('Seçilen fikirleri sun', 'Present selected ideas'), phase: 'Present the shortlist', schema: WRITE, effort: 'medium' })
const plain = (xs) => xs.map((x) => ({ title: x.title, line: x.pitch }))
if (!w) return { ok: false, error: 'the writer did not finish; the ranked ideas are below', picks: plain(picks), bold: plain(bold), ideas: ranked.map(listed), counts, agents }
const wrote = w.written || {} // the writer's own count of the "All ideas" list, compared here with the run's
const warning = wrote.ideas === counts.ideas && wrote.themes === counts.themes ? null : `brainstorm.md lists ${wrote.ideas} ideas in ${wrote.themes} themes; the run has ${counts.ideas} in ${counts.themes}`
return { ok: true, file: run + '/brainstorm.md', summary: w.summary, picks: w.picks, bold: w.bold || [], counts, depth, agents, ...(warning ? { warning } : {}) }
