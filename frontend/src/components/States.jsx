import { friendlyMessage } from '../lib/api'
import { Alert, Icon, NotProven, Proven, Running, Waiting } from './Icon'

// The design's small states: a status mark, a bold line, a plain sentence and at most
// one action. Every message is words, never colour alone.

const MARKS = {
  waiting: (s) => <Waiting size={s} />,
  running: (s) => <Running size={s} />,
  proven: (s) => <Proven size={s} />,
  notProven: (s) => <NotProven size={s} />,
  alert: (s) => <Alert size={s} />,
  fail: (s) => <Alert size={s} tone="fail" />,
}

export function StateRow({ mark = 'alert', title, text, action, size = 44, as: Tag = 'li' }) {
  return (
    <Tag className={Tag === 'li' ? undefined : 'srow-row'}>
      {MARKS[mark](size)}
      <div style={{ flex: 1, minWidth: 0 }}>
        <p className="t">{title}</p>
        {text && <p className="d">{text}</p>}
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

export function ActionButton({ icon, children, dark, ...rest }) {
  return (
    <button type="button" className={`btn btn-sm${dark ? ' btn-dark' : ''}`} {...rest}>
      {icon && <Icon name={icon} />}
      {children}
    </button>
  )
}

// One error from the API, as the matching small state.
export function ErrorState({ error, onRetry, retryLabel = 'Try again' }) {
  const kind = error?.kind
  const titles = {
    not_found: 'Run not found',
    network: 'The connection was lost',
    unreachable: 'The server isn\u2019t answering',
    run_cap: 'Today\u2019s free limit is used up',
    quota: 'Today\u2019s free limit is used up',
    active_run: 'Another analysis is running',
    needs_code: 'Wrong access code',
    code_limit: 'Sign-in is paused for now',
    no_text: 'This file has no readable text',
  }
  const mark = kind === 'unreachable' || kind === 'network' ? 'notProven' : kind === 'active_run' ? 'running' : 'fail'
  return (
    <StateBlock
      mark={mark}
      title={titles[kind] || 'Something went wrong'}
      text={friendlyMessage(error)}
      action={
        onRetry ? (
          <ActionButton icon="replace" onClick={onRetry}>
            {retryLabel}
          </ActionButton>
        ) : null
      }
    />
  )
}
