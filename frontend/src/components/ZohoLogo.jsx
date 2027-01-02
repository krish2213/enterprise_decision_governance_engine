// Zoho's own logo, never redrawn or recoloured. `hidden`: the words beside it say it all.
export default function ZohoLogo({ width = 260, height = 110, hidden }) {
  return <img src="/brand/zoho-crm.svg" alt={hidden ? '' : 'Zoho CRM'} className="zoho" style={{ width, height }} />
}
