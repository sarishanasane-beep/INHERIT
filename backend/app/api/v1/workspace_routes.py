"""Project workspace routes: tasks, conversations, documents, decisions, questions, Code Map, GitHub."""

from __future__ import annotations

import json

import anyio
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.app.ai.providers.factory import build_ai_provider
from backend.app.api.deps import (
    TransactionalAPIRoute,
    activate_tenant_context,
    get_app_settings,
    get_current_user,
    get_db,
)
from backend.app.core.config import Settings
from backend.app.core.errors import ConflictError, ForbiddenError, NotFoundError
from backend.app.db.base import utc_now
from backend.app.integrations.github_public import fetch_public_github_metadata
from backend.app.integrations.storage import build_object_storage
from backend.app.models.collaboration import (
    Conversation,
    Message,
    Task,
    TaskDependency,
    TaskHistory,
)
from backend.app.models.knowledge import (
    CodeComponent,
    CodeRelationship,
    Document,
    DocumentVersion,
    OpenQuestion,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.operations import BackgroundJob, IntegrationConnection
from backend.app.models.tenancy import OrganizationMember, Project, User
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.schemas.api import (
    BackgroundJobOut,
    CodeComponentCreate,
    CodeComponentUpdate,
    CodeRelationshipCreate,
    ConversationCreate,
    ConversationOut,
    DecisionCreate,
    DecisionOut,
    DecisionUpdate,
    DocumentOut,
    DocumentReprocessRequest,
    DocumentVersionOut,
    MessageCreate,
    MessageOut,
    PublicGitHubConnectRequest,
    QuestionCreate,
    QuestionOut,
    QuestionUpdate,
    SignedDownloadOut,
    SourceChunkOut,
    TaskCreate,
    TaskDependencyCreate,
    TaskHistoryOut,
    TaskOut,
    TaskUpdate,
)
from backend.app.security.rbac import (
    PROJECT_ADMIN_ROLES,
    PROJECT_STANDARD_ROLES,
    PROJECT_WRITE_ROLES,
    require_project_member,
)
from backend.app.security.url_safety import validate_public_github_url
from backend.app.services.audit import create_notification, record_audit_log
from backend.app.security.uploads import (
    build_malware_scanner,
    read_upload_bounded,
    run_malware_scan,
    validate_upload,
)
from backend.app.services.document_service import (
    delete_project_document,
    download_project_document,
    generate_document_download_url,
    ingest_stored_document_version,
    list_document_chunks,
    list_document_versions,
    upload_project_document,
)
from backend.app.services.knowledge_service import extract_claims_from_source
from worker.runner import (
    cancel_tenant_job,
    enqueue_tenant_job,
    process_single_job,
    retry_tenant_job,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/projects/{project_id}",
    route_class=TransactionalAPIRoute,
)


def _verify_org_user_reference(
    db: Session,
    organization_id: str,
    target_user_id: str | None,
) -> None:
    """Prevent assigning or linking users from outside the tenant organization."""
    if target_user_id is None:
        return
    membership = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == target_user_id,
        )
    )
    if membership is None:
        raise NotFoundError("Referenced user does not belong to this organization.")


@router.get("/overview")
def get_project_overview(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    member = require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )

    project = get_scoped_or_404(db, Project, project_id, organization_id)
    tasks_total, tasks_active, tasks_blocked = db.execute(
        select(
            func.count(Task.id),
            func.coalesce(
                func.sum(case((Task.status.in_(("to_do", "in_progress", "in_review")), 1), else_=0)),
                0,
            ),
            func.coalesce(func.sum(case((Task.status == "blocked", 1), else_=0)), 0),
        ).where(Task.organization_id == organization_id, Task.project_id == project_id)
    ).one()
    decisions_count = db.scalar(
        select(func.count(TechnicalDecision.id)).where(
            TechnicalDecision.organization_id == organization_id,
            TechnicalDecision.project_id == project_id,
        )
    )
    open_questions_count = db.scalar(
        select(func.count(OpenQuestion.id)).where(
            OpenQuestion.organization_id == organization_id,
            OpenQuestion.project_id == project_id,
            OpenQuestion.status.in_(("open", "in_progress")),
        )
    )
    documents_count = db.scalar(
        select(func.count(Document.id)).where(
            Document.organization_id == organization_id,
            Document.project_id == project_id,
        )
    )
    return {
        "project": {
            "id": project.id,
            "name": project.name,
            "slug": project.slug,
            "description": project.description,
            "goals": project.goals,
            "tech_stack": project.tech_stack,
            "status": project.status,
            "repository_url": project.repository_url,
            "your_role": member.role,
        },
        "counts": {
            "tasks_total": int(tasks_total or 0),
            "tasks_active": int(tasks_active or 0),
            "tasks_blocked": int(tasks_blocked or 0),
            "decisions": int(decisions_count or 0),
            "open_questions": int(open_questions_count or 0),
            "documents": int(documents_count or 0),
        },
    }


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(
    organization_id: str,
    project_id: str,
    payload: TaskCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    _verify_org_user_reference(db, organization_id, payload.assignee_user_id)

    task = Task(
        organization_id=organization_id,
        project_id=project_id,
        title=payload.title.strip(),
        description=payload.description,
        status=payload.status.value,
        priority=payload.priority,
        assignee_user_id=payload.assignee_user_id,
        creator_user_id=current_user.id,
        due_date=payload.due_date,
    )
    db.add(task)
    db.flush()

    db.add(
        TaskHistory(
            organization_id=organization_id,
            project_id=project_id,
            task_id=task.id,
            actor_user_id=current_user.id,
            field_name="created",
            old_value=None,
            new_value=task.status,
        )
    )
    db.add(
        SourceRecordModel(
            organization_id=organization_id,
            project_id=project_id,
            source_type="task",
            title=f"Task: {task.title}",
            content=f"Task '{task.title}' (status={task.status}, priority={task.priority}): {task.description}",
            version="1.0",
            origin="observed_in_record",
            external_ref=task.id,
        )
    )
    if task.assignee_user_id and task.assignee_user_id != current_user.id:
        create_notification(
            db,
            organization_id,
            task.assignee_user_id,
            "task_assigned",
            "task",
            task.id,
            f"Task assigned: {task.title}",
            project_id=project_id,
        )
    return TaskOut(
        id=task.id,
        organization_id=task.organization_id,
        project_id=task.project_id,
        title=task.title,
        description=task.description,
        status=task.status,
        priority=task.priority,
        assignee_user_id=task.assignee_user_id,
        creator_user_id=task.creator_user_id,
        due_date=task.due_date,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(
    organization_id: str,
    project_id: str,
    status_filter: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    stmt = select(Task).where(Task.organization_id == organization_id, Task.project_id == project_id)
    if status_filter:
        stmt = stmt.where(Task.status == status_filter)
    tasks = db.scalars(stmt.order_by(Task.created_at.desc()).limit(limit).offset(offset)).all()
    return [
        TaskOut(
            id=t.id,
            organization_id=t.organization_id,
            project_id=t.project_id,
            title=t.title,
            description=t.description,
            status=t.status,
            priority=t.priority,
            assignee_user_id=t.assignee_user_id,
            creator_user_id=t.creator_user_id,
            due_date=t.due_date,
            created_at=t.created_at,
            updated_at=t.updated_at,
        )
        for t in tasks
    ]


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(
    organization_id: str,
    project_id: str,
    task_id: str,
    payload: TaskUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    task = get_scoped_or_404(db, Task, task_id, organization_id, project_id, "Task not found.")
    updates = payload.model_dump(exclude_unset=True)
    if "assignee_user_id" in updates:
        _verify_org_user_reference(db, organization_id, updates["assignee_user_id"])
    for field, new_val in updates.items():
        if field == "status" and new_val is not None:
            new_val = new_val.value
        old_val = getattr(task, field)
        if old_val != new_val:
            setattr(task, field, new_val)
            db.add(
                TaskHistory(
                    organization_id=organization_id,
                    project_id=project_id,
                    task_id=task.id,
                    actor_user_id=current_user.id,
                    field_name=field,
                    old_value=str(old_val) if old_val is not None else None,
                    new_value=str(new_val) if new_val is not None else None,
                )
            )
    db.flush()
    return TaskOut(
        id=task.id,
        organization_id=task.organization_id,
        project_id=task.project_id,
        title=task.title,
        description=task.description,
        status=task.status,
        priority=task.priority,
        assignee_user_id=task.assignee_user_id,
        creator_user_id=task.creator_user_id,
        due_date=task.due_date,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


@router.get("/tasks/{task_id}/history", response_model=list[TaskHistoryOut])
def get_task_history(
    organization_id: str,
    project_id: str,
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TaskHistoryOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    get_scoped_or_404(db, Task, task_id, organization_id, project_id, "Task not found.")
    rows = db.scalars(
        select(TaskHistory)
        .where(
            TaskHistory.organization_id == organization_id,
            TaskHistory.project_id == project_id,
            TaskHistory.task_id == task_id,
        )
        .order_by(TaskHistory.created_at.asc())
    ).all()
    return [
        TaskHistoryOut(
            id=r.id,
            task_id=r.task_id,
            actor_user_id=r.actor_user_id,
            field_name=r.field_name,
            old_value=r.old_value,
            new_value=r.new_value,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/tasks/{task_id}/dependencies", status_code=201)
def add_task_dependency(
    organization_id: str,
    project_id: str,
    task_id: str,
    payload: TaskDependencyCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    if task_id == payload.depends_on_task_id:
        raise ConflictError("A task cannot depend on itself.")
    get_scoped_or_404(db, Task, task_id, organization_id, project_id, "Task not found.")
    get_scoped_or_404(
        db, Task, payload.depends_on_task_id, organization_id, project_id, "Dependency task not found."
    )
    dep = TaskDependency(
        organization_id=organization_id,
        project_id=project_id,
        task_id=task_id,
        depends_on_task_id=payload.depends_on_task_id,
    )
    db.add(dep)
    db.flush()
    return {"id": dep.id, "task_id": task_id, "depends_on_task_id": payload.depends_on_task_id}


@router.get("/tasks/{task_id}/dependencies")
def list_task_dependencies(
    organization_id: str,
    project_id: str,
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, str]]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    get_scoped_or_404(db, Task, task_id, organization_id, project_id, "Task not found.")
    deps = db.scalars(
        select(TaskDependency).where(
            TaskDependency.organization_id == organization_id,
            TaskDependency.project_id == project_id,
            TaskDependency.task_id == task_id,
        )
    ).all()
    if not deps:
        return []
    target_ids = {d.depends_on_task_id for d in deps}
    target_tasks = {
        t.id: t
        for t in db.scalars(
            select(Task).where(
                Task.organization_id == organization_id,
                Task.project_id == project_id,
                Task.id.in_(target_ids),
            )
        ).all()
    }
    return [
        {
            "id": d.id,
            "task_id": d.task_id,
            "depends_on_task_id": d.depends_on_task_id,
            "depends_on_title": target_tasks[d.depends_on_task_id].title
            if d.depends_on_task_id in target_tasks
            else d.depends_on_task_id,
            "depends_on_status": target_tasks[d.depends_on_task_id].status
            if d.depends_on_task_id in target_tasks
            else "unknown",
        }
        for d in deps
    ]


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(
    organization_id: str,
    project_id: str,
    payload: ConversationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    convo = Conversation(
        organization_id=organization_id,
        project_id=project_id,
        title=payload.title.strip(),
        visibility=payload.visibility,
        owner_user_id=current_user.id,
    )
    db.add(convo)
    db.flush()
    return ConversationOut(
        id=convo.id,
        organization_id=convo.organization_id,
        project_id=convo.project_id,
        title=convo.title,
        visibility=convo.visibility,
        owner_user_id=convo.owner_user_id,
        created_at=convo.created_at,
    )


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    rows = db.scalars(
        select(Conversation)
        .where(
            Conversation.organization_id == organization_id,
            Conversation.project_id == project_id,
        )
        .order_by(Conversation.created_at.desc())
    ).all()
    # Enforce privacy: private_ai threads belong strictly to owner_user_id.
    visible = [
        c
        for c in rows
        if c.visibility == "project_shared" or c.owner_user_id == current_user.id
    ]
    return [
        ConversationOut(
            id=c.id,
            organization_id=c.organization_id,
            project_id=c.project_id,
            title=c.title,
            visibility=c.visibility,
            owner_user_id=c.owner_user_id,
            created_at=c.created_at,
        )
        for c in visible
    ]


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(
    organization_id: str,
    project_id: str,
    conversation_id: str,
    include_superseded: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MessageOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility == "private_ai" and convo.owner_user_id != current_user.id:
        raise ForbiddenError("Private AI conversations are accessible only to their owner.")

    msgs = db.scalars(
        select(Message)
        .where(
            Message.organization_id == organization_id,
            Message.project_id == project_id,
            Message.conversation_id == conversation_id,
        )
        .order_by(Message.created_at.asc())
    ).all()
    from backend.app.ai.assistant.orchestrator import parse_message_assistant_metadata

    result_msgs: list[MessageOut] = []
    for m in msgs:
        meta = parse_message_assistant_metadata(m)
        if not include_superseded and meta.get("superseded") is True:
            continue
        result_msgs.append(
            MessageOut(
                id=m.id,
                conversation_id=m.conversation_id,
                author_user_id=m.author_user_id,
                role=m.role,
                content=m.content,
                citations=json.loads(m.citations_json or "[]"),
                uncertainty_note=m.uncertainty_note,
                shared_to_project=m.shared_to_project,
                uncertainty_classification=meta.get("uncertainty_classification"),
                uncertainty_label=meta.get("uncertainty_label"),
                abstained=bool(meta.get("abstained", False)),
                abstention_reason=meta.get("abstention_reason"),
                claims=list(meta.get("claims", [])),
                follow_up_questions=list(meta.get("follow_up_questions", [])),
                provider=meta.get("provider"),
                model=meta.get("model"),
                prompt_version=meta.get("prompt_version"),
                created_at=m.created_at,
            )
        )
    return result_msgs


@router.post("/conversations/{conversation_id}/messages", response_model=MessageOut, status_code=201)
def post_message(
    organization_id: str,
    project_id: str,
    conversation_id: str,
    payload: MessageCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility == "private_ai" and convo.owner_user_id != current_user.id:
        raise ForbiddenError("Cannot post to another member's private AI conversation.")

    msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=current_user.id,
        role="user",
        content=payload.content,
    )
    db.add(msg)
    db.flush()
    return MessageOut(
        id=msg.id,
        conversation_id=msg.conversation_id,
        author_user_id=msg.author_user_id,
        role=msg.role,
        content=msg.content,
        citations=[],
        uncertainty_note=None,
        shared_to_project=msg.shared_to_project,
        created_at=msg.created_at,
    )


def _document_to_out(d: Document, latest_job_id: str | None = None) -> DocumentOut:
    return DocumentOut(
        id=d.id,
        organization_id=d.organization_id,
        project_id=d.project_id,
        title=d.title,
        description=d.description,
        document_type=d.document_type,
        current_version=d.current_version,
        mime_type=d.mime_type,
        file_size=d.file_size,
        checksum=d.checksum,
        processing_status=d.processing_status,
        parse_status=d.parse_status,
        extraction_status=d.extraction_status,
        parser_name=d.parser_name,
        parser_version=d.parser_version,
        chunk_count=d.chunk_count,
        ingestion_error=d.ingestion_error,
        scan_status=d.scan_status,
        scan_engine=d.scan_engine,
        latest_job_id=latest_job_id,
        created_at=d.created_at,
    )


def _job_to_out(j: BackgroundJob) -> BackgroundJobOut:
    return BackgroundJobOut(
        id=j.id,
        organization_id=j.organization_id,
        project_id=j.project_id,
        job_type=j.job_type,
        status=j.status,
        attempt_count=j.attempt_count,
        max_attempts=j.max_attempts,
        idempotency_key=j.idempotency_key,
        error_category=j.error_category,
        safe_error_message=j.safe_error_message,
        started_at=j.started_at,
        completed_at=j.completed_at,
        created_at=j.created_at,
    )


@router.post("/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    organization_id: str,
    project_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    description: str = Form(default=""),
    document_type: str = Form(default="technical_doc"),
    existing_document_id: str | None = Form(default=None),
    allow_duplicate: bool = Form(default=False),
    auto_extract: bool = Form(default=False),
    run_async: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> DocumentOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    try:
        raw_bytes = await read_upload_bounded(file, settings.max_upload_bytes)
    finally:
        await file.close()
    _, ext, _, pre_checksum = validate_upload(
        filename=file.filename or "",
        content_type=file.content_type,
        data=raw_bytes,
        max_bytes=settings.max_upload_bytes,
        run_scanner=False,
    )
    scanner = build_malware_scanner(settings)
    # Run blocking ClamAV semaphore/socket scan off the asyncio event loop.
    scan_result = await anyio.to_thread.run_sync(run_malware_scan, scanner, raw_bytes, ext)
    storage = build_object_storage(settings)
    doc, version, source = upload_project_document(
        db=db,
        storage=storage,
        organization_id=organization_id,
        project_id=project_id,
        user_id=current_user.id,
        filename=file.filename or "",
        content_type=file.content_type,
        data=raw_bytes,
        title=title,
        description=description,
        document_type=document_type,
        existing_document_id=existing_document_id,
        max_bytes=settings.max_upload_bytes,
        pre_scanned_result=scan_result,
        pre_scanned_checksum=pre_checksum,
        allow_duplicate=allow_duplicate,
        run_async=run_async,
    )
    job = enqueue_tenant_job(
        db,
        organization_id,
        "ingest_document_version",
        {
            "actor_user_id": current_user.id,
            "document_id": doc.id,
            "version_number": version.version_number,
            "auto_extract": auto_extract,
            "force_reprocess": False,
        },
        project_id=project_id,
        idempotency_key=f"ingest:{doc.id}:v{version.version_number}:{version.checksum}",
    )
    if run_async:
        if auto_extract:
            doc.extraction_status = "queued"
            version.extraction_status = "queued"
        if (
            settings.inherit_env not in {"staging", "production"}
            and settings.auto_dispatch_ingestion_in_api
        ):
            background_tasks.add_task(
                process_single_job,
                request.app.state.session_factory,
                job.id,
                organization_id,
                settings=settings,
            )
    else:
        job.attempt_count = 1
        job.started_at = utc_now()
        if doc.parse_status == "failed":
            job.status = "failed"
            job.error_category = "DocumentParseError"
            job.safe_error_message = doc.ingestion_error or "Document parsing failed."
            job.completed_at = utc_now()
        else:
            if auto_extract and doc.parse_status == "parsed" and source is not None:
                await extract_claims_from_source(
                    db=db,
                    provider=build_ai_provider(settings),
                    organization_id=organization_id,
                    project_id=project_id,
                    source_id=source.id,
                    actor_user_id=current_user.id,
                )
            job.status = "succeeded"
            job.completed_at = utc_now()

    return _document_to_out(doc, latest_job_id=job.id)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    docs = db.scalars(
        select(Document)
        .where(Document.organization_id == organization_id, Document.project_id == project_id)
        .order_by(Document.created_at.desc())
    ).all()
    return [_document_to_out(d) for d in docs]


@router.get("/documents/{document_id}/versions", response_model=list[DocumentVersionOut])
def get_document_versions(
    organization_id: str,
    project_id: str,
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DocumentVersionOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    versions = list_document_versions(db, organization_id, project_id, document_id)
    return [
        DocumentVersionOut(
            id=v.id,
            version_number=v.version_number,
            checksum=v.checksum,
            file_size=v.file_size,
            parse_status=v.parse_status,
            extraction_status=v.extraction_status,
            parser_name=v.parser_name,
            parser_version=v.parser_version,
            chunker_version=v.chunker_version,
            page_count=v.page_count,
            chunk_count=v.chunk_count,
            ingestion_error=v.ingestion_error,
            scan_status=v.scan_status,
            scan_engine=v.scan_engine,
            created_at=v.created_at,
        )
        for v in versions
    ]


@router.get("/documents/{document_id}/chunks", response_model=list[SourceChunkOut])
def get_document_chunks(
    organization_id: str,
    project_id: str,
    document_id: str,
    version_number: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SourceChunkOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    _, _, chunks = list_document_chunks(
        db,
        organization_id,
        project_id,
        document_id,
        version_number=version_number,
        limit=limit,
        offset=offset,
    )
    return [
        SourceChunkOut(
            id=ch.id,
            source_id=ch.source_id,
            document_id=ch.document_id,
            document_version_id=ch.document_version_id,
            chunk_index=ch.chunk_index,
            content=ch.content,
            content_checksum=ch.content_checksum,
            page_number=ch.page_number,
            section_title=ch.section_title,
            row_range=ch.row_range,
            start_char=ch.start_char,
            end_char=ch.end_char,
            token_estimate=ch.token_estimate,
            parser_version=ch.parser_version,
            chunker_version=ch.chunker_version,
            created_at=ch.created_at,
        )
        for ch in chunks
    ]


@router.post("/documents/{document_id}/reprocess", response_model=DocumentOut)
async def reprocess_document(
    organization_id: str,
    project_id: str,
    document_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    payload: DocumentReprocessRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> DocumentOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    req_body = payload or DocumentReprocessRequest()
    doc = get_scoped_or_404(
        db, Document, document_id, organization_id, project_id, "Document not found."
    )
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.organization_id == organization_id,
            DocumentVersion.project_id == project_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.version_number == doc.current_version,
        )
    )
    if version is None:
        raise NotFoundError("Current document version not found.")

    idem_suffix = f"reprocess:{utc_now().isoformat()}" if req_body.force else f"v{version.version_number}:{version.checksum}:ext{int(req_body.auto_extract)}"
    job = enqueue_tenant_job(
        db,
        organization_id,
        "ingest_document_version",
        {
            "actor_user_id": current_user.id,
            "document_id": doc.id,
            "version_number": version.version_number,
            "auto_extract": req_body.auto_extract,
            "force_reprocess": req_body.force,
        },
        project_id=project_id,
        idempotency_key=f"ingest:{doc.id}:{idem_suffix}"[:128],
    )
    if req_body.run_async:
        doc.processing_status = "queued_for_ingestion"
        if req_body.auto_extract:
            doc.extraction_status = "queued"
            version.extraction_status = "queued"
        if (
            settings.inherit_env not in {"staging", "production"}
            and settings.auto_dispatch_ingestion_in_api
        ):
            background_tasks.add_task(
                process_single_job,
                request.app.state.session_factory,
                job.id,
                organization_id,
                settings=settings,
            )
    else:
        storage = build_object_storage(settings)
        _, version, source, _ = ingest_stored_document_version(
            db,
            storage,
            organization_id,
            project_id,
            doc.id,
            version.version_number,
            actor_user_id=current_user.id,
            force_reprocess=req_body.force,
        )
        job.attempt_count = max(job.attempt_count, 1)
        job.started_at = job.started_at or utc_now()
        if version.parse_status == "failed":
            job.status = "failed"
            job.error_category = "DocumentParseError"
            job.safe_error_message = version.ingestion_error or "Document parsing failed."
        else:
            if req_body.auto_extract and version.parse_status == "parsed":
                await extract_claims_from_source(
                    db=db,
                    provider=build_ai_provider(settings),
                    organization_id=organization_id,
                    project_id=project_id,
                    source_id=source.id,
                    actor_user_id=current_user.id,
                )
            job.status = "succeeded"
        job.completed_at = utc_now()

    return _document_to_out(doc, latest_job_id=job.id)


@router.get("/jobs", response_model=list[BackgroundJobOut])
def list_project_jobs(
    organization_id: str,
    project_id: str,
    status_filter: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BackgroundJobOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    stmt = select(BackgroundJob).where(
        BackgroundJob.organization_id == organization_id,
        BackgroundJob.project_id == project_id,
    )
    if status_filter:
        stmt = stmt.where(BackgroundJob.status == status_filter)
    jobs = db.scalars(stmt.order_by(BackgroundJob.created_at.desc()).limit(limit).offset(offset)).all()
    return [_job_to_out(j) for j in jobs]


@router.post("/jobs/{job_id}/retry", response_model=BackgroundJobOut)
def retry_project_job(
    organization_id: str,
    project_id: str,
    job_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    run_immediately: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> BackgroundJobOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    existing = db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id,
            BackgroundJob.organization_id == organization_id,
            BackgroundJob.project_id == project_id,
        )
    )
    if existing is None:
        raise NotFoundError("Background job not found.")
    if existing.status not in {"failed", "cancelled"}:
        raise ConflictError(f"Only failed or cancelled jobs can be retried (current='{existing.status}').")
    retried = retry_tenant_job(db, organization_id, existing.id)
    assert retried is not None
    if (
        run_immediately
        or (
            settings.inherit_env not in {"staging", "production"}
            and settings.auto_dispatch_ingestion_in_api
        )
    ):
        background_tasks.add_task(
            process_single_job,
            request.app.state.session_factory,
            retried.id,
            organization_id,
            settings=settings,
        )
    return _job_to_out(retried)


@router.post("/jobs/{job_id}/cancel", response_model=BackgroundJobOut)
def cancel_project_job_endpoint(
    organization_id: str,
    project_id: str,
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BackgroundJobOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    existing = db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id,
            BackgroundJob.organization_id == organization_id,
            BackgroundJob.project_id == project_id,
        )
    )
    if existing is None:
        raise NotFoundError("Background job not found.")
    if existing.status not in {"queued", "retry_scheduled"}:
        raise ConflictError(f"Cannot cancel job with status '{existing.status}'.")
    cancelled = cancel_tenant_job(db, organization_id, existing.id)
    assert cancelled is not None
    return _job_to_out(cancelled)


@router.get("/documents/{document_id}/download-url", response_model=SignedDownloadOut)
def get_document_signed_download_url(
    organization_id: str,
    project_id: str,
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> SignedDownloadOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    storage = build_object_storage(settings)
    doc, signed_url, ttl = generate_document_download_url(
        db, storage, organization_id, project_id, document_id
    )
    return SignedDownloadOut(
        document_id=doc.id,
        version_number=doc.current_version,
        download_url=signed_url,
        expires_in_seconds=ttl,
    )


@router.get("/documents/{document_id}/download")
def download_document(
    organization_id: str,
    project_id: str,
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    storage = build_object_storage(settings)
    doc, data = download_project_document(db, storage, organization_id, project_id, document_id)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{doc.id}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/documents/{document_id}")
def delete_document(
    organization_id: str,
    project_id: str,
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    storage = build_object_storage(settings)
    return delete_project_document(
        db=db,
        storage=storage,
        organization_id=organization_id,
        project_id=project_id,
        user_id=current_user.id,
        document_id=document_id,
    )


@router.post("/decisions", response_model=DecisionOut, status_code=201)
def create_decision(
    organization_id: str,
    project_id: str,
    payload: DecisionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DecisionOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    decision = TechnicalDecision(
        organization_id=organization_id,
        project_id=project_id,
        title=payload.title.strip(),
        context=payload.context,
        problem=payload.problem,
        alternatives_json=json.dumps(payload.alternatives),
        chosen_solution=payload.chosen_solution,
        rationale=payload.rationale,
        consequences=payload.consequences,
        status=payload.status,
        author_user_id=current_user.id,
        supporting_source_ids_json=json.dumps(payload.supporting_source_ids),
    )
    db.add(decision)
    db.flush()
    db.add(
        SourceRecordModel(
            organization_id=organization_id,
            project_id=project_id,
            source_type="decision",
            title=f"Decision: {decision.title}",
            content=(
                f"Decision '{decision.title}' ({decision.status}): {decision.chosen_solution}. "
                f"Rationale: {decision.rationale}"
            ),
            version="1.0",
            origin="stated_by_member",
            external_ref=decision.id,
        )
    )
    return DecisionOut(
        id=decision.id,
        organization_id=decision.organization_id,
        project_id=decision.project_id,
        title=decision.title,
        context=decision.context,
        problem=decision.problem,
        alternatives=payload.alternatives,
        chosen_solution=decision.chosen_solution,
        rationale=decision.rationale,
        consequences=decision.consequences,
        status=decision.status,
        author_user_id=decision.author_user_id,
        supporting_source_ids=payload.supporting_source_ids,
        created_at=decision.created_at,
    )


@router.get("/decisions", response_model=list[DecisionOut])
def list_decisions(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DecisionOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    rows = db.scalars(
        select(TechnicalDecision)
        .where(
            TechnicalDecision.organization_id == organization_id,
            TechnicalDecision.project_id == project_id,
        )
        .order_by(TechnicalDecision.created_at.desc())
    ).all()
    return [
        DecisionOut(
            id=d.id,
            organization_id=d.organization_id,
            project_id=d.project_id,
            title=d.title,
            context=d.context,
            problem=d.problem,
            alternatives=json.loads(d.alternatives_json or "[]"),
            chosen_solution=d.chosen_solution,
            rationale=d.rationale,
            consequences=d.consequences,
            status=d.status,
            author_user_id=d.author_user_id,
            supporting_source_ids=json.loads(d.supporting_source_ids_json or "[]"),
            created_at=d.created_at,
        )
        for d in rows
    ]


@router.patch("/decisions/{decision_id}", response_model=DecisionOut)
def update_decision(
    organization_id: str,
    project_id: str,
    decision_id: str,
    payload: DecisionUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DecisionOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    decision = get_scoped_or_404(
        db, TechnicalDecision, decision_id, organization_id, project_id, "Decision not found."
    )
    updates = payload.model_dump(exclude_unset=True)
    changed_fields: list[str] = []
    for field, val in updates.items():
        cleaned = val.strip() if field == "title" and isinstance(val, str) else val
        if getattr(decision, field) != cleaned:
            setattr(decision, field, cleaned)
            changed_fields.append(field)

    if changed_fields:
        record_audit_log(
            db,
            organization_id,
            current_user.id,
            "decision.updated",
            "technical_decision",
            decision.id,
            project_id=project_id,
            metadata={"changed_fields": changed_fields, "status": decision.status},
        )
    return DecisionOut(
        id=decision.id,
        organization_id=decision.organization_id,
        project_id=decision.project_id,
        title=decision.title,
        context=decision.context,
        problem=decision.problem,
        alternatives=json.loads(decision.alternatives_json or "[]"),
        chosen_solution=decision.chosen_solution,
        rationale=decision.rationale,
        consequences=decision.consequences,
        status=decision.status,
        author_user_id=decision.author_user_id,
        supporting_source_ids=json.loads(decision.supporting_source_ids_json or "[]"),
        created_at=decision.created_at,
    )


@router.post("/questions", response_model=QuestionOut, status_code=201)
def create_open_question(
    organization_id: str,
    project_id: str,
    payload: QuestionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    _verify_org_user_reference(db, organization_id, payload.assigned_user_id)

    q = OpenQuestion(
        organization_id=organization_id,
        project_id=project_id,
        question=payload.question.strip(),
        description=payload.description,
        priority=payload.priority,
        assigned_user_id=payload.assigned_user_id,
        supporting_source_ids_json=json.dumps(payload.supporting_source_ids),
    )
    db.add(q)
    db.flush()
    return QuestionOut(
        id=q.id,
        organization_id=q.organization_id,
        project_id=q.project_id,
        question=q.question,
        description=q.description,
        status=q.status,
        priority=q.priority,
        assigned_user_id=q.assigned_user_id,
        resolution_summary=q.resolution_summary,
        supporting_source_ids=payload.supporting_source_ids,
        created_at=q.created_at,
    )


@router.get("/questions", response_model=list[QuestionOut])
def list_open_questions(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[QuestionOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    rows = db.scalars(
        select(OpenQuestion)
        .where(
            OpenQuestion.organization_id == organization_id,
            OpenQuestion.project_id == project_id,
        )
        .order_by(OpenQuestion.created_at.desc())
    ).all()
    return [
        QuestionOut(
            id=q.id,
            organization_id=q.organization_id,
            project_id=q.project_id,
            question=q.question,
            description=q.description,
            status=q.status,
            priority=q.priority,
            assigned_user_id=q.assigned_user_id,
            resolution_summary=q.resolution_summary,
            supporting_source_ids=json.loads(q.supporting_source_ids_json or "[]"),
            created_at=q.created_at,
        )
        for q in rows
    ]


@router.patch("/questions/{question_id}", response_model=QuestionOut)
def update_open_question(
    organization_id: str,
    project_id: str,
    question_id: str,
    payload: QuestionUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    q = get_scoped_or_404(
        db, OpenQuestion, question_id, organization_id, project_id, "Open question not found."
    )
    updates = payload.model_dump(exclude_unset=True)
    if "assigned_user_id" in updates:
        _verify_org_user_reference(db, organization_id, updates["assigned_user_id"])
    for field, val in updates.items():
        setattr(q, field, val)
    db.flush()
    return QuestionOut(
        id=q.id,
        organization_id=q.organization_id,
        project_id=q.project_id,
        question=q.question,
        description=q.description,
        status=q.status,
        priority=q.priority,
        assigned_user_id=q.assigned_user_id,
        resolution_summary=q.resolution_summary,
        supporting_source_ids=json.loads(q.supporting_source_ids_json or "[]"),
        created_at=q.created_at,
    )


@router.post("/code-map/components", status_code=201)
def create_code_component(
    organization_id: str,
    project_id: str,
    payload: CodeComponentCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    _verify_org_user_reference(db, organization_id, payload.owner_user_id)

    comp = CodeComponent(
        organization_id=organization_id,
        project_id=project_id,
        name=payload.name.strip(),
        component_type=payload.component_type,
        repo_path=payload.repo_path,
        description=payload.description,
        owner_user_id=payload.owner_user_id,
        source_ref="manual_registration",
    )
    db.add(comp)
    db.flush()
    return {
        "id": comp.id,
        "name": comp.name,
        "component_type": comp.component_type,
        "repo_path": comp.repo_path,
        "description": comp.description,
        "owner_user_id": comp.owner_user_id,
        "source_ref": comp.source_ref,
    }


@router.patch("/code-map/components/{component_id}")
def update_code_component(
    organization_id: str,
    project_id: str,
    component_id: str,
    payload: CodeComponentUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    comp = get_scoped_or_404(
        db, CodeComponent, component_id, organization_id, project_id, "Code component not found."
    )
    updates = payload.model_dump(exclude_unset=True)
    if "owner_user_id" in updates:
        _verify_org_user_reference(db, organization_id, updates["owner_user_id"])
    for field, val in updates.items():
        cleaned = val.strip() if field == "name" and isinstance(val, str) else val
        setattr(comp, field, cleaned)
    db.flush()
    return {
        "id": comp.id,
        "name": comp.name,
        "component_type": comp.component_type,
        "repo_path": comp.repo_path,
        "description": comp.description,
        "owner_user_id": comp.owner_user_id,
        "source_ref": comp.source_ref,
    }


@router.post("/code-map/relationships", status_code=201)
def create_code_relationship(
    organization_id: str,
    project_id: str,
    payload: CodeRelationshipCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    get_scoped_or_404(
        db, CodeComponent, payload.source_component_id, organization_id, project_id, "Source component not found."
    )
    get_scoped_or_404(
        db, CodeComponent, payload.target_component_id, organization_id, project_id, "Target component not found."
    )
    rel = CodeRelationship(
        organization_id=organization_id,
        project_id=project_id,
        source_component_id=payload.source_component_id,
        target_component_id=payload.target_component_id,
        relationship_type=payload.relationship_type,
        evidence_source_id=payload.evidence_source_id,
    )
    db.add(rel)
    db.flush()
    return {
        "id": rel.id,
        "source_component_id": rel.source_component_id,
        "target_component_id": rel.target_component_id,
        "relationship_type": rel.relationship_type,
        "evidence_source_id": rel.evidence_source_id,
    }


@router.get("/code-map")
def get_code_map(
    organization_id: str,
    project_id: str,
    q: str | None = None,
    component_type: str | None = None,
    verification_status: str | None = None,
    repository_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    components = db.scalars(
        select(CodeComponent).where(
            CodeComponent.organization_id == organization_id,
            CodeComponent.project_id == project_id,
        )
    ).all()
    relationships = db.scalars(
        select(CodeRelationship).where(
            CodeRelationship.organization_id == organization_id,
            CodeRelationship.project_id == project_id,
        )
    ).all()

    needle = q.strip().lower() if q and q.strip() else ""
    filtered_comps = []
    for c in components:
        if component_type and c.component_type != component_type:
            continue
        if verification_status and c.verification_status != verification_status:
            continue
        if repository_id and c.project_repository_id != repository_id:
            continue
        if needle and needle not in f"{c.name} {c.repo_path} {c.description} {c.component_type}".lower():
            continue
        filtered_comps.append(c)

    visible_ids = {c.id for c in filtered_comps}
    filtered_rels = [
        r
        for r in relationships
        if (not (q or component_type or verification_status or repository_id))
        or (r.source_component_id in visible_ids and r.target_component_id in visible_ids)
    ]

    from backend.app.services.github_sync_service import get_project_knowledge_risk_signals

    risks = get_project_knowledge_risk_signals(
        db=db, organization_id=organization_id, project_id=project_id
    )
    return {
        "components": [
            {
                "id": c.id,
                "name": c.name,
                "component_type": c.component_type,
                "repo_path": c.repo_path,
                "description": c.description,
                "owner_user_id": c.owner_user_id,
                "source_ref": c.source_ref,
                "project_repository_id": c.project_repository_id,
                "evidence_source_id": c.evidence_source_id,
                "verification_status": c.verification_status,
                "last_synced_at": c.last_synced_at,
                "metadata": json.loads(c.metadata_json or "{}"),
            }
            for c in filtered_comps
        ],
        "relationships": [
            {
                "id": r.id,
                "source_component_id": r.source_component_id,
                "target_component_id": r.target_component_id,
                "relationship_type": r.relationship_type,
                "evidence_source_id": r.evidence_source_id,
                "project_repository_id": r.project_repository_id,
                "confidence": r.confidence,
                "verification_status": r.verification_status,
                "evidence_detail": r.evidence_detail,
            }
            for r in filtered_rels
        ],
        "knowledge_risks": risks,
        "limitations": [
            "Code Map relationships derive strictly from manual registration or bounded static AST/import & path checks over synced public repository files.",
            "No arbitrary repository code is executed; dynamic runtime call graphs require manual verification.",
        ],
    }


@router.post("/integrations/github", status_code=201)
def connect_public_github_repo(
    organization_id: str,
    project_id: str,
    payload: PublicGitHubConnectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)

    from backend.app.services.github_sync_service import connect_project_github_repository

    repo, conn = connect_project_github_repository(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        actor_user_id=current_user.id,
        repo_url=payload.repo_url,
        branch=payload.branch,
    )
    return {
        "id": conn.id,
        "repository_id": repo.id,
        "provider": conn.provider,
        "repo_url": conn.repo_url,
        "branch": conn.branch,
        "status": conn.status,
    }


@router.post("/integrations/github/{connection_id}/sync")
def sync_public_github_repo(
    organization_id: str,
    project_id: str,
    connection_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)

    conn = get_scoped_or_404(
        db,
        IntegrationConnection,
        connection_id,
        organization_id,
        project_id,
        "Integration connection not found.",
    )
    meta = fetch_public_github_metadata(conn.repo_url)
    conn.status = "synced"
    conn.branch = meta.default_branch
    db.add(
        SourceRecordModel(
            organization_id=organization_id,
            project_id=project_id,
            source_type="code_note",
            title=f"GitHub Repo Metadata: {meta.full_name}",
            content=f"Public repository {meta.repo_url} (branch={meta.default_branch}): {meta.description}",
            version="1.0",
            origin="imported_external",
            external_ref=conn.id,
        )
    )
    return meta.model_dump()
