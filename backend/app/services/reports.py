"""Forensic investigation report exporter (PDF via PyMuPDF, Markdown, and JSON).

Every exported report embeds:
  - Prominent disclaimer: Potential Findings Only — Not Proven Facts
  - Immutable evidence custody manifest with SHA-256 hashes
  - Extracted facts count & potential findings with verbatim cited excerpts
  - Append-only human review history
  - Investigator notes, AI model governance runs, and recent audit events
"""

from datetime import datetime, timezone
import html
import io
import json
import threading
from typing import Any, Dict, List

import pymupdf

_MUPDF_PDF_LOCK = threading.Lock()
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    AuditEvent,
    Case,
    Document,
    Fact,
    Finding,
    ModelRun,
    Organization,
    Review,
    SourceExcerpt,
    User,
)


def _user_names(db: Session, ids: set[str]) -> Dict[str, str]:
    if not ids:
        return {}
    rows = db.execute(select(User).where(User.id.in_(ids))).scalars().all()
    return {u.id: u.full_name for u in rows}


def build_case_report_data(
    db: Session,
    *,
    organization: Organization,
    case: Case,
    generated_by: User,
) -> Dict[str, Any]:
    """Assemble a complete, authorization-scoped case report snapshot from DB."""
    docs = list(
        db.execute(
            select(Document)
            .where(Document.case_id == case.id)
            .order_by(Document.created_at.asc())
        )
        .scalars()
        .all()
    )
    doc_map = {d.id: d for d in docs}

    excerpts = list(
        db.execute(select(SourceExcerpt).where(SourceExcerpt.case_id == case.id)).scalars().all()
    )
    excerpt_map = {e.id: e for e in excerpts}

    facts = list(
        db.execute(select(Fact).where(Fact.case_id == case.id).order_by(Fact.created_at.asc()))
        .scalars()
        .all()
    )
    fact_map = {f.id: f for f in facts}

    findings = list(
        db.execute(
            select(Finding).where(Finding.case_id == case.id).order_by(Finding.created_at.desc())
        )
        .scalars()
        .all()
    )

    reviews = list(
        db.execute(
            select(Review)
            .where(Review.case_id == case.id)
            .order_by(Review.created_at.desc())
        )
        .scalars()
        .all()
    )

    model_runs = list(
        db.execute(
            select(ModelRun)
            .where(ModelRun.case_id == case.id)
            .order_by(ModelRun.created_at.desc())
        )
        .scalars()
        .all()
    )

    audit_events = list(
        db.execute(
            select(AuditEvent)
            .where(AuditEvent.case_id == case.id)
            .order_by(AuditEvent.created_at.desc())
            .limit(100)
        )
        .scalars()
        .all()
    )

    user_ids = {r.reviewer_id for r in reviews}
    user_ids |= {e.actor_id for e in audit_events if e.actor_id}
    user_ids.add(generated_by.id)
    names = _user_names(db, user_ids)

    reviews_by_finding: Dict[str, List[Dict[str, Any]]] = {}
    for r in reviews:
        if r.target_type == "finding":
            reviews_by_finding.setdefault(r.target_id, []).append(
                {
                    "id": r.id,
                    "reviewer": names.get(r.reviewer_id, "Unknown"),
                    "decision": r.decision,
                    "rationale": r.rationale,
                    "previous_status": r.previous_status,
                    "new_status": r.new_status,
                    "created_at": r.created_at.isoformat(),
                }
            )

    notes = [
        {
            "id": e.id,
            "author": names.get(e.actor_id, "System") if e.actor_id else "System",
            "content": str((e.metadata_json or {}).get("content", "")),
            "linked_document": doc_map[(e.metadata_json or {}).get("linked_document_id")].original_filename
            if (e.metadata_json or {}).get("linked_document_id") in doc_map
            else None,
            "page_number": (e.metadata_json or {}).get("page_number"),
            "created_at": e.created_at.isoformat(),
        }
        for e in audit_events
        if e.action == "case.note_added"
    ]

    finding_entries = []
    for fn in findings:
        ex_a = excerpt_map.get(fn.excerpt_a_id) if fn.excerpt_a_id else None
        ex_b = excerpt_map.get(fn.excerpt_b_id) if fn.excerpt_b_id else None
        fa = fact_map.get(fn.fact_a_id) if fn.fact_a_id else None
        fb = fact_map.get(fn.fact_b_id) if fn.fact_b_id else None
        finding_entries.append(
            {
                "id": fn.id,
                "classification": fn.classification,
                "is_potential_finding": fn.is_potential_finding,
                "status": fn.status,
                "confidence": fn.confidence,
                "title": fn.title,
                "summary": fn.summary,
                "rationale": fn.rationale,
                "distinction_notes": fn.distinction_notes,
                "supersedes_finding_id": fn.supersedes_finding_id,
                "sources": [
                    {
                        "label": lbl,
                        "document_id": ex.document_id,
                        "document_filename": doc_map[ex.document_id].original_filename
                        if ex.document_id in doc_map
                        else "unknown",
                        "page_number": ex.page_number,
                        "quoted_text": ex.quoted_text,
                        "verified_in_source": ex.verified_in_source,
                        "fact_statement": f.statement if f else None,
                    }
                    for lbl, ex, f in (("Source A", ex_a, fa), ("Source B", ex_b, fb))
                    if ex is not None
                ],
                "reviews": reviews_by_finding.get(fn.id, []),
                "created_at": fn.created_at.isoformat(),
            }
        )

    return {
        "disclaimer": (
            "PILOT FORENSIC REPORT — POTENTIAL FINDINGS ONLY, NOT PROVEN FACTS. "
            "All automated extractions, comparisons, and RAG summaries require independent "
            "human verification against immutable original evidence files."
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_by": {
            "id": generated_by.id,
            "name": generated_by.full_name,
            "email": generated_by.email,
        },
        "organization": {
            "id": organization.id,
            "name": organization.name,
            "ai_data_processing_approved": organization.ai_data_processing_approved,
            "ai_dpa_reference": organization.ai_dpa_reference,
        },
        "case": {
            "id": case.id,
            "case_number": case.case_number,
            "title": case.title,
            "description": case.description,
            "status": case.status,
            "classification": case.classification,
            "allow_external_ai": case.allow_external_ai,
        },
        "summary": {
            "document_count": len(docs),
            "fact_count": len(facts),
            "finding_count": len(findings),
            "potential_contradictions": sum(
                1 for fn in findings if fn.classification == "genuine_contradiction"
            ),
            "reviewed_findings": sum(1 for fn in findings if fn.status != "pending_review"),
            "note_count": len(notes),
            "model_run_count": len(model_runs),
        },
        "evidence_manifest": [
            {
                "document_id": d.id,
                "filename": d.original_filename,
                "mime_type": d.mime_type,
                "size_bytes": d.size_bytes,
                "page_count": d.page_count,
                "sha256_hash": d.sha256_hash,
                "storage_backend": d.storage_backend,
                "status": d.status,
                "uploaded_at": d.created_at.isoformat(),
            }
            for d in docs
        ],
        "findings": finding_entries,
        "notes": notes,
        "model_runs": [
            {
                "id": mr.id,
                "purpose": mr.purpose,
                "provider": mr.provider,
                "model_name": mr.model_name,
                "prompt_version": mr.prompt_version,
                "data_processing_approved": mr.data_processing_approved,
                "output_schema_valid": mr.output_schema_valid,
                "latency_ms": mr.latency_ms,
                "status": mr.status,
                "created_at": mr.created_at.isoformat(),
            }
            for mr in model_runs
        ],
        "audit_events": [
            {
                "id": e.id,
                "action": e.action,
                "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
                "outcome": e.outcome,
                "created_at": e.created_at.isoformat(),
            }
            for e in audit_events[:40]
        ],
    }


def render_report_json(data: Dict[str, Any]) -> bytes:
    return json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")


def render_report_markdown(data: Dict[str, Any]) -> bytes:
    lines: List[str] = [
        f"# EvidenceIQ Investigation Report — {data['case']['case_number']}",
        "",
        f"**Title:** {data['case']['title']}  ",
        f"**Organization:** {data['organization']['name']}  ",
        f"**Classification:** {data['case']['classification'].upper()} | **Status:** {data['case']['status']}  ",
        f"**Generated:** {data['generated_at']} by {data['generated_by']['name']} ({data['generated_by']['email']})",
        "",
        f"> **DISCLAIMER:** {data['disclaimer']}",
        "",
        "## Executive Summary",
        f"- **Evidence Documents:** {data['summary']['document_count']}",
        f"- **Extracted Facts (Potential):** {data['summary']['fact_count']}",
        f"- **Cross-Document Findings:** {data['summary']['finding_count']} "
        f"({data['summary']['potential_contradictions']} potential contradiction(s))",
        f"- **Findings Reviewed:** {data['summary']['reviewed_findings']}",
        f"- **Investigator Notes:** {data['summary']['note_count']}",
        "",
        "## Evidence Custody Manifest (Immutable SHA-256)",
        "| Filename | Pages | Size (bytes) | Status | SHA-256 |",
        "|---|---:|---:|---|---|",
    ]
    for d in data["evidence_manifest"]:
        lines.append(
            f"| {d['filename']} | {d['page_count'] or '—'} | {d['size_bytes']} | "
            f"{d['status']} | `{d['sha256_hash']}` |"
        )

    lines.extend(["", "## Potential Findings & Review History"])
    if not data["findings"]:
        lines.append("_No findings recorded yet._")
    for idx, fn in enumerate(data["findings"], start=1):
        lines.extend(
            [
                "",
                f"### {idx}. [{fn['classification']}] {fn['title']}",
                f"- **Status:** {fn['status']} | **Potential Finding:** Yes | "
                f"**Confidence:** {round((fn['confidence'] or 0) * 100)}%",
                f"- **Summary:** {fn['summary']}",
                f"- **Rationale & Limitations:** {fn['rationale']}",
            ]
        )
        for src in fn["sources"]:
            lines.append(
                f"  - **{src['label']}** (`{src['document_filename']}`, p.{src['page_number']}, "
                f"verified={src['verified_in_source']}): \"{src['quoted_text']}\""
            )
        if fn["reviews"]:
            lines.append("- **Review Decisions (Append-Only):**")
            for rev in fn["reviews"]:
                lines.append(
                    f"  - {rev['created_at']} — **{rev['reviewer']}** `{rev['decision']}` "
                    f"({rev['previous_status']} -> {rev['new_status']}): {rev['rationale']}"
                )

    lines.extend(["", "## Investigator Notes"])
    if not data["notes"]:
        lines.append("_No investigator notes recorded._")
    for n in data["notes"]:
        loc = (
            f" ({n['linked_document']} p.{n['page_number']})"
            if n.get("linked_document") and n.get("page_number")
            else (f" ({n['linked_document']})" if n.get("linked_document") else "")
        )
        lines.append(f"- **{n['created_at']} — {n['author']}{loc}:** {n['content']}")

    lines.extend(["", "## AI Model Governance Runs"])
    for mr in data["model_runs"]:
        lines.append(
            f"- `{mr['provider']}` / `{mr['model_name']}` ({mr['purpose']}) — "
            f"DPA approved: {mr['data_processing_approved']} | status: {mr['status']}"
        )

    lines.extend(["", "## Recent Case Audit Trail"])
    for ev in data["audit_events"]:
        lines.append(f"- `{ev['created_at']}` — **{ev['action']}** ({ev['outcome']}) by {ev['actor']}")

    return "\n".join(lines).encode("utf-8")


def render_report_pdf(data: Dict[str, Any]) -> bytes:
    """Render a clean, paginated forensic PDF investigation report using PyMuPDF Story."""
    esc = html.escape

    manifest_rows = "".join(
        f"<tr>"
        f"<td>{esc(str(d['filename']))}</td>"
        f"<td>{esc(str(d['page_count'] if d['page_count'] is not None else '-'))}</td>"
        f"<td>{esc(str(d['status']))}</td>"
        f"<td style='font-family:monospace;font-size:6.5pt;'>{esc(str(d['sha256_hash']))}</td>"
        f"</tr>"
        for d in data["evidence_manifest"]
    ) or "<tr><td colspan='4'>No documents uploaded.</td></tr>"

    findings_html = ""
    for idx, fn in enumerate(data["findings"], start=1):
        src_html = ""
        for s in fn["sources"]:
            src_html += (
                f"<p style='margin:2pt 0 2pt 8pt;font-size:8pt;'>"
                f"<b>{esc(s['label'])}</b> — {esc(s['document_filename'])}, p.{esc(str(s['page_number']))} "
                f"(verified={esc(str(s['verified_in_source']))}): "
                f"<i>&ldquo;{esc(s['quoted_text'][:500])}&rdquo;</i></p>"
            )
        rev_html = ""
        for rv in fn["reviews"]:
            rev_html += (
                f"<p style='margin:2pt 0 2pt 8pt;font-size:7.5pt;color:#1e3a8a;'>"
                f"<b>Review ({esc(rv['decision'])})</b> by {esc(rv['reviewer'])} on {esc(rv['created_at'][:19])}: "
                f"{esc(rv['rationale'])} [{esc(rv['previous_status'])} -&gt; {esc(rv['new_status'])}]</p>"
            )
        findings_html += (
            f"<div style='margin-bottom:10pt;padding:6pt;border:0.5pt solid #cbd5e1;'>"
            f"<p style='margin:0 0 3pt 0;font-size:9.5pt;'><b>{idx}. [{esc(fn['classification'])}] {esc(fn['title'])}</b></p>"
            f"<p style='margin:0 0 3pt 0;font-size:8pt;color:#475569;'>"
            f"Potential Finding (Not Proven Fact) | Status: <b>{esc(fn['status'])}</b> | "
            f"Confidence: {round((fn['confidence'] or 0) * 100)}%</p>"
            f"<p style='margin:0 0 3pt 0;font-size:8.5pt;'>{esc(fn['summary'])}</p>"
            f"<p style='margin:0 0 4pt 0;font-size:8pt;color:#334155;'>{esc(fn['rationale'][:900])}</p>"
            f"{src_html}{rev_html}</div>"
        )
    if not findings_html:
        findings_html = "<p style='font-size:8.5pt;color:#64748b;'>No findings recorded yet.</p>"

    notes_html = "".join(
        f"<p style='margin:3pt 0;font-size:8pt;'><b>{esc(n['author'])}</b> ({esc(n['created_at'][:19])}): "
        f"{esc(n['content'])}</p>"
        for n in data["notes"]
    ) or "<p style='font-size:8pt;color:#64748b;'>No investigator notes recorded.</p>"

    audit_html = "".join(
        f"<p style='margin:1.5pt 0;font-size:7pt;font-family:monospace;'>"
        f"{esc(e['created_at'][:19])} | {esc(e['action'])} | {esc(e['outcome'])} | {esc(e['actor'])}</p>"
        for e in data["audit_events"][:25]
    )

    doc_html = f"""
    <html>
    <head>
      <style>
        body {{ font-family: sans-serif; color: #0f172a; font-size: 9pt; line-height: 1.35; }}
        h1 {{ font-size: 16pt; color: #1e3a8a; margin: 0 0 4pt 0; }}
        h2 {{ font-size: 11pt; color: #0f172a; border-bottom: 1pt solid #cbd5e1; padding-bottom: 2pt; margin: 12pt 0 6pt 0; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 4pt; }}
        th {{ background-color: #f1f5f9; text-align: left; font-size: 7.5pt; padding: 3pt; border: 0.5pt solid #cbd5e1; }}
        td {{ font-size: 7.5pt; padding: 3pt; border: 0.5pt solid #cbd5e1; vertical-align: top; }}
        .disclaimer {{ background-color: #fef3c7; border: 0.75pt solid #f59e0b; padding: 6pt; font-size: 8pt; margin: 8pt 0; }}
      </style>
    </head>
    <body>
      <h1>EvidenceIQ Investigation Report</h1>
      <p style='margin:0;font-size:10pt;'><b>{esc(data['case']['case_number'])} — {esc(data['case']['title'])}</b></p>
      <p style='margin:2pt 0 6pt 0;font-size:8pt;color:#475569;'>
        Organization: {esc(data['organization']['name'])} |
        Classification: {esc(data['case']['classification'].upper())} |
        Status: {esc(data['case']['status'])} |
        Generated: {esc(data['generated_at'][:19])} UTC by {esc(data['generated_by']['name'])}
      </p>
      <div class='disclaimer'><b>FORENSIC NOTICE:</b> {esc(data['disclaimer'])}</div>

      <h2>Executive Summary</h2>
      <p style='font-size:8.5pt;'>
        Documents: <b>{data['summary']['document_count']}</b> &nbsp;|&nbsp;
        Extracted Facts: <b>{data['summary']['fact_count']}</b> &nbsp;|&nbsp;
        Findings: <b>{data['summary']['finding_count']}</b>
        ({data['summary']['potential_contradictions']} potential contradiction(s)) &nbsp;|&nbsp;
        Reviewed: <b>{data['summary']['reviewed_findings']}</b> &nbsp;|&nbsp;
        Notes: <b>{data['summary']['note_count']}</b>
      </p>

      <h2>Evidence Custody Manifest (Immutable SHA-256)</h2>
      <table>
        <thead><tr><th>Filename</th><th>Pages</th><th>Status</th><th>SHA-256 Hash</th></tr></thead>
        <tbody>{manifest_rows}</tbody>
      </table>

      <h2>Potential Findings &amp; Review History</h2>
      {findings_html}

      <h2>Investigator Notes</h2>
      {notes_html}

      <h2>Recent Case Audit Trail</h2>
      {audit_html}
    </body>
    </html>
    """

    # Render HTML Story across Letter pages in memory (locked for MuPDF C thread safety)
    with _MUPDF_PDF_LOCK:
        story = pymupdf.Story(html=doc_html)
        mediabox = pymupdf.paper_rect("letter")
        content_rect = mediabox + (36, 36, -36, -36)
        out_buf = io.BytesIO()
        doc_writer = pymupdf.DocumentWriter(out_buf)
        more = True
        while more:
            device = doc_writer.begin_page(mediabox)
            more, _ = story.place(content_rect)
            story.draw(device)
            doc_writer.end_page()
        doc_writer.close()
        return out_buf.getvalue()
