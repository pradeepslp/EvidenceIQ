"""Hybrid AI intelligence API routes: analyze, facts, entities, findings, and model runs."""

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_case_access
from app.db.session import get_db
from app.models.entities import (
    Document,
    Fact,
    Finding,
    ModelRun,
    Organization,
    SourceExcerpt,
    User,
)
from app.schemas.common import (
    AnalyzeCaseResponse,
    FactResponse,
    FindingResponse,
    ModelRunResponse,
    ResolvedEntityResponse,
    SourceExcerptView,
)
from app.services.intelligence import analyze_case_evidence, compute_case_entities

router = APIRouter(prefix="/cases/{case_id}", tags=["intelligence"])

ANALYZE_ALLOWED_ROLES = {"owner", "admin", "lead_investigator", "analyst"}


def _build_lookup_maps(db: Session, case_id: str):
    docs = db.execute(select(Document).where(Document.case_id == case_id)).scalars().all()
    doc_names: Dict[str, str] = {d.id: d.original_filename for d in docs}

    excerpts = db.execute(select(SourceExcerpt).where(SourceExcerpt.case_id == case_id)).scalars().all()
    excerpt_map: Dict[str, SourceExcerptView] = {
        ex.id: SourceExcerptView(
            id=ex.id,
            document_id=ex.document_id,
            document_filename=doc_names.get(ex.document_id, "unknown"),
            page_number=ex.page_number,
            start_char=ex.start_char,
            end_char=ex.end_char,
            quoted_text=ex.quoted_text,
            excerpt_hash=ex.excerpt_hash,
            verified_in_source=ex.verified_in_source,
        )
        for ex in excerpts
    }
    return doc_names, excerpt_map


def _serialize_fact(
    f: Fact,
    doc_names: Dict[str, str],
    excerpt_map: Dict[str, SourceExcerptView],
) -> FactResponse:
    return FactResponse(
        id=f.id,
        case_id=f.case_id,
        document_id=f.document_id,
        document_filename=doc_names.get(f.document_id, "unknown"),
        subject=f.subject,
        predicate=f.predicate,
        object_value=f.object_value,
        statement=f.statement,
        actor_names=f.actor_names or [],
        event_time_text=f.event_time_text,
        location_text=f.location_text,
        uncertainty_level=f.uncertainty_level,
        confidence=f.confidence,
        is_potential_finding=f.is_potential_finding,
        status=f.status,
        model_run_id=f.model_run_id,
        source_excerpt=excerpt_map.get(f.source_excerpt_id) if f.source_excerpt_id else None,
        created_at=f.created_at,
    )


def _split_limitations(rationale: str) -> tuple[str, str]:
    marker = "\n\nLimitations & Uncertainty: "
    if marker in rationale:
        body, lim = rationale.split(marker, 1)
        return body, lim
    return rationale, "Potential finding generated from extracted text; requires human verification."


@router.post("/analyze", response_model=AnalyzeCaseResponse)
def run_case_analysis(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AnalyzeCaseResponse:
    """Trigger hybrid NER, entity resolution, fact extraction, and cross-document comparison."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles=ANALYZE_ALLOWED_ROLES,
        ip_address=ip_addr,
    )
    org = db.execute(select(Organization).where(Organization.id == ctx.case.organization_id)).scalar_one()

    try:
        summary = analyze_case_evidence(
            db,
            organization=org,
            case=ctx.case,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return AnalyzeCaseResponse(**summary)


@router.get("/facts", response_model=List[FactResponse])
def list_case_facts(
    case_id: str,
    request: Request,
    q: Optional[str] = Query(default=None, max_length=200),
    uncertainty: Optional[str] = Query(default=None),
    document_id: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[FactResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    doc_names, excerpt_map = _build_lookup_maps(db, case_id)

    stmt = select(Fact).where(Fact.case_id == case_id)
    if uncertainty:
        stmt = stmt.where(Fact.uncertainty_level == uncertainty)
    if document_id:
        stmt = stmt.where(Fact.document_id == document_id)
    stmt = stmt.order_by(Fact.created_at.desc())

    facts = list(db.execute(stmt).scalars().all())
    if q:
        needle = q.lower().strip()
        facts = [
            f for f in facts
            if needle in f.statement.lower()
            or needle in f.subject.lower()
            or needle in f.object_value.lower()
            or any(needle in a.lower() for a in (f.actor_names or []))
        ]
    return [_serialize_fact(f, doc_names, excerpt_map) for f in facts]


@router.get("/entities", response_model=List[ResolvedEntityResponse])
def list_case_entities(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ResolvedEntityResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    clusters = compute_case_entities(db, case_id)
    return [
        ResolvedEntityResponse(
            canonical_name=c.canonical_name,
            entity_type=c.entity_type,
            aliases=c.aliases,
            mention_count=c.mention_count,
            document_ids=sorted(c.document_ids),
            page_refs=sorted(c.page_refs),
            ambiguous=c.ambiguous,
            ambiguity_note=c.ambiguity_note,
        )
        for c in clusters
    ]


@router.get("/findings", response_model=List[FindingResponse])
def list_case_findings(
    case_id: str,
    request: Request,
    classification: Optional[str] = Query(default=None),
    review_status: Optional[str] = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[FindingResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    doc_names, excerpt_map = _build_lookup_maps(db, case_id)

    all_facts = db.execute(select(Fact).where(Fact.case_id == case_id)).scalars().all()
    fact_map: Dict[str, FactResponse] = {
        f.id: _serialize_fact(f, doc_names, excerpt_map) for f in all_facts
    }

    stmt = select(Finding).where(Finding.case_id == case_id)
    if classification:
        stmt = stmt.where(Finding.classification == classification)
    if review_status:
        stmt = stmt.where(Finding.status == review_status)
    stmt = stmt.order_by(Finding.created_at.desc())

    findings = list(db.execute(stmt).scalars().all())
    results: List[FindingResponse] = []
    for fn in findings:
        ex_a = excerpt_map.get(fn.excerpt_a_id) if fn.excerpt_a_id else None
        ex_b = excerpt_map.get(fn.excerpt_b_id) if fn.excerpt_b_id else None
        doc_ids: List[str] = []
        page_refs: List[str] = []
        for ex in (ex_a, ex_b):
            if ex is not None:
                if ex.document_id not in doc_ids:
                    doc_ids.append(ex.document_id)
                ref = f"{ex.document_filename} p.{ex.page_number}"
                if ref not in page_refs:
                    page_refs.append(ref)

        body_rationale, limitations = _split_limitations(fn.rationale)
        results.append(
            FindingResponse(
                id=fn.id,
                case_id=fn.case_id,
                model_run_id=fn.model_run_id,
                classification=fn.classification,  # type: ignore[arg-type]
                title=fn.title,
                summary=fn.summary,
                rationale=body_rationale,
                distinction_notes=fn.distinction_notes,
                uncertainty_and_limitations=limitations,
                confidence=fn.confidence,
                is_potential_finding=fn.is_potential_finding,
                status=fn.status,
                supersedes_finding_id=fn.supersedes_finding_id,
                supporting_document_ids=doc_ids,
                page_references=page_refs,
                fact_a=fact_map.get(fn.fact_a_id) if fn.fact_a_id else None,
                fact_b=fact_map.get(fn.fact_b_id) if fn.fact_b_id else None,
                excerpt_a=ex_a,
                excerpt_b=ex_b,
                created_at=fn.created_at,
                updated_at=fn.updated_at,
            )
        )
    return results


@router.get("/model-runs", response_model=List[ModelRunResponse])
def list_case_model_runs(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ModelRunResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    runs = (
        db.execute(
            select(ModelRun)
            .where(ModelRun.case_id == case_id)
            .order_by(ModelRun.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    return [
        ModelRunResponse(
            id=r.id,
            case_id=r.case_id,
            purpose=r.purpose,
            provider=r.provider,
            model_name=r.model_name,
            prompt_version=r.prompt_version,
            data_processing_approved=r.data_processing_approved,
            dpa_reference=r.dpa_reference,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            latency_ms=r.latency_ms,
            output_schema_valid=r.output_schema_valid,
            status=r.status,
            error_message=r.error_message,
            created_at=r.created_at,
        )
        for r in runs
    ]
