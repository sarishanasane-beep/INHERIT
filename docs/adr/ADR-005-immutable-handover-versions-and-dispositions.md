# ADR-005: Immutable Handover Versions and Separate Task Dispositions

- **Date:** 2026-12-09
- **Status:** Accepted
- **Context:** Spec Sections 19.4–19.9 require approvals to apply to one immutable snapshot and forbid conflating task completion status with handover instructions.
- **Selected Decision:** Store `Handover` parent metadata separately from `HandoverVersion` snapshots and `HandoverApproval` records bound to `handover_version_id`. Store `HandoverItem.disposition` (`continue_as_is`, `needs_rework`, `blocked`, `drop`) independently of `Task.status`, and require an explicit human-confirmed transfer action (`/transfer-ownership`) before updating `Task.assignee_user_id`. Keep onboarding plan adjustments (`onboarding_adjustments_json`) outside immutable version snapshots and strictly isolate `HandoverAccessGrant` scopes with `expires_at` / `revoked_at` checks. Support explicit `approved_without_departing_member` with mandatory reason, actor audit logging, and clear UI disclosure.
- **Consequences:** Historical approvals are never invalidated or silently altered by subsequent edits.
