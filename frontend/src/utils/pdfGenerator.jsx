/**
 * pdfGenerator.jsx — @react-pdf/renderer B2B Compatibility Report
 *
 * Install: npm install @react-pdf/renderer
 */

import { pdf, Image } from '@react-pdf/renderer'
import {
  Document, Page, View, Text, StyleSheet,
} from '@react-pdf/renderer'

// ── Clean score/math language from LLM text ───────────────────────────────────
const cleanNote = (text) => {
  if (!text) return ''
  return text
    .replace(/Score\s+[+-]?\d+\.\d+\s*\(\d+\.\d+\s*→\s*\d+\.\d+\)\.\s*/gi, '')
    .replace(/Score\s+unchanged\s*\(\d+\.\d+\)\.\s*/gi, '')
    .replace(/Score\s+adjusted\s+\w+\s+[+-]?\d+\.\d+\s*\([^)]+\)\s*(after governance review\.)?\s*/gi, '')
    .replace(/\d+\.\d+\s*→\s*\d+\.\d+/g, '')
    .replace(/^[+-]\d+\.\d+\s*/g, '')
    .trim()
}

const scoreColor = (val) => {
  const v = parseFloat(val) || 0
  if (v >= 0.6) return '#16a34a'
  if (v >= 0.3) return '#d97706'
  return '#dc2626'
}

// ── Palette ───────────────────────────────────────────────────────────────────
const MAUVE  = '#7c3abf'
const TEXT   = '#1a1028'
const SUB    = '#374151'
const MUTED  = '#9ca3af'
const BORDER = '#e5e7eb'
const WHITE  = '#ffffff'
const AMBER  = '#d97706'
const LIGHT_BG = '#f9f8fc'

// ── Uniform Styles - Consistent font sizing ────────────────────────────────────
const S = StyleSheet.create({
  page: {
    backgroundColor: WHITE,
    paddingHorizontal: 40,
    paddingTop: 32,
    paddingBottom: 48,
    fontFamily: 'Helvetica',
  },

  // Header bar with logo position
  headerBar: {
    position: 'absolute',
    top: 0, left: 0, right: 0,
    height: 28,
    backgroundColor: MAUVE,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: 40,
  },
  headerText: {
    color: WHITE,
    fontSize: 8,
    fontWeight: 'bold',
    textTransform: 'uppercase',
  },

  // Logo container - positioned in top right corner without breaking layout
  logoContainer: {
    position: 'absolute',
    top: 8,
    right: 40,
    zIndex: 10,
  },
  logoImage: {
    width: 28,
    height: 28,
    objectFit: 'contain',
  },

  // Footer
  footer: {
    position: 'absolute',
    bottom: 16, left: 40, right: 40,
    borderTopWidth: 0.5,
    borderTopColor: BORDER,
    paddingTop: 8,
    flexDirection: 'row',
    justifyContent: 'space-between',
  },
  footerText: {
    fontSize: 8,
    color: MUTED,
    fontWeight: 'normal',
  },

  // Content area (below header bar)
  content: {
    marginTop: 36,
    flex: 1,
  },

  // Page title
  pageTitle: {
    fontSize: 20,
    fontWeight: 'bold',
    color: TEXT,
    marginBottom: 4,
  },
  pageTitleRule: {
    height: 2,
    backgroundColor: MAUVE,
    marginBottom: 14,
  },

  // Section heading
  sectionHead: {
    fontSize: 10,
    fontWeight: 'bold',
    color: MAUVE,
    textTransform: 'uppercase',
    letterSpacing: 0.8,
    marginBottom: 3,
  },
  sectionRule: {
    height: 1,
    backgroundColor: MAUVE,
    width: 48,
    marginBottom: 8,
  },

  // Divider rule
  rule: {
    height: 0.5,
    backgroundColor: BORDER,
    marginVertical: 12,
  },

  // Body text - JUSTIFIED
  bodyText: {
    fontSize: 10,
    color: SUB,
    lineHeight: 1.6,
    marginBottom: 8,
    fontWeight: 'normal',
    textAlign: 'justify',
  },

  // KV row
  kvRow: {
    flexDirection: 'row',
    borderBottomWidth: 0.5,
    borderBottomColor: '#f3f4f6',
    paddingVertical: 5,
    textAlign: 'justify',
  },
  kvLabel: {
    width: 100,
    fontSize: 8,
    fontWeight: 'bold',
    color: MUTED,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    paddingRight: 8,
  },
  kvValue: {
    flex: 1,
    fontSize: 10,
    fontWeight: 'normal',
    color: TEXT,
  },
  kvValueBold: {
    flex: 1,
    fontSize: 10,
    fontWeight: 'bold',
    color: TEXT,
  },

  // Pills row
  pillsRow: {
    flexDirection: 'row',
    gap: 8,
    marginBottom: 12,
  },
  pill: {
    flex: 1,
    borderWidth: 0.5,
    borderColor: BORDER,
    borderRadius: 6,
    padding: 8,
    borderTopWidth: 2,
  },
  pillLabel: {
    fontSize: 8,
    fontWeight: 'bold',
    color: MUTED,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginBottom: 3,
  },
  pillValue: {
    fontSize: 18,
    fontWeight: 'bold',
  },

  // Legal advisory block - JUSTIFIED TEXT
  legalAdvisory: {
    backgroundColor: '#fef9e6',
    borderLeftWidth: 3,
    borderLeftColor: AMBER,
    borderRadius: 4,
    padding: 12,
    marginVertical: 12,
  },
  legalTitle: {
    fontSize: 8,
    fontWeight: 'bold',
    color: AMBER,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginBottom: 8,
  },
  legalText: {
    fontSize: 8.5,
    color: SUB,
    lineHeight: 1.5,
    fontWeight: 'normal',
    marginBottom: 4,
    textAlign: 'justify',
  },
  legalBullet: {
    fontSize: 8,
    color: SUB,
    lineHeight: 1.5,
    marginLeft: 8,
    marginBottom: 3,
    textAlign: 'justify',
  },

  // Next action block
  nextAction: {
    borderLeftWidth: 3,
    borderLeftColor: AMBER,
    backgroundColor: '#fffbeb',
    borderRadius: 4,
    padding: 12,
    marginTop: 20,
    marginBottom: 20,
  },
  nextActionLabel: {
    fontSize: 8,
    fontWeight: 'bold',
    color: AMBER,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginBottom: 4,
  },
  nextActionText: {
    fontSize: 11,
    fontWeight: 'normal',
    color: TEXT,
    lineHeight: 1.4,
    textAlign: 'justify',
  },

  // Governance block - JUSTIFIED TEXT
  govBlock: {
    borderLeftWidth: 2,
    borderLeftColor: MAUVE,
    backgroundColor: '#f5f3ff',
    borderRadius: 4,
    padding: 10,
    marginVertical: 8,
  },
  govLabel: {
    fontSize: 9,
    fontWeight: 'bold',
    color: MAUVE,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
    marginBottom: 3,
  },
  govText: {
    fontSize: 10,
    color: SUB,
    lineHeight: 1.5,
    fontWeight: 'normal',
    textAlign: 'justify',
  },

  // Dim table
  dimTableHeader: {
    flexDirection: 'row',
    backgroundColor: MAUVE,
    paddingVertical: 6,
    paddingHorizontal: 4,
  },
  dimTableHeaderCell: {
    fontSize: 8,
    fontWeight: 'bold',
    color: WHITE,
    textTransform: 'uppercase',
    letterSpacing: 0.5,
  },
  dimRow: {
    flexDirection: 'row',
    paddingVertical: 6,
    paddingHorizontal: 4,
    borderBottomWidth: 0.5,
    borderBottomColor: '#f3f4f6',
    alignItems: 'center',
  },
  dimCell: {
    fontSize: 9,
    color: TEXT,
    fontWeight: 'normal',
  },
  dimCellBold: {
    fontSize: 9,
    fontWeight: 'bold',
    color: TEXT,
  },

  // CRM grid
  crmGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    marginBottom: 12,
  },
  crmCell: {
    width: '48%',
    backgroundColor: LIGHT_BG,
    borderWidth: 0.5,
    borderColor: '#ede9f5',
    borderRadius: 5,
    padding: 8,
  },
  crmCellLabel: {
    fontSize: 7,
    fontWeight: 'bold',
    color: MUTED,
    textTransform: 'uppercase',
    letterSpacing: 0.5,
    marginBottom: 3,
  },
  crmCellValue: {
    fontSize: 10,
    fontWeight: 'bold',
    color: TEXT,
  },

  // Cover - CENTERED VERTICALLY
  coverContainer: {
    flex: 1,
    justifyContent: 'center',
  },
  coverBar: {
    position: 'absolute',
    top: 0, left: 0, right: 0,
    height: 36,
    backgroundColor: MAUVE,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: 40,
  },
  coverTitle: {
    marginBottom: 30,
  },
  coverTitleLine: {
    fontSize: 36,
    fontWeight: 'bold',
    lineHeight: 1.1,
  },
  coverOrgLabel: {
    fontSize: 8,
    fontWeight: 'bold',
    color: MUTED,
    textTransform: 'uppercase',
    letterSpacing: 1,
    marginBottom: 4,
  },
  coverOrgName: {
    fontSize: 22,
    fontWeight: 'bold',
    color: TEXT,
    marginBottom: 16,
  },
  coverCard: {
    borderWidth: 1,
    borderColor: BORDER,
    borderRadius: 8,
    overflow: 'hidden',
    marginTop: 8,
    marginBottom: 20,
  },
  coverCardAccent: { height: 4 },
  coverCardBody: { padding: 14 },
  coverCardRow: {
    flexDirection: 'row',
    marginBottom: 12,
  },
  coverCardCol: {
    flex: 1,
    paddingRight: 10,
    marginRight: 10,
    borderRightWidth: 0.5,
    borderRightColor: '#f3f4f6',
  },
  coverCardColLast: { flex: 1 },
  coverColLabel: {
    fontSize: 7,
    fontWeight: 'bold',
    color: MUTED,
    textTransform: 'uppercase',
    letterSpacing: 0.8,
    marginBottom: 2,
  },
  coverColValue: {
    fontSize: 14,
    fontWeight: 'bold',
  },
  coverFooter: {
    marginTop: 'auto',
    paddingTop: 12,
    borderTopWidth: 0.5,
    borderTopColor: BORDER,
  },
  coverFooterText: {
    fontSize: 8,
    color: MUTED,
    fontWeight: 'normal',
    textAlign: 'center',
  },
})


// ── Reusable components ───────────────────────────────────────────────────────

const PageHeader = ({ principalCompanyName, targetOrgName, showLogo = true }) => (
  <>
    <View style={S.headerBar} fixed>
      <Text style={S.headerText}>EDGE : B2B Compatibility Engine</Text>
      <Text style={S.headerText}>{principalCompanyName} x {targetOrgName}</Text>
    </View>

  </>
)

const PageFooter = () => (
  <View style={S.footer} fixed>
    <Text style={S.footerText}>AI assisted Enterprise Decision Governance</Text>
    <Text
      style={S.footerText}
      render={({ pageNumber, totalPages }) => `Page ${pageNumber} of ${totalPages}`}
    />
  </View>
)

const SectionHead = ({ children }) => (
  <View>
    <Text style={S.sectionHead}>{children}</Text>
    <View style={S.sectionRule} />
  </View>
)

const Rule = () => <View style={S.rule} />

const KVRow = ({ label, value, color, bold = false }) => (
  <View style={S.kvRow}>
    <Text style={S.kvLabel}>{label}</Text>
    <Text style={[bold ? S.kvValueBold : S.kvValue, color ? { color } : {}]}>{value || 'N/A'}</Text>
  </View>
)

// ── Cover Page - Centered vertically (no logo on cover) ───────────────────────

const CoverPage = ({ verdict, scores, targetOrgName, principalCompanyName }) => {
  const isProceed = verdict.final_verdict === 'Proceed'
  const vcColor   = isProceed ? '#16a34a' : '#dc2626'
  const sPct      = ((scores.reviewed_score || 0) * 100).toFixed(1)
  const dateStr   = new Date().toLocaleDateString('en-IN', { year: 'numeric', month: 'long', day: 'numeric' })

  return (
    <Page size="A4" style={S.page}>
      {/* Top bar */}
      <View style={S.coverBar}>
        <Text style={S.headerText}>B2B Compatibility Engine</Text>
        <Text style={[S.headerText, { color: '#d8b4fe' }]}>Generated {dateStr}</Text>
      </View>

      {/* Centered content */}
      <View style={S.coverContainer}>
        {/* Title */}
        <View style={S.coverTitle}>
          <Text style={[S.coverTitleLine, { color: TEXT }]}>Compatibility</Text>
          <Text style={[S.coverTitleLine, { color: MAUVE }]}>Intelligence</Text>
          <Text style={[S.coverTitleLine, { color: MUTED }]}>Report</Text>
        </View>

        {/* Principal Company */}
        <View style={{ marginBottom: 8 }}>
          <Text style={S.coverOrgLabel}>Principal Company</Text>
          <Text style={S.coverOrgName}>{principalCompanyName || 'Not specified'}</Text>
        </View>

        {/* Target Organisation */}
        <View style={{ borderBottomWidth: 0.5, borderBottomColor: BORDER, paddingBottom: 10 }}>
          <Text style={S.coverOrgLabel}>Target Organisation</Text>
          <Text style={S.coverOrgName}>{targetOrgName}</Text>
        </View>

        {/* Verdict card */}
        <View style={S.coverCard}>
          <View style={[S.coverCardAccent, { backgroundColor: vcColor }]} />
          <View style={S.coverCardBody}>
            <View style={S.coverCardRow}>
              <View style={S.coverCardCol}>
                <Text style={S.coverColLabel}>Final Verdict</Text>
                <Text style={[S.coverColValue, { color: vcColor }]}>
                  {verdict.final_verdict || (isProceed ? 'Proceed' : 'Do Not Proceed')}
                </Text>
              </View>
              <View style={S.coverCardCol}>
                <Text style={S.coverColLabel}>Compatibility Score</Text>
                <Text style={[S.coverColValue, { color: MAUVE }]}>{sPct}%</Text>
              </View>
              <View style={S.coverCardColLast}>
                <Text style={S.coverColLabel}>Confidence Level</Text>
                <Text style={[S.coverColValue, { color: '#4b5563' }]}>{verdict.confidence_level || 'N/A'}</Text>
              </View>
            </View>
          </View>
        </View>
      </View>

      {/* Footer */}
      <View style={S.coverFooter}>
        <Text style={S.coverFooterText}>
          AI assisted Enterprise Decision Governance | AI-generated · Human review required before any business decision.
        </Text>
      </View>
    </Page>
  )
}

// ── Page 2: Executive Summary with Legal Advisory ────────────────────────────

const ExecutiveSummaryPage = ({ verdict, scores, targetOrgName, principalCompanyName }) => {
  const isProceed = verdict.final_verdict === 'Proceed'
  const vcColor   = isProceed ? '#16a34a' : '#dc2626'
  const sPct      = ((scores.reviewed_score || 0) * 100).toFixed(1)
  const initPct   = ((scores.initial_score || 0) * 100).toFixed(1)
  const delta     = scores.delta || 0
  const dColor    = delta >= 0 ? '#16a34a' : '#dc2626'
  const dStr      = (delta >= 0 ? '+' : '') + (delta * 100).toFixed(1) + '%'

  return (
    <Page size="A4" style={S.page}>
      <PageHeader principalCompanyName={principalCompanyName} targetOrgName={targetOrgName} showLogo={true} />
      <PageFooter />
      <View style={S.content}>
        <Text style={S.pageTitle}>Executive Summary</Text>
        <View style={S.pageTitleRule} />

        {/* Legal Advisory Section */}
        <View style={S.legalAdvisory}>
          <Text style={S.legalTitle}>Report Advisory & Scope Definition</Text>
          <Text style={S.legalText}>
            In this report, the term <Text style={{ fontWeight: 'bold' }}>Principal Company</Text> refers to{' '}
            <Text style={{ fontWeight: 'bold', color: MAUVE }}>{principalCompanyName || 'the evaluating organisation'}</Text>{' '}
            — the entity conducting this lead analysis and compatibility assessment.
          </Text>
          <Text style={S.legalText}>
            The intended target client evaluated in this report is{' '}
            <Text style={{ fontWeight: 'bold', color: MAUVE }}>{targetOrgName}</Text>.
          </Text>
          <Text style={S.legalText}>
            <Text style={{ fontWeight: 'bold' }}>Data Sources & Methodology:</Text> 
          </Text>
          <Text style={S.legalBullet}>• Publicly available digital presence (website, news, financial disclosures)</Text>
          <Text style={S.legalBullet}>• Public business signals and market intelligence</Text>
          <Text style={S.legalBullet}>• Internal company documents (if provided — optional)</Text>
          <Text style={S.legalBullet}>• AI-powered multi-agent analysis and governance review</Text>
          
          <Text style={[S.legalText, { marginTop: 6 }]}>
            <Text style={{ fontWeight: 'bold' }}> Important Notice:</Text> This report is AI-generated for lead evaluation 
            and commercial hedging purposes only. The compatibility scores, recommendations, and analysis are derived from 
            available data sources and may not capture all nuances of a potential business relationship.
          </Text>
          <Text style={[S.legalText, { marginTop: 4 }]}>
            <Text style={{ fontWeight: 'bold' }}>Human Review Required:</Text> All findings, particularly the final verdict 
            and next action recommendations, must be reviewed and validated by qualified business 
            development personnel before any commercial decision is made. 
          </Text>
        </View>

        {/* Score pills */}
        <View style={S.pillsRow}>
          <View style={[S.pill, { borderTopColor: MUTED }]}>
            <Text style={S.pillLabel}>Primary Score</Text>
            <Text style={[S.pillValue, { color: '#6b7280' }]}>{initPct}%</Text>
          </View>
          <View style={[S.pill, { borderTopColor: MAUVE }]}>
            <Text style={S.pillLabel}>Reviewed Score</Text>
            <Text style={[S.pillValue, { color: MAUVE }]}>{sPct}%</Text>
          </View>
          <View style={[S.pill, { borderTopColor: dColor }]}>
            <Text style={S.pillLabel}>Score Delta</Text>
            <Text style={[S.pillValue, { color: dColor }]}>{dStr}</Text>
          </View>
        </View>

        <Rule />

        <SectionHead>AI Verdict & Confidence</SectionHead>
        <View style={{ marginBottom: 10 }}>
          <KVRow label="Final Verdict" value={verdict.final_verdict || (isProceed ? 'Proceed' : 'Do Not Proceed')} color={vcColor} bold={true} />
          <KVRow label="Confidence Level" value={verdict.confidence_level} color={MAUVE} bold={true} />
          <KVRow label="Primary Reason" value={verdict.primary_reason} color={SUB} bold={false} />
          {verdict.confidence_reasoning
            ? <KVRow label="Confidence Basis" value={verdict.confidence_reasoning} color={SUB} bold={false} />
            : null}
        </View>
      </View>
    </Page>
  )
}

// ── Page 3: Narrative Sections ───────────────────────────────────────────────

const NarrativePage = ({ report, principalCompanyName, targetOrgName }) => {
  return (
    <Page size="A4" style={S.page}>
      <PageHeader principalCompanyName={principalCompanyName} targetOrgName={targetOrgName} showLogo={true} />
      <PageFooter />
      <View style={S.content}>
        <Text style={S.pageTitle}>Company Analysis</Text>
        <View style={S.pageTitleRule} />

        <SectionHead>Principal Company Profile</SectionHead>
        <Text style={S.bodyText}>{cleanNote(report.principal_company_summary) || 'Not available.'}</Text>

        <SectionHead>Target Client Profile</SectionHead>
        <Text style={S.bodyText}>{cleanNote(report.target_client_summary) || 'Not available.'}</Text>

        <SectionHead>Suitability Assessment</SectionHead>
        <Text style={S.bodyText}>{cleanNote(report.suitability_statement) || 'Not available.'}</Text>

        <SectionHead>Strategic Positioning Note</SectionHead>
        <Text style={S.bodyText}>{cleanNote(report.positioning_note) || 'Not available.'}</Text>
      </View>
    </Page>
  )
}

// ── Page 4: Dimension Analysis (Score Summary + Governance Note) ─────────────

const DimensionSummaryPage = ({ scores, principalCompanyName, targetOrgName }) => {
  const isProceed = (scores.reviewed_score || 0) >= 0.6
  const vcColor   = isProceed ? '#16a34a' : '#dc2626'
  const sPct      = ((scores.reviewed_score || 0) * 100).toFixed(1)
  const initPct   = ((scores.initial_score || 0) * 100).toFixed(1)
  const adjNote   = cleanNote(scores.adjustment_note)

  return (
    <Page size="A4" style={S.page}>
      <PageHeader principalCompanyName={principalCompanyName} targetOrgName={targetOrgName} showLogo={true} />
      <PageFooter />
      <View style={S.content}>
        <Text style={S.pageTitle}>Compatibility Dimension Analysis</Text>
        <View style={S.pageTitleRule} />

        <SectionHead>Score Summary</SectionHead>
        <View style={{ marginBottom: 8 }}>
          <KVRow label="Primary Score"    value={initPct + '%'} color="#6b7280" bold={true} />
          <KVRow label="Reviewed Score"   value={sPct + '%'}    color={MAUVE}   bold={true} />
          <KVRow label="Classification"   value={isProceed ? 'Proceed' : 'Do Not Proceed'} color={vcColor} bold={true} />
        </View>

        {adjNote ? (
          <View style={S.govBlock}>
            <Text style={S.govLabel}>Governance Audit Reasoning</Text>
            <Text style={S.govText}>{adjNote}</Text>
          </View>
        ) : null}
      </View>
    </Page>
  )
}

// ── Page 5: Dimension Breakdown Table + Next Action ─────────────────────────

const DimensionBreakdownPage = ({ scores, principalCompanyName, targetOrgName, nextAction }) => {
  const breakdown = scores.reasoning_breakdown || {}
  
  const COL_W = {
    dim: 113,
    fields: 196,
    score: 77,
    weight: 62,
    contrib: 67
  }

  return (
    <Page size="A4" style={S.page}>
      <PageHeader principalCompanyName={principalCompanyName} targetOrgName={targetOrgName} showLogo={true} />
      <PageFooter />
      <View style={S.content}>
        <Text style={S.pageTitle}>Dimension Breakdown</Text>
        <View style={S.pageTitleRule} />

        {/* Table header */}
        <View style={[S.dimTableHeader, { flexDirection: 'row', width: '100%' }]}>
          <View style={{ width: COL_W.dim }}>
            <Text style={S.dimTableHeaderCell}>Dimension</Text>
          </View>
          <View style={{ width: COL_W.fields }}>
            <Text style={S.dimTableHeaderCell}>Company Fields</Text>
          </View>
          <View style={{ width: COL_W.score }}>
            <Text style={[S.dimTableHeaderCell, { textAlign: 'center' }]}>Lead Score</Text>
          </View>
          <View style={{ width: COL_W.weight }}>
            <Text style={[S.dimTableHeaderCell, { textAlign: 'center' }]}>Weight</Text>
          </View>
          <View style={{ width: COL_W.contrib }}>
            <Text style={[S.dimTableHeaderCell, { textAlign: 'right' }]}>Contribution</Text>
          </View>
        </View>

        {/* Table rows */}
        {Object.entries(breakdown).map(([dim, data], idx) => {
          const cosVal  = typeof data === 'object' ? data.cosine_similarity : data
          const weight  = typeof data === 'object' ? data.weight : null
          const wtd     = typeof data === 'object' ? data.weighted_score : null
          const flds    = typeof data === 'object' && data.company_fields_used ? data.company_fields_used : []
          const simVal  = parseFloat(cosVal) || 0
          const simStr  = (simVal * 100).toFixed(1)
          const sc      = scoreColor(simVal)
          const dimLabel = dim.replace('target_','').replace(/_/g,' ').replace(/\b\w/g,l=>l.toUpperCase())
          const fieldsStr = flds.map(f => f.replace(/_/g,' ').replace(/\b\w/g,l=>l.toUpperCase())).join(', ')
          const wStr    = weight != null ? Math.round(parseFloat(weight)*100)+'%' : '—'
          const cStr    = wtd != null ? (parseFloat(wtd)*100).toFixed(2)+'%' : '—'
          const rowBg   = idx % 2 === 0 ? WHITE : LIGHT_BG

          return (
            <View key={dim} style={[S.dimRow, { backgroundColor: rowBg, flexDirection: 'row', width: '100%' }]}>
              <View style={{ width: COL_W.dim }}>
                <Text style={S.dimCellBold}>{dimLabel}</Text>
              </View>
              <View style={{ width: COL_W.fields }}>
                <Text style={S.dimCell}>{fieldsStr || '—'}</Text>
              </View>
              <View style={{ width: COL_W.score, alignItems: 'center', justifyContent: 'center' }}>
                <Text style={[S.dimCellBold, { color: sc, textAlign: 'center', width: '100%' }]}>{simStr}%</Text>
              </View>
              <View style={{ width: COL_W.weight, alignItems: 'center', justifyContent: 'center' }}>
                <Text style={[S.dimCell, { textAlign: 'center', width: '100%' }]}>{wStr}</Text>
              </View>
              <View style={{ width: COL_W.contrib, alignItems: 'flex-end', justifyContent: 'center' }}>
                <Text style={[S.dimCellBold, { color: MAUVE, textAlign: 'right', width: '100%' }]}>{cStr}</Text>
              </View>
            </View>
          )
        })}

        <Text style={{ fontSize: 9, color: MUTED, marginTop: 12, fontWeight: 'normal', lineHeight: 1.5, textAlign: 'center' }}>
          Lead Score = semantic alignment per dimension. Contribution = Lead Score × Weight.
        </Text>

        {nextAction && (
          <View style={S.nextAction}>
            <Text style={S.nextActionLabel}>Recommended Next Action</Text>
            <Text style={S.nextActionText}>{nextAction}</Text>
          </View>
        )}
      </View>
    </Page>
  )
}

// ── Page 6: CRM Integration ──────────────────────────────────────────────────

const CRMPage = ({ crm, lead, scores, principalCompanyName, targetOrgName }) => {
  const crmOk    = crm.status === 'success'
  const crmColor = crmOk ? '#16a34a' : '#dc2626'
  const crmBg    = crmOk ? '#f0fdf4' : '#fef2f2'
  const sPct     = ((scores.reviewed_score || 0) * 100).toFixed(1)
  const initPct  = ((scores.initial_score || 0) * 100).toFixed(1)
  const adjNote  = cleanNote(scores.adjustment_note)

  return (
    <Page size="A4" style={S.page}>
      <PageHeader principalCompanyName={principalCompanyName} targetOrgName={targetOrgName} showLogo={true} />
      <PageFooter />
      <View style={S.content}>
        <Text style={S.pageTitle}>CRM Integration</Text>
        <View style={S.pageTitleRule} />

        <View style={{
          backgroundColor: crmBg,
          borderLeftWidth: 3,
          borderLeftColor: crmColor,
          borderRadius: 5,
          padding: 10,
          marginBottom: 12,
        }}>
          <Text style={{ fontSize: 11, fontWeight: 'bold', color: crmColor }}>
            {crmOk ? 'Lead Successfully Created in Zoho CRM' : 'CRM Push Failed'}
          </Text>
          <Text style={{ fontSize: 9, color: SUB, marginTop: 2, fontWeight: 'normal' }}>
            {crm.ui_message || ''}
          </Text>
        </View>

        <SectionHead>Zoho CRM Lead Record</SectionHead>
        <View style={S.crmGrid}>
          {[
            ['CRM Status',  (crm.status || 'N/A').toUpperCase(), crmColor],
            ['Lead ID',     crm.lead_id ? '#' + String(crm.lead_id).slice(-10) : 'N/A', MAUVE],
            ['Lead Status', crm.lead_status || 'N/A', TEXT],
            ['Rating',      crm.rating || 'N/A', TEXT],
          ].map(([l, v, c]) => (
            <View key={l} style={S.crmCell}>
              <Text style={S.crmCellLabel}>{l}</Text>
              <Text style={[S.crmCellValue, { color: c }]}>{v}</Text>
            </View>
          ))}
        </View>

        <Rule />

        <SectionHead>Lead Qualification Summary</SectionHead>
        <View style={{ marginBottom: 10 }}>
          <KVRow label="Organisation"    value={lead.name || targetOrgName} bold={false} />
          <KVRow label="Classification"  value={lead.classification || 'N/A'}
            color={lead.classification === 'Pre-Qualified' ? '#16a34a' : '#dc2626'} bold={true} />
          <KVRow label="Lead Rating"     value={lead.rating || 'N/A'}  color={AMBER} bold={true} />
          <KVRow label="Primary Score"   value={initPct + '%'}         color="#6b7280" bold={true} />
          <KVRow label="Reviewed Score"  value={sPct + '%'}            color={MAUVE} bold={true} />
          <KVRow label="Score Adjustment" value={adjNote || 'None'}    color={SUB} bold={false} />
        </View>
      </View>
    </Page>
  )
}

// ── Main PDF Document ─────────────────────────────────────────────────────────

const PDFDocument = ({ pipelineOutput, targetOrgName, principalCompanyName }) => {
  const verdict = pipelineOutput?.verdict        || {}
  const scores  = pipelineOutput?.scores         || {}
  const lead    = pipelineOutput?.lead           || {}
  const report  = pipelineOutput?.report_summary || {}
  const crm     = pipelineOutput?.crm            || {}
  const nextAction = pipelineOutput?.next_action || null

  return (
    <Document
      title={`B2B Compatibility Report — ${principalCompanyName} → ${targetOrgName}`}
      author="B2B Compatibility Engine"
      creator="B2B Compatibility Engine"
    >
      <CoverPage 
        verdict={verdict} 
        scores={scores} 
        targetOrgName={targetOrgName}
        principalCompanyName={principalCompanyName}
      />
      <ExecutiveSummaryPage 
        verdict={verdict} 
        scores={scores} 
        targetOrgName={targetOrgName}
        principalCompanyName={principalCompanyName}
      />
      <NarrativePage 
        report={report} 
        principalCompanyName={principalCompanyName}
        targetOrgName={targetOrgName}
      />
      <DimensionSummaryPage 
        scores={scores} 
        principalCompanyName={principalCompanyName}
        targetOrgName={targetOrgName}
      />
      <DimensionBreakdownPage 
        scores={scores} 
        principalCompanyName={principalCompanyName}
        targetOrgName={targetOrgName}
        nextAction={nextAction} 
      />
      <CRMPage 
        crm={crm} 
        lead={lead} 
        scores={scores} 
        principalCompanyName={principalCompanyName}
        targetOrgName={targetOrgName}
      />
    </Document>
  )
}

// ── Export function ──────────────────────────────────────────────────────────

export async function generatePDF(pipelineOutput, targetOrgName, principalCompanyName) {
  const doc = <PDFDocument 
    pipelineOutput={pipelineOutput} 
    targetOrgName={targetOrgName}
    principalCompanyName={principalCompanyName || 'Principal Company'}
  />

  const blob     = await pdf(doc).toBlob()
  const url      = URL.createObjectURL(blob)
  const a        = document.createElement('a')
  const date     = new Date().toISOString().slice(0, 10)

  a.href         = url
  a.download     = `EDGE_Compatibility_Report_${principalCompanyName}_${targetOrgName}_${date}.pdf`
  a.click()
  URL.revokeObjectURL(url)
}