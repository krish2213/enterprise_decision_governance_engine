// The agents and steps of a run, as the backend names them (edge/progress.py), with the
// icon and plain words the design uses. No invented values: everything shown comes from
// the run's stored progress, events and results.

import { ArrowLeftRight, BuildingComplex, CheckCheck, CircleCheck, CircleQuestionMark, CircleStop, FileText, Flag, Globe, Inbox, ListFilter, Mail, Newspaper, Play, Search, ThumbsUp, TriangleExclamationPoint } from 'lucide-react'

import { Confirmed, Failed, SentBack } from '../components/Status'
import { siteName } from './format'
import { answerWords, plainText } from './plain'

// Graph nodes in the design's order. `stage` is the progress stage the node runs in.
export const NODES = [
  { key: 'company_analyst', name: 'Company Analyst', icon: BuildingComplex, stage: 'company_context' },
  { key: 'client_collector', name: 'Client Collector', icon: Inbox, stage: 'client_collection' },
  { key: 'client_synthesizer', name: 'Client Synthesizer', icon: ListFilter, stage: 'client_synthesis' },
  { key: 'scorer', name: 'Scorer', icon: ArrowLeftRight, stage: 'need_matching' },
  { key: 'advocate', name: 'Advocate', icon: ThumbsUp, stage: 'review' },
  { key: 'skeptic', name: 'Skeptic', icon: CircleQuestionMark, stage: 'review' },
  { key: 'cross_check', name: 'Quality Assurance', icon: CheckCheck, stage: 'cross_check' },
  { key: 'researcher', name: 'Researcher', icon: Search, stage: 'research' },
  { key: 'reporter', name: 'Reporter', icon: FileText, stage: 'report' },
  { key: 'outreach_strategist', name: 'Outreach', icon: Mail, stage: 'outreach' },
]

// The Auditor works inside the Reporter's step: one node, one row, one name.
const byAgent = (field) => {
  const of = Object.fromEntries(NODES.map((n) => [n.key, n[field]]))
  return { ...of, auditor: of.reporter }
}
export const AGENT_NAMES = byAgent('name')
export const AGENT_ICONS = byAgent('icon')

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
      cross_check: 'Checking every claim',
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
  if (!e.action) return [Search, plainText(e.text, run), e.kind === 'stopped']
  if (e.refused) return [SentBack, `Stopped by a rule: ${e.reason ? plainText(e.reason, run) : 'no reason recorded'}`, true]
  const check = e.answer ? `. Check: ${answerWords(e.answer).toLowerCase()}` : ''
  if (e.action === 'search') {
    const lead = DIRECTIONS[e.direction] || 'Searched'
    return [Search, `${lead}${e.query ? ` \u201c${e.query}\u201d` : ''}${check}`, false]
  }
  if (e.action === 'read_page') {
    const site = siteName(e.url)
    return [Newspaper, `Read an article${site ? ` on ${site}` : ''}${check}`, false]
  }
  if (e.action === 'read_docs') {
    return [FileText, `Read your company documents${e.query ? ` for \u201c${e.query}\u201d` : ''}${check}`, false]
  }
  if (e.action === 'finish') return [Flag, 'Finished its research', false]
  return [Search, plainText(e.text, run), false]
}

// The stage names main.py writes in the timeline, in plain words.
const STAGES = {
  'Company Context Extraction': 'Company context',
  'Client Data Collection': 'Client data collection',
  'Client Context Synthesis': 'Client context synthesis',
  'Need Matching': 'Need matching',
  Review: 'Review',
  'Cross-check': 'Quality Assurance check',
  Research: 'Research',
  'Approver Note and Report': 'Approver note and report',
  'Outreach Drafting': 'Outreach drafting',
}

// The icon the server names for a line of the live activity (edge/activity.py).
const ICONS = {
  file: FileText,
  done: CircleCheck,
  news: Newspaper,
  web: Globe,
  search: Search,
  refused: SentBack,
  checks: CheckCheck,
  question: CircleQuestionMark,
  mail: Mail,
  stopped: CircleStop,
  warning: TriangleExclamationPoint,
}

// Any progress event in plain words: { icon, text, tone } where tone is 'fail', 'refused'
// or null. Text is what code wrote; nothing from pages or models.
export function eventWords(e, run) {
  // The server wrote the sentence; only a saved reason can still name an item by its id.
  if (e.icon) return { icon: ICONS[e.icon] || FileText, text: e.reason ? plainText(e.text, run) : e.text, tone: e.tone }
  const who = AGENT_NAMES[e.agent] || null
  if (e.agent === 'researcher' && (e.kind === 'step' || e.kind === 'stopped')) {
    const [icon, text, refused] = researchWords(e, run)
    return { icon, text, tone: refused ? 'refused' : null }
  }
  if (e.kind === 'tool') {
    const [verb, ...rest] = String(e.text || '').split(': ')
    const tool = TOOLS[rest.join(': ')] || rest.join(': ')
    const icon = tool === 'the news' ? Newspaper : tool === 'the web' ? Search : FileText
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
      ? { icon: Failed, text, tone: 'fail' }
      : { icon: word.toLowerCase().startsWith('started') ? Play : Confirmed, text, tone: null }
  }
  if (e.kind === 'warning') return { icon: TriangleExclamationPoint, text: plainText(e.text, run), tone: 'fail' }
  if (e.agent === 'cross_check') {
    return { icon: CheckCheck, text: plainText(String(e.text || '').replace(/^Cross-check: /, ''), run), tone: null }
  }
  return { icon: Confirmed, text: plainText(e.text, run), tone: null }
}
