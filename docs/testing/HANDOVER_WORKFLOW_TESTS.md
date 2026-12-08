# INHERIT — Handover Workflow Verification Report (Workstream J)

## Verified Lifecycle Coverage
Tested in `test_full_mvp_knowledge_and_handover_journey`, `test_handover_stale_version_duplicate_approval_and_expiry`, and `test_phase0_validation.py`:

| Scenario | Expected Behavior | Test Result |
|---|---|---|
| Task dispositions (`continue_as_is`, `needs_rework`, `blocked`, `drop`) | Accepted; `"completed"` rejected (`422`) | **PASSED** |
| Material revision creates new `HandoverVersion` (v2) | v1 marked `superseded`; old approvals do not transfer | **PASSED** |
| Approval of superseded/stale version (v1) | Rejected (`409 Conflict`) | **PASSED** |
| Dual approval (`departing_member` -> `project_owner`) | Transitions to `approved`, `is_immutable=True` | **PASSED** |
| Duplicate approval on same version | Rejected (`409 Conflict`) | **PASSED** |
| Unavailable departing member (`approved_without_departing_member`) | Fails (`422`) without reason; succeeds (`201`) with reason | **PASSED** |
| Cross-handover version/grant ID mismatch | Rejected (`422` / `404`) | **PASSED** |
| Draft access by `incoming_member` before publish/grant | Rejected (`403 Forbidden`) | **PASSED** |
| Published onboarding + acknowledgement | `200` onboarding bundle + `201` acknowledgement | **PASSED** |
| Expired or revoked `HandoverAccessGrant` | Immediately blocked (`403 Forbidden`) | **PASSED** |
