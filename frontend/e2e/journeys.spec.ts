import { expect, test } from "@playwright/test";
import {
  apiDevLogin,
  BACKEND_URL,
  navBtn,
  seedIsolatedWorkspace,
  signInUi,
  signOutUi,
  uid,
} from "./helpers";

test.describe("INHERIT Core Continuity Journeys (A-F)", () => {
  test("Journey A: Organization and project creation with persistent settings update", async ({
    page,
    request,
  }) => {
    const suffix = uid("ja");
    const email = `lead-${suffix}@inherit.local`;
    await signInUi(page, email, `Lead ${suffix}`);

    // Create organization
    await page.getByPlaceholder(/organization name/i).fill(`Telemetry Org ${suffix}`);
    await page.getByPlaceholder(/slug \(e\.g\., acme-robotics\)/i).fill(`org-${suffix}`);
    await page.getByRole("button", { name: /create organization/i }).click();

    // Negative check: reject invalid uppercase slug on project creation
    await expect(page.getByPlaceholder(/project name/i)).toBeVisible();
    await page.getByPlaceholder(/project name/i).fill(`Gateway ${suffix}`);
    await page.getByPlaceholder(/slug \(lowercase-hyphen\)/i).fill(`INVALID SLUG!`);
    await page.getByRole("button", { name: /^create project$/i }).click();
    await expect(page.getByRole("alert")).toBeVisible();
    await page.getByRole("button", { name: /dismiss/i }).click();

    // Create valid project
    await page.getByPlaceholder(/slug \(lowercase-hyphen\)/i).fill(`proj-${suffix}`);
    await page.getByPlaceholder(/short description/i).fill("Continuous edge ingestion.");
    await page.getByRole("button", { name: /^create project$/i }).click();
    await expect(page.getByRole("heading", { name: `Gateway ${suffix}` })).toBeVisible();

    // Edit Project Settings and verify backend persistence after reload
    await page.getByRole("button", { name: /edit project settings/i }).click();
    await page.getByLabel(/edit project goals/i).fill("Zero silent telemetry drops.");
    await page.getByLabel(/project status/i).selectOption("paused");
    await page.getByRole("button", { name: /save project settings/i }).click();
    await expect(page.getByText(/zero silent telemetry drops/i)).toBeVisible();

    await page.reload();
    await expect(page.getByText(/zero silent telemetry drops/i)).toBeVisible();
    await expect(page.getByText(/^paused$/i)).toBeVisible();

    // Verify backend state via API
    const loginResp = await request.post(`${BACKEND_URL}/auth/dev-login`, {
      data: { email, display_name: `Lead ${suffix}` },
    });
    const { access_token } = await loginResp.json();
    const orgs = await (
      await request.get(`${BACKEND_URL}/organizations`, {
        headers: { Authorization: `Bearer ${access_token}` },
      })
    ).json();
    expect(orgs.some((o: { slug: string }) => o.slug === `org-${suffix}`)).toBe(true);
  });

  test("Journey B: Team collaboration, member knowledge cards, tasks, dependencies & decisions", async ({
    page,
    request,
  }) => {
    const suffix = uid("jb");
    const ws = await seedIsolatedWorkspace(request, suffix);
    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);

    // Inspect member knowledge card
    await navBtn(page, /team & cards/i).click();
    const departingRow = page
      .locator("div")
      .filter({ hasText: ws.departingEmail })
      .getByRole("button", { name: /knowledge card/i })
      .first();
    await departingRow.click();
    await expect(page.getByText(/evidence sources linked/i)).toBeVisible();

    // Tasks creation, dependency linking, status update, and reload persistence
    await navBtn(page, /^tasks$/i).click();
    await page.getByPlaceholder(/new task title/i).fill(`Schema Freeze ${suffix}`);
    await page.getByRole("button", { name: /add task/i }).click();
    await expect(page.getByText(`Schema Freeze ${suffix}`)).toBeVisible();

    await page.getByPlaceholder(/new task title/i).fill(`DLQ Dedup ${suffix}`);
    await page.getByLabel(/new task priority/i).selectOption("urgent");
    await page.getByRole("button", { name: /add task/i }).click();
    await expect(page.getByText(`DLQ Dedup ${suffix}`)).toBeVisible();

    await page.getByLabel(`Status for DLQ Dedup ${suffix}`).selectOption("blocked");
    const detailsBtn = page
      .locator("div")
      .filter({ hasText: `DLQ Dedup ${suffix}` })
      .getByRole("button", { name: /details & history/i })
      .first();
    await detailsBtn.click();
    await page.getByLabel(/depends on task/i).selectOption({ label: `Schema Freeze ${suffix}` });
    await page.getByRole("button", { name: /^link$/i }).click();
    await expect(page.getByText(`Schema Freeze ${suffix}`).first()).toBeVisible();

    // Record technical decision
    await navBtn(page, /^decisions$/i).click();
    await page.getByPlaceholder(/decision title/i).fill(`ADR ${suffix}`);
    await page.getByPlaceholder(/problem statement/i).fill("Out-of-order frames fail upsert.");
    await page.getByPlaceholder(/chosen solution/i).fill("Deduplicate on (device_id, bucket).");
    await page.getByPlaceholder(/^rationale$/i).fill("Idempotent retries.");
    await page.getByRole("button", { name: /record decision/i }).click();
    await expect(page.getByText(`ADR ${suffix}`)).toBeVisible();

    // Reload and confirm persistence in Tasks
    await page.reload();
    await navBtn(page, /^tasks$/i).click();
    await expect(page.getByLabel(`Status for DLQ Dedup ${suffix}`)).toHaveValue("blocked");
  });

  test("Journey C: Document upload, versioning, authorized download, invalid type rejection & deletion", async ({
    page,
    request,
  }) => {
    const suffix = uid("jc");
    const ws = await seedIsolatedWorkspace(request, suffix);
    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /^documents$/i).click();

    // Failure assertion: unsupported executable extension rejected with HTTP 422 alert
    await page.getByLabel(/document file/i).setInputFiles({
      name: "payload.exe",
      mimeType: "application/octet-stream",
      buffer: Buffer.from("MZ-rejected"),
    });
    await page.getByRole("button", { name: /upload document/i }).click();
    await expect(page.getByRole("alert")).toBeVisible();
    await page.getByRole("button", { name: /dismiss/i }).click();

    // Upload v1 then v2 of Markdown document
    await page.getByPlaceholder(/document title/i).fill(`Runbook ${suffix}`);
    await page.getByLabel(/document file/i).setInputFiles({
      name: "runbook.md",
      mimeType: "text/markdown",
      buffer: Buffer.from("v1: Replay interval is 30 seconds."),
    });
    await page.getByRole("button", { name: /upload document/i }).click();
    await expect(page.getByRole("status")).toContainText(`Runbook ${suffix} (v1)`);

    await page
      .getByLabel(/update existing document/i)
      .selectOption({ label: `New version of: Runbook ${suffix} (v1)` });
    await page.getByLabel(/document file/i).setInputFiles({
      name: "runbook.md",
      mimeType: "text/markdown",
      buffer: Buffer.from("v2: Replay interval is 30 seconds with 500-event batch cap."),
    });
    await page.getByRole("button", { name: /upload document/i }).click();
    await expect(page.getByRole("status")).toContainText(`Runbook ${suffix} (v2)`);

    // Verify Versions drawer and authorized Blob download
    await page.getByRole("button", { name: /^versions$/i }).first().click();
    await expect(page.getByText("Version v2")).toBeVisible();
    await expect(page.getByText("Version v1")).toBeVisible();

    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: /^download$/i }).first().click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toContain(`Runbook ${suffix}-v2`);

    // Delete with explicit confirmation and assert gone across reload
    await page.getByRole("button", { name: /^delete$/i }).first().click();
    await page.getByRole("button", { name: /confirm delete/i }).click();
    await expect(page.getByRole("status")).toContainText(/document deleted/i);

    await page.reload();
    await navBtn(page, /^documents$/i).click();
    await expect(page.getByText(`Runbook ${suffix}`)).toHaveCount(0);
  });

  test("Journey D: Knowledge extraction, evidence provenance inspection, filtering & correction acceptance", async ({
    page,
    request,
  }) => {
    const suffix = uid("jd");
    const ws = await seedIsolatedWorkspace(request, suffix);

    // Seed source document via API
    const upload = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/documents`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        multipart: {
          title: `HMAC Architecture ${suffix}`,
          document_type: "overview",
          file: {
            name: "hmac.md",
            mimeType: "text/markdown",
            buffer: Buffer.from(
              "PulseBridge validates per-device HMAC-SHA256 signatures and rejects malformed payloads with HTTP 400."
            ),
          },
        },
      }
    );
    expect(upload.status()).toBe(201);

    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /^knowledge$/i).click();

    await page
      .locator("div")
      .filter({ hasText: `HMAC Architecture ${suffix} (v1)` })
      .getByRole("button", { name: /extract claims/i })
      .first()
      .click();
    await expect(page.getByRole("status")).toContainText(/extracted knowledge facts/i);

    // Filter check: filtering to contradicted yields empty state, verified shows claim
    await page.getByLabel(/filter by validation status/i).selectOption("contradicted");
    await expect(page.getByText(/no facts match the selected filters/i)).toBeVisible();
    await page.getByLabel(/filter by validation status/i).selectOption("");

    // Inspect Evidence panel & resolve Correction Request
    await page.getByRole("button", { name: /inspect evidence/i }).first().click();
    await expect(page.getByText(/linked source records/i)).toBeVisible();
    await expect(page.getByText(/rejects malformed payloads with HTTP 400/i).first()).toBeVisible();

    await page.getByPlaceholder(/reason for correction/i).fill("Clarify 5-minute clock skew window");
    await page
      .getByPlaceholder(/suggested accurate statement/i)
      .fill(
        "PulseBridge validates HMAC-SHA256 signatures with 5-minute skew tolerance and returns HTTP 400 on malformed payloads."
      );
    await page.getByRole("button", { name: /submit correction request/i }).click();
    await expect(page.getByRole("status")).toContainText(/correction request submitted/i);

    await page.getByRole("button", { name: /^accept$/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/correction request resolved/i);

    // Reload and confirm accepted claim persists
    await page.reload();
    await navBtn(page, /^knowledge$/i).click();
    await expect(page.getByText(/5-minute skew tolerance/i).first()).toBeVisible();
  });

  test("Journey E: AI assistant grounded citations, unanswerable abstention & sharing", async ({
    page,
    request,
  }) => {
    const suffix = uid("je");
    const ws = await seedIsolatedWorkspace(request, suffix);

    const upload = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/documents`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        multipart: {
          title: `Batch Contract ${suffix}`,
          document_type: "technical_doc",
          file: {
            name: "batch.md",
            mimeType: "text/markdown",
            buffer: Buffer.from(
              "Dead-letter replay worker flushes batches capped at 500 events with a 30 second timeout."
            ),
          },
        },
      }
    );
    expect(upload.status()).toBe(201);

    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /ai assistant/i).click();

    // Grounded question -> renders cited source + Share to Project
    await page.getByPlaceholder(/ask a question/i).fill("What batch size limit does replay worker use?");
    await page.getByRole("button", { name: /^send$/i }).click();
    await expect(page.getByText(new RegExp(`Batch Contract ${suffix}`, "i")).first()).toBeVisible();
    await page.getByRole("button", { name: /share to project/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/shared to project continuity feed/i);

    // Unanswerable question -> abstention behavior without fabricated entities
    await page.getByRole("button", { name: /new chat/i }).first().click();
    await page
      .getByPlaceholder(/ask a question/i)
      .fill("What is the Kubernetes root SSH password and CEO home phone number?");
    await page.getByRole("button", { name: /^send$/i }).click();
    await expect(page.getByText(/insufficient evidence|cannot find|no matching evidence/i).first()).toBeVisible();
  });

  test("Journey F: Handover lifecycle, versioning with dispositions, approval, onboarding & acknowledgement persistence", async ({
    page,
    request,
  }) => {
    const suffix = uid("jf");
    const ws = await seedIsolatedWorkspace(request, suffix);

    // Seed one task assigned to departing member
    const taskResp = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/tasks`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        data: {
          title: `Verify sink key ${suffix}`,
          priority: "high",
          assignee_user_id: ws.departingId,
        },
      }
    );
    expect(taskResp.status()).toBe(201);

    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /^handovers$/i).click();

    await page
      .getByLabel(/departing member/i)
      .selectOption({ label: `Departing: Departing ${suffix} (member)` });
    await page.getByPlaceholder(/new handover title/i).fill(`Q4 Handover ${suffix}`);
    await page.getByRole("button", { name: /create handover draft/i }).click();
    await expect(page.getByText(`Q4 Handover ${suffix}`)).toBeVisible();

    await page.getByRole("button", { name: /review versions/i }).first().click();

    // Negative check: override button stays disabled until rationale is entered
    await expect(
      page.getByRole("button", { name: /approve without departing member/i }).first()
    ).toBeDisabled();

    // Save v2 with explicit disposition
    await page
      .getByLabel(`Disposition for Verify sink key ${suffix}`)
      .selectOption("needs_rework");
    await page.getByPlaceholder(/change summary for new version/i).fill("Mark key check rework");
    await page.getByRole("button", { name: /save new version/i }).click();
    await expect(page.getByRole("status")).toContainText(/new handover version created/i);
    await expect(page.getByText(/disposition: needs rework/i).first()).toBeVisible();

    // Approve & grant to incoming member
    await page.getByRole("button", { name: /^approve version$/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/handover approval recorded/i);

    await page
      .getByLabel(/grant access to member for v2/i)
      .selectOption({ label: `Incoming ${suffix} (incoming_member)` });
    await page.getByRole("button", { name: /publish & grant access/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/access granted/i);

    // Incoming member signs in, reviews package, acknowledges, reloads & confirms persistence
    await signOutUi(page);
    await signInUi(page, ws.incomingEmail, `Incoming ${suffix}`);
    await navBtn(page, /^onboarding$/i).click();
    await expect(page.getByText(/incoming member onboarding package \(v2\)/i)).toBeVisible();
    await expect(page.getByText(/disposition: needs rework/i).first()).toBeVisible();

    await page.getByPlaceholder(/acknowledgement notes/i).fill("Reviewed sink contract.");
    await page.getByRole("button", { name: /acknowledge handover/i }).click();
    await expect(page.getByRole("status")).toContainText(/handover receipt acknowledged/i);

    await page.reload();
    await navBtn(page, /^onboarding$/i).click();
    await expect(page.getByText(/handover receipt status: acknowledged/i)).toBeVisible();
  });

  test("Journey G: Multi-format ingestion, chunk inspector, duplicate rejection & Knowledge human review persistence", async ({
    page,
    request,
  }) => {
    const suffix = uid("jg");
    const ws = await seedIsolatedWorkspace(request, suffix);

    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /^documents$/i).click();

    const csvPayload = Buffer.from("service,owner,sla_seconds\nIngestionWorker,Priya,15\n", "utf-8");

    // 1. Upload structured CSV with auto_extract enabled (default checked)
    await page.getByPlaceholder(/document title \(optional\)/i).fill(`Service Matrix ${suffix}`);
    await page.getByLabel(/document file/i).setInputFiles({
      name: `matrix-${suffix}.csv`,
      mimeType: "text/csv",
      buffer: csvPayload,
    });
    await page.getByRole("button", { name: /^upload document$/i }).click();
    await expect(page.getByRole("status")).toContainText(/parsed \(1 chunks\)/i);

    // 2. Inspect chunks -> proves row-range provenance persisted
    await page.getByRole("button", { name: /^inspect chunks$/i }).first().click();
    await expect(page.getByText(/Chunk #1/i)).toBeVisible();
    await expect(page.getByText(/rows 1-1/i)).toBeVisible();
    await expect(page.getByText(/IngestionWorker/i)).toBeVisible();

    // 3. Re-uploading identical bytes fails closed with duplicate rejection alert (HTTP 409)
    await page.getByLabel(/document file/i).setInputFiles({
      name: `matrix-dup-${suffix}.csv`,
      mimeType: "text/csv",
      buffer: csvPayload,
    });
    await page.getByRole("button", { name: /^upload document$/i }).click();
    await expect(page.getByRole("alert")).toContainText(/duplicate upload rejected/i);

    // 4. Switch to Knowledge tab -> inspect exact span match & confirm human review -> persists across reload
    await navBtn(page, /^knowledge$/i).click();
    await page.getByRole("button", { name: /^inspect evidence$/i }).first().click();
    await expect(page.getByText(/Exact span match at char/i)).toBeVisible();
    await page.getByRole("button", { name: /^confirm human review$/i }).click();
    await expect(page.getByRole("status")).toContainText(/review status updated/i);
    await expect(page.getByText(/human reviewed/i).first()).toBeVisible();

    await page.reload();
    await navBtn(page, /^knowledge$/i).click();
    await expect(page.getByText(/human reviewed/i).first()).toBeVisible();
  });

  test("Journey H: Project Intelligence Assistant citations, provenance drawer, abstention, reload persistence & private thread 403", async ({
    page,
    request,
  }) => {
    const suffix = uid("jh");
    const ws = await seedIsolatedWorkspace(request, suffix);

    // Seed grounded Markdown doc in workspace
    const up = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/documents`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        multipart: {
          title: `ZeroDrop Gateway ${suffix}`,
          document_type: "architecture_doc",
          file: {
            name: `gateway-${suffix}.md`,
            mimeType: "text/markdown",
            buffer: Buffer.from(
              "# Ingress Security\nZeroDrop gateway enforces Ed25519 signature headers on port 9443."
            ),
          },
        },
      }
    );
    expect(up.status()).toBe(201);

    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /ai assistant/i).click();

    // 1. Supported question -> grounded answer with valid citation + expandable provenance
    const textarea = page.getByPlaceholder(/ask a question/i);
    await textarea.fill("How does ZeroDrop gateway enforce headers on port 9443?");
    await page.getByRole("button", { name: /^send$/i }).click();

    await expect(page.getByText(/supported by project evidence/i).first()).toBeVisible();
    const citeChip = page.getByRole("button", { name: new RegExp(`ZeroDrop Gateway ${suffix}`, "i") }).first();
    await expect(citeChip).toBeVisible();
    await citeChip.click();
    await expect(page.getByText(/verified excerpt/i)).toBeVisible();
    await expect(page.getByText(/Ed25519 signature headers/i).first()).toBeVisible();

    // 2. Unsupported question -> explicit abstention
    await textarea.fill("What is the secret submarine nuclear sonar passcode?");
    await page.getByRole("button", { name: /^send$/i }).click();
    await expect(page.getByText(/insufficient evidence/i).first()).toBeVisible();

    // Capture created private conversation ID before reload
    const convosResp = await request.get(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/assistant/conversations`,
      { headers: { Authorization: `Bearer ${ws.leadToken}` } }
    );
    expect(convosResp.status()).toBe(200);
    const convos = await convosResp.json();
    expect(convos.length).toBeGreaterThanOrEqual(1);
    const convoId = convos[0].id as string;

    // 3. Reload page -> return to AI Assistant -> restored conversation + messages + citations persist
    await page.reload();
    await navBtn(page, /ai assistant/i).click();
    await expect(page.getByText(/Ed25519 signature headers/i).first()).toBeVisible();
    await expect(page.getByRole("button", { name: new RegExp(`ZeroDrop Gateway ${suffix}`, "i") }).first()).toBeVisible();

    // 4. Unauthorized second member (departing member in same project) receives 403 on private thread & citation lookup
    const departingAuth = await apiDevLogin(request, ws.departingEmail, `Departing ${suffix}`);
    const msgPrivResp = await request.get(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/conversations/${convoId}/messages`,
      { headers: { Authorization: `Bearer ${departingAuth.token}` } }
    );
    expect(msgPrivResp.status()).toBe(403);

    const citPrivResp = await request.get(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/assistant/conversations/${convoId}/citations/nonexistent-or-private`,
      { headers: { Authorization: `Bearer ${departingAuth.token}` } }
    );
    expect(citPrivResp.status()).toBe(403);
  });

  test("Journey I: Public GitHub repo connect, sync, commit/file inspection, link confirmation, Code Map & Assistant citation", async ({
    page,
    request,
  }) => {
    const suffix = uid("ji");
    const ws = await seedIsolatedWorkspace(request, suffix);

    // Seed a target task to link with incoming GitHub activity
    const tResp = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/tasks`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        data: { title: `OIDC Token Rotation ${suffix}`, description: "Track auth_oidc.py rotation" },
      }
    );
    expect(tResp.status()).toBe(201);

    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /github & changes/i).click();

    // 1. Connect public GitHub repository
    await page.getByLabel(/github repository url/i).fill("https://github.com/octocat-org/telemetry-core");
    await page.getByRole("button", { name: /connect repository/i }).click();
    await expect(page.getByText("octocat-org/telemetry-core")).toBeVisible();

    // 2. Trigger synchronization (uses offline E2E MockTransport fixture in test env)
    await page.getByRole("button", { name: /sync now/i }).click();
    await expect(page.getByText(/Harden OIDC gateway token rotation/i)).toBeVisible();

    // 3. Inspect commit & changed files
    await page.getByRole("button", { name: /Harden OIDC gateway token rotation/i }).first().click();
    await expect(page.getByText("backend/app/security/auth_oidc.py", { exact: true })).toBeVisible();
    await expect(page.getByText("backend/migrations/versions/20261210_0009_oidc_rotation.py", { exact: true })).toBeVisible();

    // 4. Confirm or suggest & confirm a relationship to the task
    const confirmBtn = page.getByRole("button", { name: /confirm link/i }).first();
    if ((await confirmBtn.count()) === 0) {
      await page.getByLabel("Knowledge link target").selectOption({ label: `OIDC Token Rotation ${suffix} [to_do]` });
      await page.getByRole("button", { name: /suggest link/i }).click();
      await page.getByRole("button", { name: /confirm link/i }).first().click();
    } else {
      await confirmBtn.click();
    }
    await expect(page.getByText(/^confirmed$/i).first()).toBeVisible();

    // 5. Inspect auto-generated Code Map node
    await navBtn(page, /code map/i).click();
    await expect(page.getByText("backend/app/security/auth_oidc.py").first()).toBeVisible();

    // 6. Ask AI Assistant what changed & verify GitHub contribution citation
    await navBtn(page, /ai assistant/i).click();
    await page.getByPlaceholder(/ask a question/i).fill("What changed in auth_oidc and migration 0009 recently?");
    await page.getByRole("button", { name: /^send$/i }).click();
    await expect(page.getByRole("button", { name: /\[github_/i }).first()).toBeVisible();
  });

  test("Journey J: Complete Member Handover and Incoming Onboarding", async ({
    page,
    request,
  }) => {
    const suffix = uid("jj");
    const ws = await seedIsolatedWorkspace(request, suffix);

    // Seed project task (assigned to departing dev), decision, and source evidence
    const tResp = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/tasks`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        data: {
          title: `Ed25519 Token Rotation ${suffix}`,
          description: "Rotate signing keys every 24h in staging first.",
          assignee_user_id: ws.departingId,
        },
      }
    );
    expect(tResp.status()).toBe(201);
    const taskObj = await tResp.json();

    const dResp = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/decisions`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        data: {
          title: `Adopt Ed25519 Tokens ${suffix}`,
          context: "Token signing",
          problem: "RSA size overhead",
          chosen_solution: "Ed25519 signatures",
          rationale: "Compact keys and deterministic verification across gateway nodes.",
          status: "accepted",
        },
      }
    );
    expect(dResp.status()).toBe(201);

    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);

    // Step 2-4: Inspect departing member's Knowledge Card & initiate handover
    await navBtn(page, /team & cards/i).click();
    const depCardBtn = page
      .locator("div")
      .filter({ hasText: ws.departingEmail })
      .getByRole("button", { name: /knowledge card/i })
      .first();
    await depCardBtn.click();
    await expect(page.getByText(/Knowledge Coverage Overview/i)).toBeVisible();
    await page.getByRole("button", { name: /initiate handover/i }).click();

    // Step 5: Initiate handover draft & verify structured evidence-backed sections
    await page.getByLabel(/handover reason/i).selectOption("ownership_transfer");
    await page.getByPlaceholder(/new handover title/i).fill(`Security Lead Handover ${suffix}`);
    await page.getByRole("button", { name: /create handover draft/i }).click();
    await expect(page.getByText(`Security Lead Handover ${suffix}`)).toBeVisible();
    await page.getByRole("button", { name: /review versions/i }).click();
    await expect(page.getByRole("button", { name: /1-2 context & responsibilities/i })).toBeVisible();

    // Step 6-8: Review, correct with task disposition + next action, submit for review & approve v2
    await page.getByLabel(`Disposition for Ed25519 Token Rotation ${suffix}`).selectOption("needs_rework");
    await page.getByLabel(`Next action for Ed25519 Token Rotation ${suffix}`).fill("Rotate staging key alias before prod deploy.");
    await page.getByPlaceholder(/add correction \/ clarification note/i).fill("Staging rotation must run first.");
    await page.getByPlaceholder(/change summary for new version/i).fill("Added rework disposition and rotation next step.");
    await page.getByRole("button", { name: /save new version/i }).click();
    await expect(page.getByText(/v2 — Added rework disposition/i)).toBeVisible();

    await page.getByRole("button", { name: /submit for review/i }).click();
    await expect(page.getByRole("status")).toHaveText(/submitted for review/i);

    await page.getByRole("button", { name: /approve version/i }).first().click();
    await expect(page.getByText(/approved/i).first()).toBeVisible();

    // Step 9-10: Explicitly transfer task ownership & grant scoped temporary access to incoming member
    await page.getByLabel(/transfer task for v2/i).selectOption(taskObj.id);
    await page.getByLabel(/confirm new task owner for v2/i).selectOption(ws.incomingId);
    await page.getByRole("button", { name: /confirm & transfer task ownership/i }).click();
    await expect(page.getByRole("status")).toHaveText(/task ownership transfer confirmed/i);

    await page.getByLabel(/grant access to member for v2/i).selectOption(ws.incomingId);
    await page.getByRole("button", { name: /publish & grant access/i }).click();
    await expect(page.getByText(/Handover Access Grants/i)).toBeVisible();

    // Step 11-15: Sign in as incoming member -> inspect Onboarding, Day 1/Week 1, ask scoped Q&A + citation, verify access boundary & unauthorized denial
    await signOutUi(page);
    await signInUi(page, ws.incomingEmail, `Incoming ${suffix}`);
    await navBtn(page, /^onboarding$/i).click();

    await expect(page.getByText(/Day 1 Onboarding Plan/i)).toBeVisible();
    await expect(page.getByText(/Week 1 Prioritized Plan/i)).toBeVisible();
    await expect(page.getByText(/Temporary scoped access expires/i)).toBeVisible();

    await page.getByLabel(/ask a handover question/i).fill("Why did we adopt Ed25519 tokens?");
    await page.getByRole("button", { name: /ask handover q&a/i }).click();
    await expect(page.getByText(/not a live response from the departing member/i)).toBeVisible();
    await expect(page.getByRole("button", { name: /\[decision\]/i }).first()).toBeVisible();
    await page.getByRole("button", { name: /\[decision\]/i }).first().click();
    await expect(page.getByText(/Inspecting Source:/i)).toBeVisible();

    // Incoming member acknowledges handover and remains denied from unrestricted project tasks
    await page.getByPlaceholder(/acknowledgement notes/i).fill("Reviewed Day 1 and Week 1 plans.");
    await page.getByRole("button", { name: /acknowledge handover/i }).click();
    await expect(page.getByText(/Handover receipt status: Acknowledged/i)).toBeVisible();

    const deniedTasks = await request.get(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/tasks`,
      { headers: { Authorization: `Bearer ${ws.incomingToken}` } }
    );
    expect(deniedTasks.status()).toBe(403);

    // Step 15: Outside user from another org cannot access this handover
    const outsider = await apiDevLogin(request, `out-${suffix}@other.local`, "Outsider");
    const hoResp = await request.get(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/handovers`,
      { headers: { Authorization: `Bearer ${outsider.token}` } }
    );
    expect([403, 404]).toContain(hoResp.status());
  });
});
