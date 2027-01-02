import { withEdge } from '../components/Edge'
import { resetTimeLocal, retryTimeLocal } from './api'

// Plain words for the refusals and failures a person can meet: the mark, a bold line and a
// sentence (design: small states). `{edge}` is the product name, set by withEdge. Server
// text is shown only where it is already written for people.
export function errorWords(err) {
  switch (err?.kind) {
    case 'run_cap':
    case 'quota':
      return { mark: 'info', title: 'Today\u2019s limit is reached', text: `New analyses open again at ${resetTimeLocal()}. Past results still work.` }
    case 'active_run':
      return { mark: 'running', title: 'Another analysis is running', text: '{edge} runs one at a time.' }
    case 'no_text':
      return { mark: 'failed', title: 'This file has no readable text', text: 'It may be a scanned image. Add a PDF with selectable text, or a text file.' }
    case 'files_gone':
      return { mark: 'failed', title: 'Your files are gone', text: 'The server no longer has the files for this analysis. Add them again, then start.' }
    case 'code_limit':
      return {
        mark: 'info',
        title: 'Sign-in is paused for now',
        text: err.retryAt ? `Too many wrong codes came from this network. You can try again at ${retryTimeLocal(err.retryAt)}.` : 'Too many wrong codes came from this network. Try again in a few minutes.',
      }
    case 'needs_code':
      return { mark: 'failed', title: 'This needs the access code', text: 'Sign in to see it.' }
    case 'read_only_server':
      return { mark: 'info', title: 'Changes are switched off', text: 'This server is read-only.' }
    case 'uploads_off':
      return { mark: 'info', title: 'Uploads are switched off', text: 'This server takes no documents.' }
    case 'no_zoho':
      return { mark: 'info', title: 'Zoho sync isn\u2019t set up on the server', text: 'Nothing was sent.' }
    case 'network':
      if (err.offline) return { mark: 'notConfirmed', title: 'You\u2019re offline', text: 'Check your internet connection, then try again.' }
    // falls through: no answer while online means the server
    case 'unreachable':
      return { mark: 'notConfirmed', title: '{edge} isn\u2019t answering', text: 'It may be restarting. Try again in a moment.' }
    case 'not_found':
      return { mark: 'info', title: 'We can\u2019t find this analysis', text: 'The link may be old or mistyped.' }
    default:
      return { mark: 'failed', title: 'This couldn\u2019t load', text: err?.message || 'Something went wrong on our side. Please try again.' }
  }
}

// The same words in one line, for a form that has no room for a mark and a title.
export function friendlyMessage(err) {
  const { title, text } = errorWords(err)
  if (err?.kind === 'needs_code') return 'That access code was not accepted.'
  const known = err?.kind && !['error', 'conflict'].includes(err.kind)
  return withEdge(known ? `${title}. ${text}` : text)
}
