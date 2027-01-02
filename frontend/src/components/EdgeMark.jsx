// The two halves of the edge mark, in one place: loading, sign in, the live run, the
// failure pages and the phone screen. `left` and `right` take props for each half (a
// class or a style to move it), `apart` for the group around each half, which moves on its
// own, and `turn` for both together. `dark` is for ink backgrounds.
const LEFT = 'M299 113 A191.5 191.5 0 0 0 138 459 Z'
const RIGHT = 'M374 52 A191.5 191.5 0 0 1 212 398 Z'

export default function EdgeMark({ box = '104 30 364 451', dark, label, turn, left, right, apart = [], ...svg }) {
  return (
    <svg viewBox={box} focusable="false" role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true} {...svg}>
      <g {...turn}>
        <g {...apart[0]}>
          <path d={LEFT} fill={dark ? '#FFFFFF' : '#14121F'} {...left} />
        </g>
        <g {...apart[1]}>
          <path d={RIGHT} fill="#FF4D2E" {...right} />
        </g>
      </g>
    </svg>
  )
}
