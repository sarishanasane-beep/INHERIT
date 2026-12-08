# ADR-005: Immutable Handover Versions and Separate Task Dispositions

- **Date:** 2026-12-09
- **Status:** Accepted
- **Context:** Spec Sections 19.4–19.9 require approvals to apply to one immutable snapshot and forbid conflating task completion status with handover instructions.
- **Selected Decision:** Store `Handover` parent metadata separately from `HandoverVersion` snapshots and `HandoverApproval` records bound to `handover_version_id`. Store `HandoverItem.disposition` (`continue_as_is`, `needs_rework`, `blocked`, `drop`) independently of `Task.status`. Support explicit `approved_without_departing_member` with mandatory reason and actor audit logging.
- **Consequences:** Historical approvals are never invalidated or silently altered by subsequent edits.
