"""Case-scoped cited RAG chat & hybrid retrieval API routes."""

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import ORG_ADMIN_ROLES, get_client_ip, get_current_user, require_case_access
from app.db.session import get_db
from app.models.entities import ChatMessage, ChatSession, Organization, User
from app.schemas.common import (
    AskQuestionRequest,
    ChatCitation,
    ChatMessageResponse,
    ChatSessionResponse,
    CreateChatSessionRequest,
    RetrievalQueryRequest,
    RetrievedChunkResponse,
)
from app.services.audit import record_audit_event
from app.services.rag_chat import answer_case_question
from app.services.retrieval import retrieve_case_evidence

router = APIRouter(prefix="/cases/{case_id}", tags=["assistant"])


def _get_authorized_session(
    db: Session,
    case_id: str,
    session_id: str,
    user: User,
    effective_role: str,
) -> ChatSession:
    session = db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.case_id == case_id)
    ).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found.")
    if session.user_id != user.id and effective_role not in ORG_ADMIN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only access your own investigation chat sessions.",
        )
    return session


def _serialize_message(msg: ChatMessage) -> ChatMessageResponse:
    return ChatMessageResponse(
        id=msg.id,
        session_id=msg.session_id,
        role=msg.role,  # type: ignore[arg-type]
        content=msg.content,
        citations=[ChatCitation(**c) for c in (msg.citations_json or [])],
        abstained=msg.abstained,
        abstention_reason=msg.abstention_reason,
        model_run_id=msg.model_run_id,
        created_at=msg.created_at,
    )


@router.post("/retrieve", response_model=List[RetrievedChunkResponse])
def search_case_evidence(
    case_id: str,
    payload: RetrievalQueryRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[RetrievedChunkResponse]:
    """Direct hybrid retrieval endpoint strictly enforcing case permissions."""
    ctx = require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    hits = retrieve_case_evidence(
        db,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        query=payload.query,
        top_k=payload.top_k,
        document_id=payload.document_id,
    )
    return [
        RetrievedChunkResponse(
            chunk_id=h.chunk_id,
            document_id=h.document_id,
            document_filename=h.document_filename,
            page_number=h.page_number,
            start_char=h.start_char,
            end_char=h.end_char,
            quoted_text=h.quoted_text,
            score=h.score,
            lexical_score=h.lexical_score,
            vector_score=h.vector_score,
            exact_ref_match=h.exact_ref_match,
            verified_in_source=h.verified_in_source,
        )
        for h in hits
    ]


@router.get("/chat/sessions", response_model=List[ChatSessionResponse])
def list_chat_sessions(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ChatSessionResponse]:
    ctx = require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    stmt = select(ChatSession).where(ChatSession.case_id == case_id)
    if ctx.effective_role not in ORG_ADMIN_ROLES:
        stmt = stmt.where(ChatSession.user_id == current_user.id)
    stmt = stmt.order_by(ChatSession.updated_at.desc())
    sessions = db.execute(stmt).scalars().all()
    return [
        ChatSessionResponse(
            id=s.id,
            case_id=s.case_id,
            user_id=s.user_id,
            title=s.title,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
        for s in sessions
    ]


@router.post("/chat/sessions", response_model=ChatSessionResponse, status_code=status.HTTP_201_CREATED)
def create_chat_session(
    case_id: str,
    payload: CreateChatSessionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionResponse:
    ip_addr = get_client_ip(request)
    ctx = require_case_access(db, current_user, case_id, ip_address=ip_addr)
    session = ChatSession(
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        user_id=current_user.id,
        title=payload.title.strip(),
    )
    db.add(session)
    db.flush()
    record_audit_event(
        db,
        action="chat.session_created",
        resource_type="chat_session",
        resource_id=session.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(session)
    return ChatSessionResponse(
        id=session.id,
        case_id=session.case_id,
        user_id=session.user_id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


@router.get("/chat/sessions/{session_id}/messages", response_model=List[ChatMessageResponse])
def list_chat_messages(
    case_id: str,
    session_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ChatMessageResponse]:
    ctx = require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    _get_authorized_session(db, case_id, session_id, current_user, ctx.effective_role)
    msgs = (
        db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
        )
        .scalars()
        .all()
    )
    return [_serialize_message(m) for m in msgs]


@router.post("/chat/sessions/{session_id}/messages", response_model=ChatMessageResponse, status_code=status.HTTP_201_CREATED)
def ask_assistant(
    case_id: str,
    session_id: str,
    payload: AskQuestionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatMessageResponse:
    ip_addr = get_client_ip(request)
    ctx = require_case_access(db, current_user, case_id, ip_address=ip_addr)
    session = _get_authorized_session(db, case_id, session_id, current_user, ctx.effective_role)
    org = db.execute(select(Organization).where(Organization.id == ctx.case.organization_id)).scalar_one()

    user_msg = ChatMessage(
        session_id=session.id,
        role="user",
        content=payload.question.strip(),
        citations_json=[],
        abstained=False,
    )
    db.add(user_msg)
    db.flush()

    result = answer_case_question(
        db,
        organization=org,
        case=ctx.case,
        actor_id=current_user.id,
        question=payload.question.strip(),
        document_id=payload.document_id,
    )

    assistant_msg = ChatMessage(
        session_id=session.id,
        role="assistant",
        content=result["answer"],
        citations_json=result["citations"],
        abstained=result["abstained"],
        abstention_reason=result["abstention_reason"],
        model_run_id=result["model_run_id"],
    )
    db.add(assistant_msg)
    session.updated_at = datetime.now(timezone.utc)
    if session.title == "New Investigation Session":
        session.title = payload.question.strip()[:60]

    record_audit_event(
        db,
        action="chat.question_answered",
        resource_type="chat_session",
        resource_id=session.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        metadata={
            "abstained": result["abstained"],
            "citation_count": len(result["citations"]),
            "provider": result["provider"],
            "external_ai_used": result["external_ai_used"],
        },
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(assistant_msg)
    return _serialize_message(assistant_msg)
