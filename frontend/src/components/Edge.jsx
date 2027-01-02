// The product name in its own lettering, at the size and colour of the text around it.
// Not for page titles, aria labels or file names: those are plain text.
export default function Edge() {
  return <span className="eg">edge</span>
}

// A fixed interface sentence with the name in it: "{edge} isn't answering". Never for text
// from a model, a page or a document.
export function withEdge(text) {
  const parts = String(text ?? '').split('{edge}')
  if (parts.length === 1) return text
  return parts.map((p, i) => (
    <span key={i}>
      {i > 0 && <Edge />}
      {p}
    </span>
  ))
}
