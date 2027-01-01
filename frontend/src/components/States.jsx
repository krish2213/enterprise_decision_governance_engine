import { RotateCw } from 'lucide-react'

import { errorWords } from '../lib/errorWords'
import { withEdge } from './Edge'
import Status from './Status'

// The design's small states: a status mark, a bold line, a plain sentence and at most
// one action. Every message is words, never colour alone.
export function StateRow({ mark = 'info', title, text, action, size = 44, as: Tag = 'li' }) {
  return (
    <Tag className={Tag === 'li' ? undefined : 'srow-row'}>
      <Status is={mark} size={size} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <p className="t">{withEdge(title)}</p>
        {text && <p className="d">{withEdge(text)}</p>}
      </div>
      {action && (
        <div className="srow-a" style={{ '--m': `${size + 20}px` }}>
          {action}
        </div>
      )}
    </Tag>
  )
}

export function StateBlock(props) {
  return (
    <ul className="srow">
      <StateRow {...props} />
    </ul>
  )
}

export function TryAgain({ onClick, children = 'Try again' }) {
  return (
    <button type="button" className="btn btn-sm" onClick={onClick}>
      <RotateCw size={20} />
      {children}
    </button>
  )
}

// A part of a page that failed: one line with Try again, the rest keeps working. A whole
// page that failed is PageFailure.
export function ErrorState({ error, onRetry }) {
  return <StateBlock {...errorWords(error)} action={onRetry ? <TryAgain onClick={onRetry} /> : null} />
}
