# INHERIT Local Demo Environment & Evaluator Walkthrough

**Synthetic Organization:** `PulseBridge Demo Org` (`slug: pulsebridge-demo`)  
**Synthetic Project:** `PulseBridge Telemetry Gateway` (`slug: pulsebridge-gateway`)  
**Seed Script:** [seed_dev_db.py](file:///D:/Projects/INHERIT/scripts/seed_dev_db.py)

---

## 1. Synthetic Demo Identities (`DevJwtAuthProvider`)

> [!WARNING]
> All demo accounts exist solely for local `INHERIT_ENV=development` testing and use `DevJwtAuthProvider`. Dev login is disabled automatically in `staging` and `production`.

| Persona | Email | Display Name | Org Role | Project Role | Purpose in Demo |
| --- | --- | --- | --- | --- | --- |
| Project Lead | `lead@inherit.local` | `Project Lead (Asha)` | `org_owner` | `project_owner` | Reviews corrections, approves/publishes handovers, grants/revokes incoming access |
| Departing Engineer | `departing@inherit.local` | `Departing Engineer (Rohan)` | `org_member` | `member` | Assigned active/blocked replay tasks, authored ADR-001 & Member Card, departing subject of Q4 draft handover |
| Incoming Engineer | `incoming@inherit.local` | `Incoming Engineer (Meera)` | `org_member` | `incoming_member` | Least-privilege incoming role: restricted from full project tabs until granted, reviews Onboarding package & acknowledges |

---

## 2. Starting and Seeding the Demo

From `D:\Projects\INHERIT`:

```powershell
# 1. Initialize or upgrade schema + seed idempotently
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts/seed_dev_db.py

# 2. Start Backend API (port 8000)
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
```

From `D:\Projects\INHERIT\frontend` (second terminal):
```powershell
npm run dev
```

Open `http://localhost:5173` in Chromium or your browser. To reset local state completely, stop the backend, remove `inherit_dev.db` and `local_storage/`, and re-run `alembic upgrade head` + `scripts/seed_dev_db.py`.

---

## 3. Guided 6-Minute Continuity Walkthrough

1. **Project Overview & Team Continuity (`lead@inherit.local`):**
   - Sign in as `lead@inherit.local`.
   - Select `PulseBridge Demo Org` -> `PulseBridge Telemetry Gateway`.
   - View counts, goals, shared continuity discussion thread (`Q4 Telemetry Handover Coordination`), and open **Team & Cards** -> click **Knowledge Card** next to `Departing Engineer (Rohan)` to inspect open work, owned components, and linked evidence sources.
2. **Tasks, Dependencies & Change History:**
   - Open **Tasks**, filter by `blocked` or view `Complete dead-letter replay deduplication`, click **Details & History** to see its dependency (`Verify downstream warehouse partition key contract`) and audit history entries.
3. **Documents, Knowledge Provenance & Contradiction Resolution:**
   - Open **Documents** to view/download `Architecture Overview` and `Dead-Letter Replay Runbook`.
   - Open **Knowledge** to see `source_verified`, `contradicted`, and `model_derived_not_source_verified` claims side by side.
   - Click **Inspect Evidence** on the contradicted timeout claim (`120 second timeout` vs `30 seconds`), review the linked source excerpts, and **Accept** or **Reject** the pending correction request without erasing historical evidence.
4. **Private AI Assistant Privacy Boundary:**
   - Open **AI Assistant**, ask `"How does PulseBridge validate device signatures and replay batches?"`, inspect clickable citations, and optionally click **Share to Project**. Sign in as `departing@inherit.local` to confirm `lead@inherit.local`'s private AI threads do not leak.
5. **Handover Approval & Scoped Grant (`lead@inherit.local`):**
   - Open **Handovers** -> **Review Versions** on `Q4 Telemetry Continuity Handover`.
   - Create a revised version with per-task dispositions (`continue_as_is` / `needs_rework` / `blocked` / `drop`), click **Approve Version**, select `Incoming Engineer (Meera)`, and click **Publish & Grant Access**.
6. **Least-Privilege Onboarding & Revocation (`incoming@inherit.local`):**
   - Sign in as `incoming@inherit.local`: notice the scoped `incoming_member` banner when viewing workspace tabs (403 enforcement on restricted resources).
   - Open **Onboarding**, inspect the published package, starter plan, and task dispositions, and click **Acknowledge Handover**.
   - Return to `lead@inherit.local`, revoke Meera's grant under **Handovers**, then sign back in as `incoming@inherit.local` to confirm onboarding access is revoked immediately.
