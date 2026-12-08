"""Re-export all ORM models so Alembic and SQLAlchemy metadata discover them."""

from backend.app.models.collaboration import (
    Conversation,
    ConversationParticipant,
    Message,
    Task,
    TaskDependency,
    TaskHistory,
)
from backend.app.models.handover import (
    Handover,
    HandoverAccessGrant,
    HandoverAcknowledgement,
    HandoverApproval,
    HandoverItem,
    HandoverVersion,
)
from backend.app.models.knowledge import (
    CodeComponent,
    CodeRelationship,
    CorrectionRequest,
    Document,
    DocumentVersion,
    KnowledgeFact,
    MemberKnowledgeCard,
    OpenQuestion,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.operations import (
    AIUsageRecord,
    AuditLog,
    BackgroundJob,
    IntegrationConnection,
    Notification,
)
from backend.app.models.tenancy import (
    Organization,
    OrganizationMember,
    Project,
    ProjectMember,
    User,
)

__all__ = [
    "AIUsageRecord",
    "AuditLog",
    "BackgroundJob",
    "CodeComponent",
    "CodeRelationship",
    "Conversation",
    "ConversationParticipant",
    "CorrectionRequest",
    "Document",
    "DocumentVersion",
    "Handover",
    "HandoverAccessGrant",
    "HandoverAcknowledgement",
    "HandoverApproval",
    "HandoverItem",
    "HandoverVersion",
    "IntegrationConnection",
    "KnowledgeFact",
    "MemberKnowledgeCard",
    "Message",
    "Notification",
    "OpenQuestion",
    "Organization",
    "OrganizationMember",
    "Project",
    "ProjectMember",
    "SourceRecordModel",
    "Task",
    "TaskDependency",
    "TaskHistory",
    "TechnicalDecision",
    "User",
]
