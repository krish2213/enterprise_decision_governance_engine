// Temporary: a screen not built yet in this step of the build.
export default function Building({ title }) {
  return (
    <main id="main" className="pad page">
      <h1 style={{ fontSize: 26, fontWeight: 600 }}>{title}</h1>
      <p className="muted" style={{ marginTop: 8 }}>
        This screen is being rebuilt.
      </p>
    </main>
  )
}
