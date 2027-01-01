// The two halves of the edge mark, in one place: loading, sign in, the live run, the
// failure pages and the phone screen. `left` and `right` take props for each half (a
// class or a style to move it), `turn` for both together. `dark` is for ink backgrounds.
const LEFT = 'M299 113 A191.5 191.5 0 0 0 138 459 Z'
const RIGHT = 'M374 52 A191.5 191.5 0 0 1 212 398 Z'

export default function EdgeMark({ box = '104 30 364 451', dark, label, turn, left, right, ghost, slide, ...svg }) {
  return (
    <svg viewBox={box} focusable="false" role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true} {...svg}>
      <g {...turn}>
        <path d={LEFT} fill={dark ? '#FFFFFF' : '#14121F'} {...left} />
        {/* Where the right half will sit once it has come all the way down. */}
        {ghost && <path d={RIGHT} fill="none" stroke="#5A566B" strokeWidth="3" strokeDasharray="7 9" />}
        <g {...slide}>
          <path d={RIGHT} fill="#FF4D2E" {...right} />
        </g>
      </g>
    </svg>
  )
}
