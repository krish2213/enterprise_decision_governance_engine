// Inline line icons, paths taken from the approved design. Decorative by default
// (aria-hidden); give `label` when the icon alone carries meaning.

export const PATHS = {
  search: 'M10.5 4a6.5 6.5 0 1 0 0 13a6.5 6.5 0 0 0 0-13z M15.5 15.5L20 20',
  checks: 'M3 13l4 4L16 8 M11 16l1.5 1.5L21 9',
  person: 'M12 4a4 4 0 1 0 0 8a4 4 0 0 0 0-8z M4.5 20c1-4 4-5.5 7.5-5.5s6.5 1.5 7.5 5.5',
  arrow: 'M4 12h15 M13 6l6 6l-6 6',
  download: 'M12 4v11 M7 10.5l5 5l5-5 M5 20h14',
  upload: 'M12 16V5 M7 9.5l5-5l5 5 M5 20h14',
  tick: 'M6 12.5l4 4L18 8',
  tickCircle: 'M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18z M8 12.3l2.8 2.8L16 9.6',
  help: 'M9 9a3 3 0 1 1 4.5 2.6c-1 .6-1.5 1.2-1.5 2.4 M12 17.5v.1 M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 0 0 0-17z',
  pencil: 'M4 20l1-4.5L15.5 5l3.5 3.5L8.5 19z',
  x: 'M6.5 6.5l11 11 M17.5 6.5l-11 11',
  external: 'M13 5h6v6 M19 5l-9 9 M17 14v5H5V7h5',
  errorDoc: 'M6 3h8l4 4v14H6z M12 10v4 M12 17.4v.1',
  pause: 'M8 5v14 M16 5v14',
  play: 'M7 5l11 7l-11 7z',
  article: 'M4 5h16v14H4z M4 9.5h16 M8 14h7',
  refused: 'M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 0 0 0-17z M6 6l12 12',
  flag: 'M6 21V4h11l-2 4l2 4H6',
  building: 'M5 20V5h9v15 M14 10h5v10 M8 9h3 M8 13h3 M3 20h18',
  collect: 'M12 4v9 M8 9.5l4 4l4-4 M4 14v6h16v-6',
  filter: 'M4 5h16l-6 8v6l-4-2v-4z',
  swap: 'M4 8h11 M12 5l3 3l-3 3 M20 16H9 M12 13l-3 3l3 3',
  up: 'M12 20V6 M6 11l6-6l6 6',
  report: 'M6 3h8l4 4v14H6z M14 3v4h4 M9 12h6 M9 16h6',
  mail: 'M4 6h16v12H4z M4 7l8 6l8-6',
  replace: 'M19 12a7 7 0 1 1-2.5-5.4 M17 3v4h-4',
  trash: 'M5 7h14 M10 7V4h4v3 M7 7l1 13h8l1-13',
  plus: 'M12 5v14 M5 12h14',
  doc: 'M6 3h8l4 4v14H6z M14 3v4h4',
  eye: 'M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12z M12 9.2a2.8 2.8 0 1 0 0 5.6a2.8 2.8 0 0 0 0-5.6z',
  eyeOff:
    'M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12z M12 9.2a2.8 2.8 0 1 0 0 5.6a2.8 2.8 0 0 0 0-5.6z M4 4l16 16',
}

export function Icon({ name, size = 20, stroke = 'currentColor', width = 1.9, label, style }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
      style={{
        flex: 'none',
        fill: 'none',
        stroke,
        strokeWidth: width,
        strokeLinecap: 'round',
        strokeLinejoin: 'round',
        ...style,
      }}
    >
      <path d={PATHS[name]} />
    </svg>
  )
}

// Status marks. Meaning is never by colour alone: each comes with words beside it, or
// with `label` for screen readers when it stands alone.
function Svg({ size, label, className, children, style }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      className={className}
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
      style={{ flex: 'none', ...style }}
    >
      {children}
    </svg>
  )
}

export function Waiting({ size = 44, label }) {
  return (
    <Svg size={size} label={label}>
      <circle cx="12" cy="12" r="10" fill="none" stroke="#A9AEBE" strokeWidth="2" />
    </Svg>
  )
}

export function Running({ size = 44, label }) {
  return (
    <Svg size={size} label={label} className="spin">
      <circle cx="12" cy="12" r="10" fill="none" stroke="#DCE0EA" strokeWidth="2.4" />
      <path d="M12 2a10 10 0 0 1 10 10" fill="none" stroke="#FF4D2E" strokeWidth="2.4" strokeLinecap="round" />
    </Svg>
  )
}

export function Proven({ size = 44, label, fill = '#14121F', tickColor = '#FFFFFF' }) {
  return (
    <Svg size={size} label={label}>
      <circle cx="12" cy="12" r="11" fill={fill} />
      <path d="M7 12.4l3.4 3.4L17 9" fill="none" stroke={tickColor} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </Svg>
  )
}

export function NotProven({ size = 44, label, color = '#77738A' }) {
  return (
    <Svg size={size} label={label}>
      <circle cx="12" cy="12" r="10" fill="none" stroke={color} strokeWidth="2" strokeDasharray="4 3.4" />
    </Svg>
  )
}

export function Alert({ size = 44, label, tone = 'ink' }) {
  const stroke = tone === 'fail' ? '#A3243A' : '#14121F'
  return (
    <Svg size={size} label={label}>
      <g fill="none" stroke={stroke} strokeWidth="1.75" strokeLinecap="round">
        <circle cx="12" cy="12" r="9.5" />
        <path d="M12 7v6 M12 16.6v.1" />
      </g>
    </Svg>
  )
}
