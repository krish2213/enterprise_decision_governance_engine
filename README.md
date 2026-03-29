# 🚀 B2B Compatibility Engine - AI-Powered B2B Lead Intelligence

> **Transform raw prospect data into qualified, actionable B2B opportunities with AI-driven compatibility analysis, intelligent scoring, and personalized outreach strategies.**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![React 18](https://img.shields.io/badge/React-18.2.0-61dafb)](https://react.dev/)
[![CrewAI + AutoGen](https://img.shields.io/badge/CrewAI%20%2B%20AutoGen-Multi--Agent-FF6B35)](https://www.crewai.com/)
[![Google Gemini](https://img.shields.io/badge/LLM-Google%20Gemini%202.5%20Flash-4285F4)](https://ai.google.dev/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

---

## 📋 Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [System Architecture](#system-architecture)
- [Prerequisites & API Keys](#prerequisites--api-keys)
- [Installation](#installation)
- [Environment Configuration](#environment-configuration)
- [Running the Application](#running-the-application)
- [API Endpoints](#api-endpoints)
- [Project Structure](#project-structure)
- [Development](#development)
- [Deployment](#deployment)

---

## 🎯 Overview

B2B Compatibility Engine is an enterprise-grade AI system that automates B2B lead qualification and outreach strategy generation. It leverages **multi-agent AI systems** (CrewAI + AutoGen), **advanced RAG** (Retrieval-Augmented Generation), and **LLMs** to analyze company data, score compatibility, and generate personalized sales strategies.

### What It Does:
1. **Analyzes** principal company profiles and target client characteristics
2. **Scores** compatibility across multiple dimensions (strategic fit, financial alignment, regulatory alignment, etc.)
3. **Generates** detailed compatibility reports with confidence assessments
4. **Creates** personalized outreach strategies with multi-step email sequences
5. **Integrates** with Zoho CRM for seamless lead management
6. **Exports** professional PDF reports for sales teams

---

## ✨ Key Features

- ✅ **Multi-Agent AI System** - 6+ specialized agents (Analyst, Synthesizer, Scorer, Auditor, Presenter, Outreach Strategist)
- ✅ **Debate & Review Mechanism** - AutoGen-powered compatibility debate for objective scoring
- ✅ **RAG-Enhanced Analysis** - Semantic document retrieval with HuggingFace embeddings
- ✅ **Intelligent Lead Scoring** - Multi-factor compatibility scoring with explainable reasoning
- ✅ **Automated Outreach** - AI-generated email sequences tailored to decision-maker roles
- ✅ **Zoho CRM Integration** - Direct lead push with classification (Hot/Warm/Cold/Not Suitable)
- ✅ **PDF Report Generation** - Professional, branded compatibility reports
- ✅ **Real-time Execution Tracking** - Live dashboard showing agent activity and progress
- ✅ **Error Resilience** - Graceful handling of rate limits, partial failures, and API errors
- ✅ **Web Dashboard** - Modern, responsive React interface with real-time updates

---

## 🛠️ Tech Stack

### Backend - Core Processing
| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Framework** | Flask + Flask-CORS | REST API, file upload handling, CORS support |
| **Agent Orchestration** | CrewAI | Multi-agent workflow management & task execution |
| **Agent Framework** | AutoGen (Microsoft) | Debate engine for score governance & consensus |
| **LLM** | Google Gemini 2.5-Flash | Language model inference (only LLM provider) |
| **RAG System** | LangChain + Chroma | Document retrieval & semantic search |
| **Embeddings** | Sentence-Transformers (HuggingFace) | Text embedding model: all-MiniLM-L6-v2 |
| **Vector Store** | ChromaDB | Persistent vector database for RAG |
| **Data Validation** | Pydantic v2 | Type validation & schema enforcement |
| **Web Intelligence** | Serper API | Web search & factual information retrieval |
| **News Sources** | NewsAPI.org | News signal acquisition (execution & risk) |
| **CRM Integration** | Zoho CRM v2 API | Lead creation & management |
| **MCP Framework** | Model Context Protocol | Tool standardization & extensibility |
| **Error Handling** | Custom error_handler | Rate limit detection, pipeline resilience |

### Frontend - User Interface
| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Framework** | React 18.2.0 | Component-based UI rendering |
| **Build Tool** | Vite 5.0.0 | Fast module bundling & dev server |
| **Styling** | Tailwind CSS 3.4.0 | Utility-first CSS framework |
| **Charts & Viz** | Recharts 2.10.0 | Data visualization & chart components |
| **PDF Generation** | @react-pdf/renderer 4.3.2 | Native PDF export from React |
| **Canvas Rendering** | html2canvas 1.4.1 | HTML-to-image conversion for previews |
| **PDF Manipulation** | jsPDF 2.5.1 | PDF document creation & manipulation |
| **Icons** | Lucide React 0.383.0 | SVG icon library |
| **HTTP Client** | Fetch API | REST communication with backend |
| **CSS Processor** | PostCSS 8.4.33 | CSS transformation & autoprefixing |

### Infrastructure & Configuration
| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Python Version** | 3.10+ | Runtime environment |
| **Package Manager** | pip | Python dependency management |
| **Node Version** | 18+ LTS | JavaScript runtime |
| **Package Manager** | npm | JavaScript dependency management |
| **Virtual Environment** | venv | Python environment isolation |
| **Configuration** | python-dotenv | Environment variable management |
| **Data Storage** | JSON/JSONL files | State persistence & audit logs |

### Key Dependencies Summary
- **NumPy, Scikit-learn**: Numerical operations & similarity scoring
- **Requests**: HTTP requests to external APIs
- **Werkzeug**: Flask WSGI utilities & file handling
- **LiteLLM**: Listed but not actively used (Gemini only)

---

## 🏗️ System Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                   Frontend (React 18.2 + Vite 5.0)               │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │  UploadStep         ClientInputStep    ExecutionDashboard  │  │
│  │  (Principal Docs)   (Client Context)   (Live Agent Updates)│  │
│  │                                        ResultsDashboard    │  │
│  │                                        (PDF Export, Viz)   │  │
│  └────────────────────────────────────────────────────────────┘  │
└────────────────────────┬─────────────────────────────────────────┘
                         │
                  REST API + WebSocket
                         │
┌────────────────────────┴──────────────────────────────────────────┐
│                    Backend (Flask 3.0 + CORS)                     │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │  Pipeline Orchestrator (main.py)                            │  │
│  │  - CrewAI Task Execution Engine                             │  │
│  │  - State Management & Callbacks                             │  │
│  │  - Real-time WebSocket Emitter                              │  │
│  │  - Error Recovery & Rate Limit Handling                     │  │
│  └─────────────────────────────────────────────────────────────┘  │
└───┬──────────────────────┬──────────────────────┬─────────────────┘
    │                      │                      │
    ▼                      ▼                      ▼
┌──────────────┐  ┌────────────────────┐  ┌────────────────────┐
│   RAG Layer  │  │  Multi-Agent Core  │  │   Integrations     │
├──────────────┤  ├────────────────────┤  ├────────────────────┤
│ LangChain    │  │  7 CrewAI Agents:  │  │ Serper (Web Search)│
│ Chroma DB    │  │  - Analyst         │  │ NewsAPI (Signals)  │
│ HuggingFace  │  │  - Collector       │  │ Zoho CRM (Leads)   │
│ Embeddings   │  │  - Synthesizer     │  │ MCP (Tools)        │
│ (all-        │  │  - Scorer          │  │                    │
│  MiniLM-     │  │  - Auditor         │  │                    │
│  L6-v2)      │  │  - Presenter       │  │                    │
│              │  │  - Outreach        │  │                    │
│ + AutoGen    │  │                    │  │                    │
│   Debate     │  │  All use:          │  │                    │
│   Engine     │  │  - Gemini 2.5-     │  │                    │
│              │  │    Flash (6 keys)  │  │                    │
└──────────────┘  └────────────────────┘  └────────────────────┘
    │                      │                       │
    └──────────────┬───────┘───────────────────────┘
                   │
    ┌──────────────┴──────────────────────────────┐
    │  Data Persistence & File System             │
    │  ┌────────────────────────────────────────┐ │
    │  │ /data/principal_company_docs/ (TXT)│ │
    │  │ /data/target_client_docs/    (TXT) │ │
    │  │ /rag/vector_store/           (Chroma)  │ │
    │  │                                         │ │
    │  │ state_{org}.json              (State)  │ │
    │  │ report_{org}.json             (Report) │ │
    │  │ steps_{org}.jsonl             (Log)    │ │
    │  │ toollog_{org}.jsonl           (Audit)  │ │
    │  │ error_log.json                (Errors) │ │
    │  └────────────────────────────────────────┘ │
    └──────────────────────────────────────────────┘
```

### Data Flow

1. **Upload**: Principal company docs → Loaded & embedded in ChromaDB
2. **Input**: Client context form → Serialized to ClientContext schema
3. **Company Analysis**: Company Analyst retrieves principal context from RAG
4. **Client Intelligence**: Collector calls Serper + NewsAPI for target signals
5. **Synthesis**: Synthesizer merges internal docs + web signals + news
6. **Scoring**: Scorer computes 6-dimensional compatibility score  
7. **Governance**: Auditor debates score with AutoGen, applies adjustments
8. **Reporting**: Presenter generates executive report from finalized data
9. **Outreach**: Strategist creates role-specific 3-email sequences
10. **CRM + Export**: Push lead to Zoho, generate PDF report, return to UI

### Agent Roles & Responsibilities

| Agent | Role | Responsibilities |
|-------|------|------------------|
| **Company Analyst** | Principal profile expert | Extract & summarize principal company characteristics |
| **Client Data Collector** | Research specialist | Gather & structure target client information |
| **Client Synthesizer** | Context aggregator | Synthesize multi-source client data into unified profile |
| **Lead Scorer** | Quantitative analyst | Generate initial compatibility scores |
| **Senior Auditor** | Quality reviewer | Debate & validate scores; engage AutoGen for second opinion |
| **Report Presenter** | Executive communicator | Format findings into executive-ready reports |
| **Outreach Strategist** | Sales strategist | Design personalized outreach campaigns & email sequences |

---

## 📦 Prerequisites & API Keys

### System Requirements
- **Python 3.10+** (Python 3.11+ recommended)
- **Node.js 18+ LTS** (for frontend)
- **Git** (for version control)

### Required API Keys (⚠️ All Mandatory)

| API Service | Used For | Where to Get | Cost | Notes |
|-------------|----------|-------------|------|-------|
| **Google Gemini** (6 keys) | LLM inference for all 7 agents | [Google AI Studio](https://aistudio.google.com/app/apikey) | Free tier available | One key per agent (load distribution) + spares |
| **Serper API** | Web search & factual data | [serper.dev](https://serper.dev/) | $2.50/month free trial | fetch_target_client_info tool |
| **NewsAPI.org** | News signal acquisition | [newsapi.org](https://newsapi.org/) | Free tier (7/day) to paid | fetch_target_client_latest_news tool |
| **Zoho CRM** | Lead push & management | [Zoho CRM Dev Console](https://www.zoho.com/crm/developer/docs/v7/oauth-overview.html) | Free sandbox included | OAuth 2.0 credentials required |

---

## 🚀 Installation

### 1. Clone Repository
```bash
git clone <repo-url>
cd B2B_Agent
```

### 2. Backend Setup

```bash
# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt

# Verify installation
pip list | grep -E "crewai|autogen|langchain|flask|pydantic"
```

### 3. Frontend Setup

```bash
cd frontend

# Install Node dependencies
npm install

# Verify installation (should show React 18.2.0)
npm list react

# Build frontend (optional, for production)
npm run build

cd ..
```

---

## ⚙️ Environment Configuration

### Step 1: Create `.env` File

Create a `.env` file in the project root directory:

```bash
cp .env.example .env  # If template exists
# OR create from scratch
touch .env
```

### Step 2: Populate API Keys

```env
# ═══════════════════════════════════════════════════════════════════════════
# REQUIRED: Google Gemini API Keys (6 separate keys for agent distribution)
# ═══════════════════════════════════════════════════════════════════════════
GEMINI_API_KEY_1=your_gemini_key_1_here        # Principal Company Analyst
GEMINI_API_KEY_2=your_gemini_key_2_here        # Lead Scoring Model
GEMINI_API_KEY_3=your_gemini_key_3_here        # Senior Compatibility Auditor
GEMINI_API_KEY_4=your_gemini_key_4_here        # Final Report Presenter + Outreach Strategist
GEMINI_API_KEY_5=your_gemini_key_5_here        # Client Context Synthesizer
GEMINI_API_KEY_6=your_gemini_key_6_here        # Spare/Fallback

# ═══════════════════════════════════════════════════════════════════════════
# REQUIRED: Web Intelligence APIs
# ═══════════════════════════════════════════════════════════════════════════
SERPER_API_KEY=your_serper_api_key_here        # Web search via google.serper.dev
NEWS_API_KEY=your_newsapi_key_here             # News signals via newsapi.org

# ═══════════════════════════════════════════════════════════════════════════
# REQUIRED: Zoho CRM Integration (OAuth 2.0 Credentials)
# ═══════════════════════════════════════════════════════════════════════════
ZOHO_CLIENT_ID=your_zoho_client_id             # OAuth Client ID
ZOHO_CLIENT_SECRET=your_zoho_client_secret     # OAuth Client Secret
ZOHO_REFRESH_TOKEN=your_zoho_refresh_token     # OAuth Refresh Token (long-lived)
ZOHO_BASE_URL=https://www.zohoapis.in/crm/v2  # Zoho CRM API v2 endpoint
ZOHO_API_DOMAIN=zoho.in                        # Zoho API domain (region-specific)

# ═══════════════════════════════════════════════════════════════════════════
# OPTIONAL: Flask Configuration
# ═══════════════════════════════════════════════════════════════════════════
FLASK_ENV=production                           # 'development' or 'production'
FLASK_PORT=5000                                # Port for Flask server
MAX_CONTENT_LENGTH=104857600                   # Max upload size (100MB)

# ═══════════════════════════════════════════════════════════════════════════
# OPTIONAL: RAG Configuration (Advanced)
# ═══════════════════════════════════════════════════════════════════════════
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
VECTOR_STORE_PATH=./rag/vector_store
CHROMA_COLLECTION_PRINCIPAL=principal_company_docs
CHROMA_COLLECTION_TARGET=target_client_docs
```

### Step 3: Get API Keys (Detailed Instructions)

#### 🔑 **Google Gemini API Keys**
1. Go to [Google AI Studio](https://aistudio.google.com/app/apikey)
2. Click "Create API Key"
3. Copy the key and paste into `GEMINI_API_KEY_1` (repeat for 2-6)
4. **Free tier**: 15 RPM (requests per minute), 50K tokens/day
5. **Why 6 keys?** Different agents use different keys to avoid rate limit collisions

#### 🔑 **Serper API Key**
1. Sign up at [serper.dev](https://serper.dev/)
2. Go to Dashboard → API Settings
3. Copy `API Key` 
4. Paste into `SERPER_API_KEY`
5. **Pricing**: Free trial ($2.50 initial credit), then $2.50/month for 100K searches

#### 🔑 **NewsAPI Key**
1. Sign up at [newsapi.org](https://newsapi.org/)
2. Go to Account → API Keys
3. Copy your API key
4. Paste into `NEWS_API_KEY`
5. **Limitations**: Free tier = 7 articles/day; Upgrade needed for higher volume

#### 🔑 **Zoho CRM Credentials**
1. Go to [Zoho CRM Dev Console](https://www.zoho.com/crm/developer/docs/v7/oauth-overview.html)
2. Register applications or use existing one
3. Under OAuth Settings:
   - **Client ID**: Copy to `ZOHO_CLIENT_ID`
   - **Client Secret**: Copy to `ZOHO_CLIENT_SECRET`
4. Generate **Refresh Token** (valid indefinitely):
   - Use OAuth Authorization Flow or use existing refresh token
   - Paste into `ZOHO_REFRESH_TOKEN`
5. Verify region:
   - `.in` for India → use `https://www.zohoapis.in`
   - `.eu` for EU → use `https://www.zohoapis.eu`
   - `.com` for US → use `https://www.zohoapis.com`

### Step 4: Verify Configuration

```bash
# Verify .env is readable
python -c "from dotenv import load_dotenv; load_dotenv(); import os; print('✓ .env loaded' if os.getenv('GEMINI_API_KEY_1') else '✗ GEMINI_API_KEY_1 missing')"
```

---

## 🏃 Running the Application

### Development Mode (Recommended for First Run)

**Terminal 1 - Backend API Server:**
```bash
# Ensure venv is activated
python api.py
# Output: "Running on http://localhost:5000"
```

**Terminal 2 - Frontend Dev Server:**
```bash
cd frontend
npm run dev
# Output: "VITE v5.0.0 ready in ... ms"
# Frontend runs on http://localhost:5173
```

**Access the Application:**
- Frontend: http://localhost:5173
- API: http://localhost:5000

### Production Mode

```bash
# Build frontend
cd frontend
npm run build
# Output: dist/ folder created

# Run backend (serves built frontend)
cd ..
python api.py
# Or use Gunicorn:
gunicorn --workers 4 --bind 0.0.0.0:5000 api:app
```

---
## 📡 API Endpoints

### Upload Documents
POST /api/upload/principal          # Upload principal company TXT file
POST /api/upload/client             # Upload client TXT file (optional)
GET  /api/check/principal           # Check if principal docs are indexed

### Run Analysis
POST /api/run
Body: { "org_name": "Burger King", "principal_company_name": "FlameX Foods" }
Response: { "success": true, "org_name": "Burger King" }

### Poll Pipeline Status (called every 2s by ExecutionDashboard)
GET /api/status/{org_name}
Response: { "running": bool, "current_stage": str, "steps": [...],
            "is_complete": bool, "is_failed": bool,
            "pipeline_output": {...}, "errors": [...] }

### Get Outreach Draft
GET /api/outreach/{org_name}

### Download Artifacts
GET /api/download/{filename}
# Filenames: report_{org}.json, toollog_{org}.jsonl,
#            state_{org}.json, outreach_{org}.json, error_log.json

### Health Check
GET /api/health

### Download PDF Report
```
GET /api/download/<job_id>?format=pdf

Response: Binary PDF file
```

### Get Outreach Strategy
```
GET /api/outreach/<job_id>

Response: {
  "org_name": "...",
  "principal_company_name": "...",
  "outreach_strategy": "...",
  "decision_makers": [
    {
      "role_title": "VP of Supply Chain",
      "role_rationale": "...",
      "emails": [...]
    }
  ]
}
```

---

## 📂 Project Structure

```
B2B_Agent/
│
├── 🔵 CORE BACKEND FILES
├── 📄 main.py                          # CrewAI pipeline orchestrator
│                                       # - 7 agent definitions 
│                                       # - Task callbacks & state mgmt
│                                       # - Hook system for real-time updates
│
├── 📄 api.py                           # Flask REST API server
│                                       # - /api/upload/* endpoints
│                                       # - /api/run (async job queue)
│                                       # - /api/results/<job_id> 
│                                       # - /api/download/<job_id>
│                                       # - /ws (WebSocket)
│
├── 📄 mcp_server.py                    # Model Context Protocol server
│                                       # - retrieve_principal_company_context()
│                                       # - retrieve_target_client_internal_docs()
│                                       # - fetch_target_client_info() [Serper API]
│                                       # - fetch_target_client_latest_news() [NewsAPI]
│                                       # - calculate_relevance_score()
│
├── 📄 autogen_bridge.py                # AutoGen governance debate engine
│                                       # - CompatibilityDebateEngine class
│                                       # - Scorer vs Auditor debate logic
│                                       # - Score adjustment proposals
│
├── 📄 zoho_crm.py                      # Zoho CRM v2 API integration
│                                       # - OAuth token refresh
│                                       # - Lead creation & classification
│                                       # - Rating mapping (Hot/Warm/Cold)
│
├── 📄 model_schemas.py                 # Pydantic data models
│                                       # - CompanyContext (8 fields)
│                                       # - ClientContext (6 fields)
│                                       # - CompatibilityResult
│                                       # - FinalCompatibilityReport
│                                       # - OutreachReport
│                                       # - DecisionMakerOutreach
│
├── 📄 error_handler.py                 # Centralized error handling
│                                       # - Rate limit detection
│                                       # - Custom exception classes
│                                       # - Error logging to error_log.json
│
├── 📄 requirements.txt                  # Python dependencies (pinned versions)
├── 📄 .env                             # Environment variables (CREATE THIS)
├── 📄 .gitignore                       # Git ignore patterns (comprehensive)
├── 📄 README.md                        # This file
│
├── 🔵 RAG SYSTEM
├── 📁 rag/
│   ├── 📄 doc_loader.py               # Document loading & embedding
│   │                                   # - load_documents_from_folder()
│   │                                   # - embed_and_store_documents()
│   │                                   # - Uses HuggingFace all-MiniLM-L6-v2
│   │
│   ├── 📄 doc_retriever.py             # Semantic document retrieval
│   │                                   # - retrieve_context() [Principal docs]
│   │                                   # - retrieve_client_context() [Client docs]
│   │                                   # - Cosine similarity search
│   │
│   └── 📁 vector_store/               # ChromaDB persistent storage
│       ├── principal_company/         # Principal company embeddings
│       └── target_client/             # Target client embeddings
│
├── 🔵 DATA STORAGE
├── 📁 data/
│   ├── 📁 principal_company_docs/     # Principal company documents (TXT)
│   │                                   # - Auto-embedded on upload
│   │
│   └── 📁 target_client_docs/         # Target client documents (TXT)
│                                       # - Auto-embedded on upload
│
├── 🔵 FRONTEND (React 18 + Vite 5)
├── 📁 frontend/
│   ├── 📄 package.json                 # Node dependencies
│   ├── 📄 vite.config.js               # Vite bundler config
│   ├── 📄 tailwind.config.js           # Tailwind CSS config
│   ├── 📄 postcss.config.js            # PostCSS config
│
│   ├── 📁 public/                      # Static assets
│   │   └── 📁 images/                 # Image files
│   │
│   ├── 📁 src/
│   │   ├── 📄 main.jsx                 # React entry point (Vite)
│   │   ├── 📄 App.jsx                  # Main app component
│   │   │                               # - Step management (1-4)
│   │   │                               # - State distribution
│   │   │                               # - Toast notifications
│   │   │
│   │   ├── 📄 index.css                # Global Tailwind styles
│   │   │
│   │   ├── 📁 components/
│   │   │   ├── 📄 UploadStep.jsx      # Step 1: Upload principal company docs
│   │   │   ├── 📄 ClientInputStep.jsx # Step 2: Client context form
│   │   │   │                           # - Client attributes & org name
│   │   │   ├── 📄 ExecutionDashboard.jsx # Step 3: Live agent dashboard
│   │   │   │                           # - Real-time agent status
│   │   │   │                           # - Tool execution timeline
│   │   │   │                           # - Error display
│   │   │   │
│   │   │   ├── 📄 ResultsDashboard.jsx # Step 4: Results visualization
│   │   │   │                           # - Compatibility scores
│   │   │   │                           # - Compatibility breakdown
│   │   │   │                           # - CRM status
│   │   │   │                           # - PDF download button
│   │   │   │
│   │   │   └── 📄 Toast.jsx           # Toast notification system
│   │   │
│   │   └── 📁 utils/
│   │       └── 📄 pdfGenerator.jsx    # PDF export utility
│   │                                   # - Uses @react-pdf/renderer
│   │                                   # - Html2Canvas for images
│   │                                   # - jsPDF for document config
│   │
│   └── 📁 dist/                       # Build output (npm run build)
│
├── 🔵 ENVIRONMENT & DEPENDENCIES
├── 📁 venv/                           # Python virtual environment (created locally)
│
├── 🔵 OUTPUT FILES (Auto-generated)
├── 📄 state_{org_name}.json           # Pipeline state snapshot
├── 📄 report_{org_name}.json          # Finalized compatibility report
├── 📄 steps_{org_name}.jsonl          # Agent execution timeline (JSONL)
├── 📄 toollog_{org_name}.jsonl        # Tool execution audit log (JSONL)
├── 📄 pipeline_{org_name}.json        # Full pipeline output
├── 📄 zoho_{org_name}.json            # CRM push result
├── 📄 outreach_{org_name}.json        # Generated outreach strategy
└── 📄 error_log.json                  # Centralized error log
```

### Key Directory Purposes

| Path | Purpose | Contents |
|------|---------|----------|
| `./` | Project root | Core Python files, config, venv |
| `./data/principal_company_docs/` | Principal company intelligence | TXT files (uploaded by user) |
| `./data/target_client_docs/` | Target client intelligence | TXT files (uploaded by user) |
| `./rag/vector_store/` | Embedded document vectors | ChromaDB indices (auto-created) |
| `./frontend/src/components/` | React UI components | Step-by-step wizard components |
| `./frontend/dist/` | Built frontend | Production-ready React bundle |

---

## 💻 Development

### Project File Reference

**Main Pipeline Files:**
- [main.py](main.py) - 7 agent definitions, task coordination, callbacks
- [api.py](api.py) - Flask endpoints, file upload, async job management
- [mcp_server.py](mcp_server.py) - MCP tools (RAG, Serper, NewsAPI, scoring)
- [autogen_bridge.py](autogen_bridge.py) - AutoGen debate engine
- [zoho_crm.py](zoho_crm.py) - Zoho CRM OAuth & lead push
- [model_schemas.py](model_schemas.py) - Pydantic schemas for data validation
- [error_handler.py](error_handler.py) - Error tracking & rate limit detection

**RAG System:**
- [rag/doc_loader.py](rag/doc_loader.py) - Load and embed documents
- [rag/doc_retriever.py](rag/doc_retriever.py) - Retrieve relevant context

**Frontend:**
- [frontend/src/App.jsx](frontend/src/App.jsx) - Main React component with step management
- [frontend/src/components/](frontend/src/components/) - Individual UI components

### Adding a New Agent

Edit [main.py](main.py) in the `main()` function, agent creation section:

```python
new_agent = Agent(
    role="Your Agent Role",
    goal="Clear, specific goal statement...",
    backstory="Context, expertise, and operational guidelines...",
    llm=llm(os.getenv("GEMINI_API_KEY_6")),  # Use an available key
    tools=tools,  # MCP tools from mcp_server
    verbose=True,
    allow_delegation=False,
    step_callback=sc,
)

# Add to task list
task_new = Task(
    description="What this task does...",
    expected_output="Expected format of output...",
    output_pydantic=OutputSchema,  # Pydantic model for validation
    agent=new_agent,
    callback=_on_new_done,  # Callback when done
)

# Add to crew
new_task_list.append(task_new)
```

### Adding a New MCP Tool

Edit [mcp_server.py](mcp_server.py):

```python
@mcp.tool()
def my_new_tool(input_param: str) -> dict:
    """
    Tool description for the agent.
    
    Args:
        input_param: Parameter description
        
    Returns:
        dict: Tool output in JSON format
    """
    try:
        # Implementation
        result = {"key": "value"}
        return result
    except Exception as e:
        log_error("tool_name", "my_new_tool", e, {"input": input_param})
        return {"error": str(e)}
```

### Modifying RAG Documents

Place new documents in:
- `./data/principal_company_docs/` (principal) 
- `./data/target_client_docs/` (client)

On upload, [api.py](api.py) automatically calls `embed_and_store_documents()` from [doc_loader.py](rag/doc_loader.py).

### Testing & Debugging

```bash
# Run a single agent test
python test_autogen.py

# Check API health
curl http://localhost:5000/api/health

# View error log
cat error_log.json | jq .

# Watch WebSocket messages (requires separate WebSocket client)
wscat -c "ws://localhost:5000/ws?job_id=test_org"
```

### Code Style Guide

- **Python**: PEP 8, type hints for function signatures
- **React**: Functional components, hooks, no class components
- **Error handling**: Always log to `error_handler`, never silent fail
- **LLM calls**: Use appropriate Gemini key to avoid rate limits
- **JSON outputs**: Ensure Pydantic validation before returning

---

## 🚢 Deployment

### Prerequisites

- Python 3.10+ server environment
- Node.js 18+ for frontend build
- All API keys configured (see [Environment Configuration](#environment-configuration))
- 2GB+ RAM for embedding model
- 10GB+ disk for vector store

### Production Build

```bash
# 1. Install backend dependencies
pip install -r requirements.txt

# 2. Build frontend
cd frontend
npm install
npm run build
cd ..

# 3. Collect static files (if using Flask middleware)
# Not needed - Flask serves dist/ directly

# 4. Create .env with production values
cp .env.example .env
# Edit .env with production API keys
```

### Deploy with Gunicorn (Recommended)

```bash
# Install Gunicorn
pip install gunicorn

# Serve with 4 workers (adjust based on CPU cores)
gunicorn --workers 4 \
         --bind 0.0.0.0:5000 \
         --timeout 120 \
         --access-logfile - \
         --error-logfile - \
         api:app
```

### Deploy with Docker

Create `Dockerfile`:

```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    npm \
    nodejs \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

# Copy application
COPY . .

# Build frontend
WORKDIR /app/frontend
RUN npm install && npm run build
WORKDIR /app

# Expose port
EXPOSE 5000

# Run with Gunicorn
CMD ["gunicorn", "--workers", "4", "--bind", "0.0.0.0:5000", "--timeout", "120", "api:app"]
```

Build and run:

```bash
docker build -t b2b-engine .
docker run -p 5000:5000 \
  -e GEMINI_API_KEY_1='...' \
  -e GEMINI_API_KEY_2='...' \
  -e SERPER_API_KEY='...' \
  -e NEWS_API_KEY='...' \
  -e ZOHO_CLIENT_ID='...' \
  -e ZOHO_CLIENT_SECRET='...' \
  -e ZOHO_REFRESH_TOKEN='...' \
  -e ZOHO_BASE_URL='...' \
  b2b-engine
```

### Deploy to Cloud

**AWS EC2:**
- Use Ubuntu 22.04 LTS
- Install Python 3.11, Node 18
- Use RDS or DynamoDB for persistent data
- CloudWatch for logs
- ALB for load balancing

**Google Cloud Run:**
- Use Docker image approach
- Set environment variables in Cloud Run UI
- Memory: 2GB, Timeout: 120s
- Requires SECRET_MANAGER for API keys

**Heroku:**
```bash
heroku create my-b2b-engine
heroku buildpacks:add heroku/python
heroku buildpacks:add heroku/nodejs
git push heroku main
```

### Monitoring & Scaling

**Logs:**
- Frontend: Browser console logs
- Backend: Flask debug output + `error_log.json`
- Gemini API: API usage dashboard

**Performance:**
- Cache embeddings: Pre-load vector store on startup
- Batch jobs: Queue multiple analyses in Redis (optional upgrade)
- Rate limits: Distribute API keys across agents

**Health Checks:**
```bash
# Add endpoint to api.py
@app.route("/health", methods=["GET"])
def health():
    return {"status": "ok", "version": "1.0.0"}, 200
```

---

## 📊 Observability

### Error Tracking

Errors are logged to `error_log.json`:

```python
# View all errors
python -c "import json; print(json.dumps(json.load(open('error_log.json')), indent=2))"

# Filter by error type
jq '.[] | select(.error_type == "rate_limit")' error_log.json
```

### Performance Metrics

Each analysis generates:
- `state_{org}.json` - Pipeline state at each stage
- `steps_{org}.jsonl` - Agent execution timeline (JSONL)
- `toollog_{org}.jsonl` - Tool execution duration & output

### Audit Trail

All tool executions are logged for compliance:

```json
{
  "agent_name": "Lead Scoring Model",
  "tool_name": "calculate_relevance_score",
  "time_started": "2026-03-29T10:30:00Z",
  "time_ended": "2026-03-29T10:32:15Z",
  "duration_ms": 135000,
  "tool_output": "..."
}
```

---

## 🤔 FAQs

**Q: What's the minimum uptime for API keys?**
A: All services are polled per-request; no persistent connections needed.

**Q: Can I use fewer Gemini keys?**
A: Yes, reuse keys, but risk hitting rate limits faster (15 RPM/key).

**Q: How are documents embedded?**
A: Using HuggingFace `all-MiniLM-L6-v2` (384-dim vectors in Chroma).

**Q: Can I add custom LLM models?**
A: Yes, modify `llm()` function in [main.py](main.py) to use different models via LiteLLM.

**Q: How long does a full analysis take?**
A: Typically ~8 minutes depending on document size and API latency.

**Q: What happens if an agent fails?**
A: Error is caught, logged to error_log.json, and a partial report is saved with whatever data was collected up to that point.

**Q: Can I export the analysis data?**
A: Yes - JSON report, PDF, and outreach strategy are all downloadable.

---

## 📞 Support & Contribution

### Reporting Issues

File an issue with:
1. Error message (from error_log.json)
2. Steps to reproduce
3. Environment details (Python version, OS, API key region)

### Contributing

1. Fork the repository
2. Create feature branch: `git checkout -b feature/improvement`
3. Test your changes: `python -m pytest test_autogen.py`
4. Commit: `git commit -m 'Add improvement'`
5. Push: `git push origin feature/improvement`
6. Open Pull Request

---

## 📄 License

Distributed under the MIT License. See LICENSE file for details.

---

**Built with ❤️ for B2B Sales Teams**

*Go from prospect data to qualified opportunities in minutes, not weeks.*

**Latest Update**: March 29, 2025
