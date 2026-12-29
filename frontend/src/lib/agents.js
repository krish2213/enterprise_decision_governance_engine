// The agents and steps of a run, as the backend names them (edge/progress.py), with the
// icon and plain words the design uses. No invented values: everything shown comes from
// the run's stored progress, events and results.

import { siteName } from './format'
import { answerWords, plainText } from './plain'

// Graph nodes in the design's order. `stage` is the progress stage the node runs in.
export const NODES = [
  { key: 'company_analyst', name: 'Company Analyst', icon: 'building', stage: 'company_context' },
  { key: 'client_collector', name: 'Client Collector', icon: 'collect', stage: 'client_collection' },
  { key: 'client_synthesizer', name: 'Client Synthesizer', icon: 'filter', stage: 'client_synthesis' },
  { key: 'scorer', name: 'Scorer', icon: 'swap', stage: 'need_matching' },
  { key: 'advocate', name: 'Advocate', icon: 'up', stage: 'review' },
  { key: 'skeptic', name: 'Skeptic', icon: 'help', stage: 'review' },
  { key: 'cross_check', name: 'Second model', icon: 'checks', stage: 'cross_check' },
  { key: 'researcher', name: 'Researcher', icon: 'search', stage: 'research' },
  { key: 'reporter', name: 'Auditor and Reporter', icon: 'report', stage: 'report' },
  { key: 'outreach_strategist', name: 'Outreach Strategist', icon: 'mail', stage: 'outreach' },
]

export const AGENT_NAMES = {
  company_analyst: 'Company Analyst',
  client_collector: 'Client Collector',
  client_synthesizer: 'Client Synthesizer',
  scorer: 'Scorer',
  advocate: 'Advocate',
  skeptic: 'Skeptic',
  researcher: 'Researcher',
  auditor: 'Auditor',
  reporter: 'Reporter',
  outreach_strategist: 'Outreach Strategist',
  cross_check: 'Second model',
}

export const AGENT_ICONS = {
  company_analyst: 'building',
  client_collector: 'collect',
  client_synthesizer: 'filter',
  scorer: 'swap',
  advocate: 'up',
  skeptic: 'help',
  researcher: 'search',
  auditor: 'report',
  reporter: 'report',
  outreach_strategist: 'mail',
  cross_check: 'checks',
}

// What the heading says while a stage runs. Names come from the run.
export function stageHeading(key, org, principal) {
  const p = principal || 'your company'
  const o = org || 'the prospect'
  return (
    {
      company_context: `Reading what ${p} offers`,
      client_collection: `Collecting what is public about ${o}`,
      client_synthesis: `Finding what ${o} needs`,
      need_matching: 'Matching needs to services',
      review: 'Arguing for and against',
      cross_check: 'Checking with a second model',
      research: 'Researching the missing proof',
      report: 'Writing the report',
      outreach: 'Drafting the emails',
    }[key] || 'Working'
  )
}

const TOOLS = {
  'seller documents': 'your company documents',
  'client documents': 'the prospect documents',
  'web search': 'the web',
  'news search': 'the news',
}

const DIRECTIONS = {
  oppose: 'Looked for evidence against it',
  outdated: 'Searched for signs the plan was dropped',
}

// One Researcher step in plain words: [icon, text, refused]. Uses the structured fields
// when the event has them; an old event without them stays a plain line. `run` gives the
// names and stored statements that replace ids (lib/plain.js).
export function researchWords(e, run) {
  if (!e.action) return ['search', plainText(e.text, run), e.kind === 'stopped']
  if (e.refused) return ['refused', `Stopped by a rule: ${e.reason ? plainText(e.reason, run) : 'no reason recorded'}`, true]
  const check = e.answer ? `. Check: ${answerWords(e.answer).toLowerCase()}` : ''
  if (e.action === 'search') {
    const lead = DIRECTIONS[e.direction] || 'Searched'
    return ['search', `${lead}${e.query ? ` \u201c${e.query}\u201d` : ''}${check}`, false]
  }
  if (e.action === 'read_page') {
    const site = siteName(e.url)
    return ['article', `Read an article${site ? ` on ${site}` : ''}${check}`, false]
  }
  if (e.action === 'read_docs') {
    return ['doc', `Read your company documents${e.query ? ` for \u201c${e.query}\u201d` : ''}${check}`, false]
  }
  if (e.action === 'finish') return ['flag', 'Finished its research', false]
  return ['search', plainText(e.text, run), false]
}

// The stage names main.py writes in the timeline, in plain words.
const STAGES = {
  'Company Context Extraction': 'Company context',
  'Client Data Collection': 'Client data collection',
  'Client Context Synthesis': 'Client context synthesis',
  'Need Matching': 'Need matching',
  Review: 'Review',
  'Cross-check': 'Second model check',
  Research: 'Research',
  'Approver Note and Report': 'Approver note and report',
  'Outreach Drafting': 'Outreach drafting',
}

// Any progress event in plain words: { icon, text, tone } where tone is 'fail', 'refused'
// or null. Text is what code wrote; nothing from pages or models.
export function eventWords(e, run) {
  const who = AGENT_NAMES[e.agent] || null
  if (e.agent === 'researcher' && (e.kind === 'step' || e.kind === 'stopped')) {
    const [icon, text, refused] = researchWords(e, run)
    return { icon, text, tone: refused ? 'refused' : null }
  }
  if (e.kind === 'tool') {
    const [verb, ...rest] = String(e.text || '').split(': ')
    const tool = TOOLS[rest.join(': ')] || rest.join(': ')
    const icon = tool === 'the news' ? 'article' : tool === 'the web' ? 'search' : 'doc'
    const did = verb === 'Started' ? 'is searching' : 'searched'
    const read = tool.includes('documents')
    return {
      icon,
      text: `${who || 'An agent'} ${read ? (verb === 'Started' ? 'is reading' : 'read') : did} ${tool}`,
      tone: null,
    }
  }
  if (e.kind === 'stage' || e.kind === 'failed') {
    const [name, ...rest] = String(e.text || '').split(': ')
    const word = rest.join(': ') || 'started'
    const text = `${STAGES[name] || name} ${word.toLowerCase()}`
    return e.kind === 'failed'
      ? { icon: 'x', text, tone: 'fail' }
      : { icon: word.toLowerCase().startsWith('started') ? 'play' : 'tickCircle', text, tone: null }
  }
  if (e.kind === 'warning') return { icon: 'errorDoc', text: plainText(e.text, run), tone: 'fail' }
  if (e.agent === 'cross_check') {
    return { icon: 'checks', text: plainText(String(e.text || '').replace(/^Cross-check:/, 'Second model:'), run), tone: null }
  }
  return { icon: 'tickCircle', text: plainText(e.text, run), tone: null }
}
