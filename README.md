# 🔍 EvidenceIQ
### AI-Powered Digital Forensics & Evidence Intelligence Platform

**Turn fragmented evidence into structured intelligence. Accelerate investigations with AI.**

<p align="center">
  <img src="docs/assets/evidenceiq-banner.png" alt="EvidenceIQ Banner" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Status-Hackathon%20Prototype-blue" />
  <img src="https://img.shields.io/badge/AI-Powered-purple" />
  <img src="https://img.shields.io/badge/Platform-Web%20Application-green" />
  <img src="https://img.shields.io/badge/License-MIT-yellow" />
</p>

<p align="center">
  <b>EvidenceIQ is an AI-powered forensic investigation platform that transforms unstructured digital evidence into searchable, traceable, and actionable investigative intelligence.</b>
</p>

---

## 📌 Table of Contents

1. [Problem Statement](#-1-problem-statement)
2. [Proposed Solution](#-2-proposed-solution)
3. [Target Users](#-3-target-users)
4. [Technical Approach](#-4-technical-approach)
5. [Market & Business Potential](#-5-market--business-potential)
6. [Scalability & Future Scope](#-6-scalability--future-scope)
7. [If We Had More Time](#-7-if-we-had-more-time)
8. [Key Features](#-8-key-features)
9. [System Architecture](#-9-system-architecture)
10. [Technology Stack](#-10-technology-stack)
11. [Getting Started](#-11-getting-started)
12. [Application Workflow](#-12-application-workflow)
13. [Security & Evidence Integrity](#-13-security--evidence-integrity)
14. [Screenshots & Demo](#-14-screenshots--demo)
15. [Challenges & Innovations](#-15-challenges--innovations)
16. [Testing](#-16-testing)
17. [Team](#-17-team)
18. [Contributing](#-18-contributing)
19. [License](#-19-license)

---

## 🚨 1. Problem Statement

Digital investigations frequently involve large volumes of disconnected information distributed across documents, reports, statements, logs, and other digital records.

Investigators often need to manually:

- Review hundreds of pages of documents.
- Identify relevant people, locations, dates, and events.
- Connect related information across multiple evidence sources.
- Detect conflicting statements and inconsistent timelines.
- Verify whether a finding is supported by reliable evidence.
- Prepare investigation reports with traceable references.

### The Core Problem

Traditional investigation workflows are time-consuming, fragmented, and heavily dependent on manual document analysis.

More importantly, a statement appearing in one document may conflict with another document, but identifying that conflict requires understanding the context, event, timeline, and source reliability.

**The challenge is not simply finding information. It is understanding how different pieces of evidence relate to one another.**

### Why Existing Workflows Fall Short

| Challenge | Impact |
|---|---|
| Manual document review | Slow investigation process |
| Fragmented evidence | Important relationships may be missed |
| Inconsistent timelines | Difficult to reconstruct events |
| Contradictory statements | Requires extensive manual comparison |
| Poor traceability | Difficult to verify findings |
| Unstructured investigation data | Difficult to search and analyze |

---

## 💡 2. Proposed Solution

**EvidenceIQ — An AI-powered evidence intelligence and forensic investigation platform.**

EvidenceIQ provides a centralized environment where investigators can upload digital evidence, extract meaningful information, reconstruct timelines, identify potential contradictions, and interact with evidence through an AI-powered investigation assistant.

Instead of treating every document independently, EvidenceIQ analyzes relationships between facts and events across the entire investigation.

### How EvidenceIQ Solves the Problem

1. **Centralized Evidence Management**  
   Upload and organize investigation documents within individual cases.

2. **Intelligent Document Processing**  
   Extract text and relevant information from supported document formats.

3. **Automated Fact Extraction**  
   Identify people, dates, locations, events, actions, and important statements.

4. **Timeline Reconstruction**  
   Organize extracted events chronologically to understand how an incident may have unfolded.

5. **Contradiction Detection**  
   Compare statements and observations to identify potential inconsistencies.

6. **Evidence-Grounded AI Assistant**  
   Ask questions about an investigation and receive answers supported by relevant evidence references.

7. **Investigator Review**  
   Allow human investigators to review, validate, reject, or annotate AI-generated findings.

8. **Investigation Reporting**  
   Generate structured reports containing findings and supporting evidence references.

### Our Core Innovation

EvidenceIQ goes beyond ordinary document summarization.

It focuses on **cross-document evidence correlation** — understanding whether statements from different sources describe the same person, event, action, and time period before classifying them as consistent or contradictory.

AI-generated findings are treated as investigative leads, not established facts or proof of wrongdoing.

---

## 👥 3. Target Users

EvidenceIQ is designed for organizations and professionals who work with large volumes of sensitive investigation records.

| Target User | Use Case |
|---|---|
| Digital Forensic Investigators | Analyze digital evidence and reconstruct events |
| Corporate Investigation Teams | Investigate internal incidents and policy violations |
| Cybersecurity Teams | Examine incident reports and related records |
| Compliance Departments | Review documents and identify inconsistencies |
| Legal Investigation Teams | Organize statements and supporting documents |
| Audit Professionals | Analyze records and identify discrepancies |
| Law Enforcement Organizations | Support authorized investigative document analysis |

### Initial Market Focus

Our initial focus is on **corporate and organizational investigations**, where multiple reports, statements, and records must be analyzed together.

This provides a practical starting point before expanding into specialized digital forensic workflows.

---

## ⚙️ 4. Technical Approach

EvidenceIQ combines document intelligence, natural language processing, AI-powered reasoning, and evidence-grounded retrieval.

### 4.1 Evidence Ingestion

Users upload investigation documents into a dedicated case workspace.

Supported initial formats:

- PDF
- DOCX
- TXT

Each uploaded file is assigned an evidence identifier and processed through the document ingestion pipeline.

### 4.2 Document Processing

The platform extracts text from uploaded files and prepares it for downstream analysis.

Processing includes:

- Text extraction
- Document segmentation
- Metadata extraction
- Evidence identification
- Source reference preservation

### 4.3 AI-Based Information Extraction

The extracted content is analyzed to identify structured information.

Examples:

- Person: Alex Morgan
- Date: 17 December 2026
- Time: 10:18 AM
- Location: Finance Department
- Event: Employee exited the office
- Source: CCTV Report

### 4.4 Cross-Document Correlation

EvidenceIQ compares extracted facts across different documents.

The comparison considers:

- Entity identity
- Event type
- Date and time
- Location
- Actions
- Source documents
- Supporting text

The system distinguishes between:

- Direct contradictions
- Potential contradictions
- Minor timing variations
- Corroborated observations
- Unverified observations
- Evidence gaps
- Insufficient information

This prevents every difference between two documents from being incorrectly classified as a contradiction.

### 4.5 Evidence-Grounded Retrieval (RAG)

EvidenceIQ uses a retrieval-augmented generation approach to answer investigation-related questions.

**Workflow:**

1. User submits a question.
2. Relevant case documents are retrieved.
3. Relevant text segments are supplied to the AI model.
4. The model generates an answer grounded in retrieved evidence.
5. The response includes supporting source references.

### 4.6 Human-in-the-Loop Validation

AI findings are not automatically treated as conclusions.

Investigators can review findings, examine their source material, and make the final decision.

### 4.7 Evidence Integrity

The system uses SHA-256 hashing to generate file integrity fingerprints.

The original evidence should remain unchanged, while analysis and annotations are maintained separately.

---

## 💼 5. Market & Business Potential

EvidenceIQ addresses a problem shared by organizations that need to analyze sensitive records, investigate incidents, and maintain traceable documentation.

### Potential Market Opportunities

- Corporate forensic investigation software
- Digital evidence management
- Internal audit and compliance intelligence
- Cyber incident investigation
- Legal document intelligence
- Enterprise investigation workflow automation

### Business Model

EvidenceIQ could follow a B2B SaaS or enterprise licensing model.

| Model | Description |
|---|---|
| Free Trial | Limited investigation cases and storage |
| Professional | Individual investigators and small teams |
| Business | Team collaboration and organizational case management |
| Enterprise | Private deployment, advanced access controls, and integrations |
| Custom Deployment | On-premises or private-cloud installation |

### Value Proposition

- Reduce repetitive manual document review.
- Accelerate evidence organization and retrieval.
- Identify potential inconsistencies across sources.
- Improve traceability of investigative findings.
- Support structured, evidence-based decision-making.

*These are intended product benefits. Quantified time or cost savings should be established through user testing rather than assumed.*

---

## 📈 6. Scalability & Future Scope

EvidenceIQ is designed with a modular architecture that can evolve from a hackathon prototype into an enterprise investigation platform.

### Planned Technical Enhancements

| Area | Future Enhancement |
|---|---|
| Document Processing | OCR for scanned documents and images |
| AI Intelligence | Specialized forensic analysis agents |
| Search | Advanced semantic and hybrid search |
| Timeline | Interactive event relationship graphs |
| Storage | Scalable private object storage |
| Collaboration | Real-time investigation collaboration |
| Analytics | Investigation trends and evidence analytics |
| Deployment | Cloud, private cloud, and on-premises |
| Security | Enterprise SSO and advanced audit controls |
| Integrations | SIEM, incident management, and case management tools |

### Long-Term Vision

Our long-term vision is to build a unified evidence intelligence ecosystem that can connect documents, digital records, events, entities, and investigative workflows.

EvidenceIQ could eventually support multiple evidence sources and specialized investigation modules while maintaining source traceability and human oversight.

---

## 🚀 7. If We Had More Time

Given additional development time, we would prioritize the following enhancements:

**1. Advanced Multimodal Evidence Analysis**

- Image and video analysis.
- Audio transcription and speaker identification.
- OCR for scanned documents.
- Metadata analysis for supported digital artifacts.

**2. Investigation Relationship Graph**

Build an interactive graph connecting:

- People
- Events
- Locations
- Evidence files
- Organizations
- Timelines

**3. Advanced AI Investigation Agents**

Introduce specialized agents for:

- Timeline analysis
- Entity correlation
- Contradiction analysis
- Evidence verification
- Investigation report generation

**4. Enterprise-Grade Security**

- Multi-factor authentication.
- Enterprise single sign-on.
- Advanced role-based permissions.
- Stronger evidence retention controls.
- Detailed audit trails.

**5. Advanced Investigation Analytics**

- Evidence relationship visualization.
- Confidence and uncertainty tracking.
- Investigation progress analytics.
- Automated evidence gap identification.

**6. Real-World Validation**

Test EvidenceIQ using authorized, anonymized investigation datasets and obtain feedback from forensic professionals.

---

## ✨ 8. Key Features

| Feature | Description |
|---|---|
| Case Management | Create and organize investigations |
| Evidence Upload | Upload supported investigation documents |
| Document Extraction | Extract searchable document content |
| SHA-256 Integrity | Generate evidence integrity hashes |
| Entity Extraction | Identify people, dates, and locations |
| Event Timeline | Organize events chronologically |
| Contradiction Detection | Identify potential conflicts across evidence |
| AI Investigation Assistant | Ask questions about case documents |
| Evidence Citations | Trace answers to source documents |
| Findings Review | Human validation of AI findings |
| Report Generation | Create structured investigation reports |
| Access Control | Restrict access according to assigned permissions |
| Audit Trail | Maintain records of relevant system activities |

---

## 🏗️ 9. System Architecture

```mermaid
flowchart TD
    A[Investigator / Admin] --> B[Next.js Frontend]
    B --> C[FastAPI Backend]

    C --> D[Authentication & Authorization]
    C --> E[Case Management]
    C --> F[Evidence Ingestion]

    F --> G[Document Extraction]
    G --> H[Text Processing & Chunking]
    H --> I[AI Fact & Entity Extraction]

    I --> J[Event Timeline Engine]
    I --> K[Contradiction Detection]

    H --> L[Vector / Semantic Retrieval]
    L --> M[Evidence-Grounded AI Assistant]

    J --> N[Investigation Findings]
    K --> N
    M --> N

    N --> O[Human Review]
    O --> P[Investigation Reports]

    C --> Q[(PostgreSQL Database)]
    F --> R[(Private Evidence Storage)]
    C --> S[Audit Logs]
```

### Architecture Principles

- Modular backend services.
- API-driven frontend and backend communication.
- Case-level access control.
- Evidence source traceability.
- Immutable original evidence handling.
- Human validation of AI-generated findings.

---

## 🧰 10. Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js |
| Programming Language | TypeScript |
| UI | Tailwind CSS |
| Backend | Python, FastAPI |
| Database | PostgreSQL / Supabase |
| Authentication | Supabase Auth / Configured authentication layer |
| File Storage | Supabase Storage / Local Storage |
| AI Integration | Gemini API |
| NLP | spaCy |
| Document Processing | PyMuPDF, python-docx |
| Semantic Search | pgvector / Configured retrieval backend |
| Integrity Verification | SHA-256 |
| API Communication | REST API |
| Version Control | Git & GitHub |

*The table describes the intended/current project stack. Remove or update any technology that is not actually integrated in your implementation.*

---

## 🛠️ 11. Getting Started

### Prerequisites

Install the following:

- Node.js 20+
- Python 3.11+
- Git
- Supabase account (if using Supabase services)
- Gemini API key (if external AI is enabled)

### Clone the Repository

```bash
git clone https://github.com/YOUR_USERNAME/EvidenceIQ.git
cd EvidenceIQ
```

### Backend Setup

```bash
cd backend

python -m venv venv
```

Activate the virtual environment.

**Windows:**

```bash
venv\Scripts\activate
```

**Linux / macOS:**

```bash
source venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the environment:

```bash
cp .env.example .env
```

On Windows Command Prompt:

```cmd
copy .env.example .env
```

Update the required environment variables in `.env`.

Start the backend:

```bash
uvicorn main:app --reload --port 8000
```

*Adjust the startup command if your actual FastAPI entry point is different.*

### Frontend Setup

Open a new terminal:

```bash
cd frontend
npm install
```

Configure the frontend environment:

```bash
cp .env.example .env.local
```

Start the development server:

```bash
npm run dev
```

Open:

```text
http://localhost:3000
```

Backend API documentation:

```text
http://localhost:8000/docs
```

### Environment Configuration

Example configuration:

```env
APP_ENV=development
APP_NAME=EvidenceIQ
API_PREFIX=/api/v1

DATABASE_URL=your_database_url

SUPABASE_URL=your_supabase_url
SUPABASE_ANON_KEY=your_supabase_anon_key
SUPABASE_SERVICE_ROLE_KEY=your_service_role_key

GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-2.5-flash

NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
```

**Security Note:** Never commit `.env` files, API keys, service-role keys, JWT secrets, or other credentials to GitHub. Keep privileged credentials on the backend only.

---

## 🔄 12. Application Workflow

```mermaid
flowchart TD
    A[Create Investigation Case] --> B[Upload Evidence]
    B --> C[Extract Document Content]
    C --> D[Generate Structured Facts]
    D --> E[Identify Entities and Events]
    E --> F[Reconstruct Timeline]
    F --> G[Correlate Evidence]
    G --> H[Detect Potential Contradictions]
    H --> I[Generate AI Findings]
    I --> J[Investigator Reviews Findings]
    J --> K[Generate Investigation Report]
```

### Example Investigation Scenario

**Case:** Operation Missing Ledger

**Scenario:** An organization reports that a confidential financial ledger has disappeared from its administrative office.

The investigator uploads:

- Security guard statement.
- Employee statement.
- CCTV observation report.
- Accounts manager statement.
- Inventory report.

EvidenceIQ analyzes the uploaded records and identifies:

| Finding | Classification |
|---|---|
| Different reported departure times for an employee | Potential contradiction requiring context |
| Reported employee presence conflicts with CCTV observation | Strong potential contradiction |
| Backpack observed by multiple sources | Corroborated observation |
| Cabinet access record does not identify the physical user | Evidence gap |
| Folder observed in CCTV footage, contents unknown | Unverified observation |
| Exact time of ledger disappearance is unknown | Evidence gap |

**Important:** These findings do not establish theft, guilt, or individual responsibility. They are leads for further investigation and require human verification.

---

## 🔐 13. Security & Evidence Integrity

EvidenceIQ is intended for sensitive investigative workflows. Security and traceability are therefore fundamental design requirements.

### Security Measures

- Role-based access control.
- Case-level authorization.
- Secure authentication.
- Private evidence storage.
- SHA-256 file integrity verification.
- Audit logging.
- Separation of original evidence and derived analysis.
- Server-side permission validation.

### Responsible AI Principles

- AI findings are not treated as proven facts.
- Findings should include supporting source references.
- Uncertainty must be preserved.
- Unsupported conclusions must be avoided.
- Investigators retain final decision-making authority.
- External AI processing of confidential evidence should require explicit organizational authorization.

---

## 🧪 14. Challenges & Innovations

### Challenges Addressed

**1. Understanding Context Across Documents**

A difference between two statements does not automatically mean a contradiction. The system must understand whether both statements describe the same event.

**2. Preserving Evidence Traceability**

Every important finding must be connected to the original document and relevant source text.

**3. Reducing AI Hallucinations**

The AI assistant should answer using retrieved case evidence and communicate when sufficient evidence is unavailable.

**4. Maintaining Evidence Integrity**

Original evidence must be preserved separately from extracted content, annotations, and generated findings.

### What Makes EvidenceIQ Different?

- Cross-document rather than isolated document analysis.
- Event-aware contradiction detection.
- Evidence-grounded AI responses.
- Source-linked investigative findings.
- Human-in-the-loop decision-making.
- Evidence integrity as part of the workflow.

---

## 🧪 15. Testing

Testing should cover both functional correctness and security.

| Test Area | Expected Result |
|---|---|
| Authentication | Authorized users can access their accounts |
| Access Control | Unauthorized users cannot access restricted cases |
| Evidence Upload | Supported files upload successfully |
| Text Extraction | Extracted content matches source documents |
| File Integrity | SHA-256 hash remains verifiable |
| Fact Extraction | Correct entities, dates, and events are extracted |
| Timeline | Events appear in chronological order |
| Contradiction Detection | Only contextually relevant conflicts are flagged |
| RAG | Answers contain valid source references |
| Report Generation | Reports contain reviewed findings |
| Audit Logging | Important actions are recorded |

### Test Data

Use synthetic or properly authorized and anonymized investigation records during development and demonstrations.

---

## 👨‍💻 16. Team

### Built By

**[Ghost Coders]**

| Team Member | Role |
|---|---|
| [Pradeep S] | [Full-Stack Developer] |
| [Yuvathilagan K] | [Tester] |

### Project Information

- **Project Name:** EvidenceIQ
- **Domain:** Artificial Intelligence / Digital Forensics
- **Category:** Evidence Intelligence & Investigation Automation
- **Development:** Hackathon Project
- **Repository:** [GitHub Repository URL]


```bash
git checkout -b feature/your-feature
git add .
git commit -m "Add: your feature"
git push origin feature/your-feature
```

---

## 📜 17. License

This project is licensed under the MIT License.

See the [LICENSE](LICENSE) file for details.

---

<p align="center">
  <h3>🔍 EvidenceIQ</h3>
  <b>From Evidence to Intelligence. From Information to Insight.</b>
  <br/>
  <i>Making investigations smarter, faster, and more evidence-driven.</i>
</p>

<p align="center">
  ⭐ If you find this project interesting, consider starring the repository!
</p>
