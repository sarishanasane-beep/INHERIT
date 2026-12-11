import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { StatusBadge } from "./components/StatusBadge";
import { sanitizeHtml } from "./lib/sanitize";

function mockJsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    })
  );
}

describe("INHERIT Frontend", () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it("renders LoginPage when unauthenticated and blocks workspace access", () => {
    render(<App />);
    expect(screen.getByText("INHERIT")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
    expect(screen.queryByLabelText("Organization")).not.toBeInTheDocument();
  });

  it("distinguishes AI interpretations and dispositions visually", () => {
    render(
      <div>
        <StatusBadge value="ai_generated_interpretation" kind="origin" />
        <StatusBadge value="needs_rework" kind="disposition" />
      </div>
    );
    expect(
      screen.getByText(/origin: ai generated interpretation/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/disposition: needs rework/i)).toBeInTheDocument();
  });

  it("sanitizes script tags and unsafe attributes", () => {
    const clean = sanitizeHtml('<p>Safe</p><script>alert("xss")</script>');
    expect(clean).toBe("<p>Safe</p>");
  });

  it("exercises workspace org/project, task creation/edit, assistant citations, handover review, and 403 error display", async () => {
    sessionStorage.setItem("inherit_dev_token", "tok-123");
    sessionStorage.setItem(
      "inherit_dev_user",
      JSON.stringify({ id: "u-1", email: "lead@inherit.local", display_name: "Lead" })
    );

    const tasksState = [
      {
        id: "t-1",
        organization_id: "org-1",
        project_id: "proj-1",
        title: "Initial task",
        description: "",
        status: "in_progress",
        priority: "high",
        assignee_user_id: null,
        creator_user_id: "u-1",
        created_at: "2026-12-09T00:00:00Z",
        updated_at: "2026-12-09T00:00:00Z",
      },
    ];

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/organizations")) {
        return mockJsonResponse([
          { id: "org-1", name: "Acme Eng", slug: "acme-eng", owner_user_id: "u-1", ai_daily_token_limit: 100000, role: "org_owner" },
        ]);
      }
      if (url.endsWith("/organizations/org-1/projects")) {
        return mockJsonResponse([
          { id: "proj-1", organization_id: "org-1", name: "Gateway", slug: "gateway", description: "Core", goals: "", tech_stack: "", status: "active", repository_url: null, role: "project_owner" },
        ]);
      }
      if (url.endsWith("/notifications")) {
        return mockJsonResponse([]);
      }
      if (url.endsWith("/overview")) {
        return mockJsonResponse({
          project: { name: "Gateway", description: "Core", tech_stack: "FastAPI", your_role: "project_owner" },
          counts: { tasks_total: tasksState.length },
        });
      }
      if (url.endsWith("/tasks") && (!init?.method || init.method === "GET")) {
        return mockJsonResponse(tasksState);
      }
      if (url.endsWith("/tasks") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        const created = {
          ...tasksState[0],
          id: "t-2",
          title: body.title,
          status: "to_do",
        };
        tasksState.push(created);
        return mockJsonResponse(created, 201);
      }
      if (url.endsWith("/tasks/t-1") && init?.method === "PATCH") {
        tasksState[0].status = "blocked";
        return mockJsonResponse(tasksState[0]);
      }
      if (url.endsWith("/assistant/ask") && init?.method === "POST") {
        return mockJsonResponse(
          {
            message_id: "m-1",
            answer: "Grounded summary from permitted sources (src-1): HMAC verified.",
            uncertainty_note: "Verify cited sources.",
            citations: [{ record_id: "src-1", record_type: "source", title: "Architecture Doc" }],
          },
          201
        );
      }
      if (url.endsWith("/handovers") && (!init?.method || init.method === "GET")) {
        return mockJsonResponse([
          {
            id: "ho-1",
            title: "Lead Transition",
            departing_user_id: "u-1",
            status: "draft",
            current_version_number: 1,
            created_at: "2026-12-09T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/handovers/ho-1/versions")) {
        return mockJsonResponse([
          {
            id: "hv-1",
            version_number: 1,
            status: "draft",
            is_immutable: false,
            change_summary: "Initial draft",
            items: [{ id: "hi-1", task_id: "t-1", task_status_snapshot: "in_progress", disposition: "needs_rework" }],
            approvals: [],
          },
        ]);
      }
      if (url.endsWith("/handovers/ho-1/approve")) {
        return mockJsonResponse(
          { error: { code: "forbidden", message: "Insufficient permissions." } },
          403
        );
      }
      return mockJsonResponse([]);
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    // Overview loads real project
    expect(await screen.findByText("Gateway")).toBeInTheDocument();

    // Switch to Tasks tab, create task, update status
    fireEvent.click(screen.getByRole("button", { name: /^tasks$/i }));
    expect(await screen.findByText("Initial task")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/new task title/i), {
      target: { value: "Verify RLS" },
    });
    fireEvent.click(screen.getByRole("button", { name: /add task/i }));
    await waitFor(() => expect(screen.getByText("Verify RLS")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Status for Initial task"), {
      target: { value: "blocked" },
    });
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/tasks/t-1"),
        expect.objectContaining({ method: "PATCH" })
      )
    );

    // Switch to AI Assistant tab and ask question -> verify citations render
    fireEvent.click(screen.getByRole("button", { name: /ai assistant/i }));
    fireEvent.change(screen.getByPlaceholderText(/ask a question/i), {
      target: { value: "How does HMAC work?" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^ask$/i }));
    expect(await screen.findByText(/\[source\] Architecture Doc/i)).toBeInTheDocument();

    // Switch to Handovers tab, review versions, trigger 403 permission error
    fireEvent.click(screen.getByRole("button", { name: /handovers/i }));
    fireEvent.click(await screen.findByRole("button", { name: /review versions/i }));
    expect(await screen.findByText(/disposition: needs rework/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^approve version$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/insufficient permissions/i);
  });

  it("supports documents, knowledge evidence detail, team cards, and onboarding tabs", async () => {
    sessionStorage.setItem("inherit_dev_token", "tok-admin");
    sessionStorage.setItem(
      "inherit_dev_user",
      JSON.stringify({ id: "u-1", email: "lead@inherit.local", display_name: "Lead" })
    );

    let ackCalled = false;
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/organizations")) {
        return mockJsonResponse([
          { id: "org-1", name: "PulseBridge", slug: "pulsebridge", owner_user_id: "u-1", ai_daily_token_limit: 100000, role: "org_owner" },
        ]);
      }
      if (url.endsWith("/organizations/org-1/projects")) {
        return mockJsonResponse([
          { id: "proj-1", organization_id: "org-1", name: "Telemetry", slug: "telemetry", description: "Desc", goals: "Zero drops", tech_stack: "FastAPI", status: "active", repository_url: null, role: "project_owner" },
        ]);
      }
      if (url.endsWith("/documents") && (!init?.method || init.method === "GET")) {
        return mockJsonResponse([
          {
            id: "doc-1",
            organization_id: "org-1",
            project_id: "proj-1",
            title: "Replay Runbook",
            description: "",
            document_type: "technical_doc",
            current_version: 2,
            mime_type: "text/markdown",
            file_size: 128,
            checksum: "abc123",
            processing_status: "processed",
            created_at: "2026-12-09T00:00:00Z",
          },
        ]);
      }
      if (url.includes("/knowledge/facts?") || url.endsWith("/knowledge/facts")) {
        return mockJsonResponse([
          {
            id: "fact-1",
            record_kind: "extracted",
            claim_type: "system_behavior",
            claim_text: "Replay worker uses 30s batch timeout.",
            origin: "ai_extracted",
            validation_status: "source_verified",
            review_status: "verified_by_member",
            source_ids: ["src-1"],
            supporting_text: "batch timeout 30 seconds",
            semantic_support_assessed: true,
            superseded_by_id: null,
          },
        ]);
      }
      if (url.endsWith("/knowledge/facts/fact-1")) {
        return mockJsonResponse({
          id: "fact-1",
          record_kind: "extracted",
          claim_type: "system_behavior",
          claim_text: "Replay worker uses 30s batch timeout.",
          origin: "ai_extracted",
          validation_status: "source_verified",
          review_status: "verified_by_member",
          source_ids: ["src-1"],
          supporting_text: "batch timeout 30 seconds",
          semantic_support_assessed: true,
          superseded_by_id: null,
          sources: [
            {
              id: "src-1",
              source_type: "technical_doc",
              title: "Replay Runbook",
              version: "2",
              origin: "observed_in_record",
              processing_status: "ready",
              content: "Dead-letter replay worker uses batch timeout 30 seconds.",
            },
          ],
          corrections: [],
        });
      }
      if (url.endsWith("/handovers") && (!init?.method || init.method === "GET")) {
        return mockJsonResponse([
          { id: "ho-1", title: "Q4 Handover", departing_user_id: "u-2", status: "published", current_version_number: 1, created_at: "2026-12-09T00:00:00Z" },
        ]);
      }
      if (url.endsWith("/handovers/ho-1/onboarding")) {
        return mockJsonResponse({
          handover_id: "ho-1",
          title: "Q4 Handover",
          version_id: "hv-1",
          version_number: 1,
          content: { summary: "Check replay sink." },
          task_dispositions: [{ task_id: "t-1", task_status_snapshot: "in_progress", disposition: "needs_rework", rationale: "Verify key" }],
          starter_plan: [{ day: "Day 1", focus: "Review summary." }],
          acknowledged: ackCalled,
        });
      }
      if (url.endsWith("/handovers/ho-1/acknowledge")) {
        ackCalled = true;
        return mockJsonResponse({ id: "ack-1" }, 201);
      }
      return mockJsonResponse([]);
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    expect(await screen.findByText("Telemetry")).toBeInTheDocument();

    // Documents list
    fireEvent.click(screen.getByRole("button", { name: /^documents$/i }));
    expect(await screen.findByText("Replay Runbook")).toBeInTheDocument();

    // Knowledge fact detail
    fireEvent.click(screen.getByRole("button", { name: /^knowledge$/i }));
    expect(await screen.findByText(/replay worker uses 30s batch timeout/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /inspect evidence/i }));
    expect(await screen.findByText(/dead-letter replay worker uses batch timeout 30 seconds/i)).toBeInTheDocument();

    // Onboarding acknowledge
    fireEvent.click(screen.getByRole("button", { name: /^onboarding$/i }));
    expect(await screen.findByText(/incoming member onboarding package/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /acknowledge handover/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/acknowledged/i);
  });

  it("supports document chunk inspection, background job retry/cancel, and knowledge human review with span highlight", async () => {
    sessionStorage.setItem("inherit_dev_token", "tok-admin");
    sessionStorage.setItem(
      "inherit_dev_user",
      JSON.stringify({ id: "u-1", email: "lead@example.com", display_name: "Lead" })
    );

    let reviewStatus = "unreviewed";
    let validationStatus = "verified_against_source";
    let jobStatus = "failed";

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/organizations")) {
        return mockJsonResponse([
          { id: "org-1", name: "PulseBridge", slug: "pulsebridge", owner_user_id: "u-1", ai_daily_token_limit: 100000, role: "org_owner" },
        ]);
      }
      if (url.endsWith("/organizations/org-1/projects")) {
        return mockJsonResponse([
          { id: "proj-1", organization_id: "org-1", name: "Telemetry", slug: "telemetry", description: "Desc", goals: "Zero drops", tech_stack: "FastAPI", status: "active", repository_url: null, role: "project_owner" },
        ]);
      }
      if (url.endsWith("/documents") && (!init?.method || init.method === "GET")) {
        return mockJsonResponse([
          {
            id: "doc-1",
            organization_id: "org-1",
            project_id: "proj-1",
            title: "Runbook CSV",
            description: "",
            document_type: "technical_doc",
            current_version: 1,
            mime_type: "text/csv",
            file_size: 96,
            checksum: "chk-1",
            scan_status: "clean",
            processing_status: "parse_failed",
            parse_status: "failed",
            extraction_status: "failed",
            ingestion_error: "Uploaded PDF contains no extractable text layer.",
            chunk_count: 1,
            created_at: "2026-12-10T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/documents/doc-1/chunks")) {
        return mockJsonResponse([
          {
            id: "chunk-1",
            chunk_index: 0,
            page_number: null,
            section_title: "Failover",
            row_range: "rows 1-1",
            start_char: 0,
            end_char: 46,
            token_estimate: 10,
            checksum: "ch-1",
            content: "Row 1: service=ReplayWorker | timeout=30s",
          },
        ]);
      }
      if (url.endsWith("/jobs")) {
        return mockJsonResponse([
          {
            id: "job-1",
            job_type: "ingest_document_version",
            status: jobStatus,
            attempt_count: 1,
            max_attempts: 3,
            error_category: jobStatus === "failed" ? "DocumentParseError" : null,
            safe_error_message: jobStatus === "failed" ? "Temporary failure" : null,
            created_at: "2026-12-10T00:00:00Z",
          },
        ]);
      }
      if (url.includes("/jobs/job-1/retry")) {
        jobStatus = "queued";
        return mockJsonResponse({ id: "job-1", job_type: "ingest_document_version", status: jobStatus, attempt_count: 1, max_attempts: 3, created_at: "2026-12-10T00:00:00Z" });
      }
      if (url.includes("/jobs/job-1/cancel")) {
        jobStatus = "cancelled";
        return mockJsonResponse({ id: "job-1", job_type: "ingest_document_version", status: jobStatus, attempt_count: 1, max_attempts: 3, created_at: "2026-12-10T00:00:00Z" });
      }
      if (url.includes("/knowledge/facts?") || url.endsWith("/knowledge/facts")) {
        return mockJsonResponse([
          {
            id: "fact-1",
            record_kind: "extracted",
            claim_type: "parameter_change",
            claim_text: "Replay timeout is 30 seconds.",
            origin: "observed_in_record",
            validation_status: validationStatus,
            review_status: reviewStatus,
            source_ids: ["src-1"],
            supporting_text: "timeout 30 seconds",
            semantic_support_assessed: false,
            contradicts_fact_ids: [],
            superseded_by_id: null,
          },
        ]);
      }
      if (url.endsWith("/knowledge/facts/fact-1")) {
        return mockJsonResponse({
          id: "fact-1",
          record_kind: "extracted",
          claim_type: "parameter_change",
          claim_text: "Replay timeout is 30 seconds.",
          origin: "observed_in_record",
          validation_status: validationStatus,
          review_status: reviewStatus,
          source_ids: ["src-1"],
          supporting_text: "timeout 30 seconds",
          semantic_support_assessed: false,
          contradicts_fact_ids: [],
          superseded_by_id: null,
          sources: [
            {
              id: "src-1",
              source_type: "technical_doc",
              title: "Runbook CSV",
              version: "1",
              origin: "observed_in_record",
              processing_status: "ready",
              content: "Worker uses timeout 30 seconds for flush.",
            },
          ],
          corrections: [],
        });
      }
      if (url.endsWith("/knowledge/facts/fact-1/review")) {
        const body = JSON.parse(String(init?.body || "{}"));
        if (body.action === "confirm_human_reviewed") {
          reviewStatus = "human_reviewed";
        } else if (body.action === "mark_contradicted") {
          validationStatus = "contradicted";
        }
        return mockJsonResponse({
          id: "fact-1",
          record_kind: "extracted",
          claim_type: "parameter_change",
          claim_text: "Replay timeout is 30 seconds.",
          origin: "observed_in_record",
          validation_status: validationStatus,
          review_status: reviewStatus,
          source_ids: ["src-1"],
          supporting_text: "timeout 30 seconds",
          semantic_support_assessed: false,
          contradicts_fact_ids: [],
          superseded_by_id: null,
        });
      }
      return mockJsonResponse([]);
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    expect(await screen.findByText("Telemetry")).toBeInTheDocument();

    // Documents: inspect parse failure message, chunks, and retry/cancel job controls
    fireEvent.click(screen.getByRole("button", { name: /^documents$/i }));
    expect(await screen.findByText(/no extractable text layer/i)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /run ingestion asynchronously in background worker/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /inspect chunks/i }));
    expect(await screen.findByText(/Chunk #1/i)).toBeInTheDocument();
    expect(screen.getByText(/Row 1: service=ReplayWorker/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /retry job/i }));
    expect(await screen.findByRole("button", { name: /cancel job/i })).toBeInTheDocument();

    // Knowledge: exact span match highlight + human review status transitions
    fireEvent.click(screen.getByRole("button", { name: /^knowledge$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /inspect evidence/i }));
    expect(await screen.findByText(/Exact span match at char 12/i)).toBeInTheDocument();
    expect(screen.getByText(/Matched quote:/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /confirm human review/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/review status updated/i);
    expect(await screen.findByText(/human reviewed/i)).toBeInTheDocument();

    // Signing out hides tenant data and clears auth session
    fireEvent.click(screen.getByTitle(/sign out/i));
    expect(await screen.findByRole("button", { name: /sign in/i })).toBeInTheDocument();
    expect(screen.queryByText("Runbook CSV")).not.toBeInTheDocument();
  });

  it("supports assistant empty state prompts, Enter submit, error retry preserving draft, expandable citations, and claim breakdown", async () => {
    sessionStorage.setItem("inherit_dev_token", "tok-admin");
    sessionStorage.setItem(
      "inherit_dev_user",
      JSON.stringify({ id: "u-1", email: "lead@example.com", display_name: "Lead" })
    );

    let askAttempts = 0;
    const savedMessages: Record<string, unknown>[] = [];
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/organizations")) {
        return mockJsonResponse([
          { id: "org-1", name: "PulseBridge", slug: "pulsebridge", owner_user_id: "u-1", ai_daily_token_limit: 100000, role: "org_owner" },
        ]);
      }
      if (url.endsWith("/organizations/org-1/projects")) {
        return mockJsonResponse([
          { id: "proj-1", organization_id: "org-1", name: "Telemetry", slug: "telemetry", description: "Desc", goals: "", tech_stack: "FastAPI", status: "active", repository_url: null, role: "project_owner" },
        ]);
      }
      if (url.endsWith("/assistant/conversations")) {
        return mockJsonResponse(
          savedMessages.length > 0
            ? [{ id: "c-1", organization_id: "org-1", project_id: "proj-1", title: "Gateway", visibility: "private_ai", owner_user_id: "u-1", created_at: "2026-12-10T00:00:00Z" }]
            : []
        );
      }
      if (url.endsWith("/conversations/c-1/messages")) {
        return mockJsonResponse(savedMessages);
      }
      if (url.endsWith("/assistant/ask") && init?.method === "POST") {
        askAttempts += 1;
        if (askAttempts === 1) {
          return mockJsonResponse(
            { error: { code: "ai_unavailable", message: "AI service temporarily unreachable." } },
            503
          );
        }
        const reply = {
          conversation_id: "c-1",
          message_id: "m-2",
          answer: "Grounded summary from permitted project evidence: Ingress uses mTLS on port 8443.",
          uncertainty_note: "Supported by project evidence: deterministic span checks applied.",
          uncertainty_classification: "directly_supported",
          uncertainty_label: "Supported by project evidence",
          abstained: false,
          claims: [
            {
              claim_text: "[ev_1] Observed record — Gateway Spec: Ingress uses mTLS on port 8443.",
              support_classification: "directly_supported",
              evidence_ids: ["ev_1"],
              citation_record_ids: ["src-1"],
              semantic_support_assessed: false,
            },
          ],
          follow_up_questions: ["Check ADR-10 for RLS rationale?"],
          citations: [
            {
              evidence_id: "ev_1",
              record_type: "source",
              record_id: "src-1",
              title: "Gateway Spec",
              location_label: "Page 2",
              origin: "observed_in_record",
              validation_status: "verified_against_source",
              document_id: "doc-1",
            },
          ],
        };
        savedMessages.push(
          { id: "m-1", conversation_id: "c-1", author_user_id: "u-1", role: "user", content: "What has been built and what is the tech stack?", citations: [], shared_to_project: false, created_at: "2026-12-10T00:00:00Z" },
          {
            id: "m-2",
            conversation_id: "c-1",
            author_user_id: null,
            role: "assistant",
            content: reply.answer,
            uncertainty_note: reply.uncertainty_note,
            uncertainty_classification: reply.uncertainty_classification,
            uncertainty_label: reply.uncertainty_label,
            abstained: false,
            claims: reply.claims,
            follow_up_questions: reply.follow_up_questions,
            citations: reply.citations,
            shared_to_project: false,
            created_at: "2026-12-10T00:00:01Z",
          }
        );
        return mockJsonResponse(reply, 201);
      }
      if (url.endsWith("/assistant/conversations/c-1/citations/src-1")) {
        return mockJsonResponse({
          record_type: "source",
          record_id: "src-1",
          title: "Gateway Spec",
          source_content: "Ingress uses mTLS on port 8443.",
          chunk_content: "[Page 2]\nIngress uses mTLS on port 8443.",
          page_number: 2,
          start_char: 0,
          end_char: 42,
        });
      }
      return mockJsonResponse([]);
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    expect(await screen.findByText("Telemetry")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /ai assistant/i }));

    // Starter prompt populates input
    fireEvent.click(await screen.findByRole("button", { name: /what has been built and what is the tech stack/i }));
    const box = screen.getByPlaceholderText(/ask a question/i) as HTMLTextAreaElement;
    expect(box.value).toContain("What has been built");

    // Enter triggers submit -> first attempt returns 503 & shows Retry Last Question preserving draft
    fireEvent.keyDown(box, { key: "Enter", shiftKey: false });
    expect(await screen.findByRole("button", { name: /retry last question/i })).toBeInTheDocument();
    expect(box.value).toContain("What has been built");

    // Retry succeeds -> renders descriptive uncertainty, claim breakdown, expandable citation & follow-up
    fireEvent.click(screen.getByRole("button", { name: /retry last question/i }));
    fireEvent.click(await screen.findByRole("button", { name: /show claim breakdown/i }));
    expect(screen.getAllByText(/supported by project evidence/i).length).toBeGreaterThanOrEqual(1);
    expect(await screen.findByText(/Observed record — Gateway Spec/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /\[source\] Gateway Spec/i }));
    expect(await screen.findByText(/verified excerpt/i)).toBeInTheDocument();
    expect(await screen.findByText(/chars 0-42 \| Page 2/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /follow-up: Check ADR-10/i }));
    expect((screen.getByPlaceholderText(/ask a question/i) as HTMLTextAreaElement).value).toBe("Check ADR-10 for RLS rationale?");

    // Signing out clears inherit_assistant_convo_* session keys and returns to login screen
    sessionStorage.setItem("inherit_assistant_convo_/organizations/org-1/projects/proj-1", "c-1");
    fireEvent.click(screen.getByTitle(/sign out/i));
    expect(await screen.findByRole("button", { name: /sign in/i })).toBeInTheDocument();
    expect(sessionStorage.getItem("inherit_assistant_convo_/organizations/org-1/projects/proj-1")).toBeNull();
  });

  it("clears failed assistant draft retry state when switching projects", async () => {
    sessionStorage.setItem("inherit_auth_token", "t-switch");
    sessionStorage.setItem("inherit_auth_user", JSON.stringify({ id: "u-1", email: "a@b.com", display_name: "Alice" }));
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith("/organizations")) {
          return mockJsonResponse([{ id: "org-1", name: "Acme", slug: "acme", role: "org_owner" }]);
        }
        if (url.endsWith("/organizations/org-1/projects")) {
          return mockJsonResponse([
            { id: "proj-1", organization_id: "org-1", name: "Alpha", slug: "alpha", description: "", status: "active", role: "project_owner" },
            { id: "proj-2", organization_id: "org-1", name: "Beta", slug: "beta", description: "", status: "active", role: "project_owner" },
          ]);
        }
        if (url.includes("/assistant/ask") && init?.method === "POST") {
          return mockJsonResponse({ error: { message: "Temporary failure" } }, 503);
        }
        if (url.endsWith("/overview")) {
          return mockJsonResponse({ project: { name: "Alpha", description: "", tech_stack: "", your_role: "project_owner" }, counts: {} });
        }
        return mockJsonResponse([]);
      })
    );

    render(<App />);
    expect(await screen.findByText("Alpha")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /ai assistant/i }));

    const box = await screen.findByPlaceholderText(/ask a question/i);
    fireEvent.change(box, { target: { value: "Alpha secret question" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: false });
    expect(await screen.findByRole("button", { name: /retry last question/i })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Project"), { target: { value: "proj-2" } });
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /retry last question/i })).not.toBeInTheDocument();
    });
    expect((screen.getByPlaceholderText(/ask a question/i) as HTMLTextAreaElement).value).toBe("");
  });

  it("supports GitHub Contribution Intelligence connection, timeline, detail, link confirmation, and Code Map filtering", async () => {
    sessionStorage.setItem("inherit_auth_token", "t-gh");
    sessionStorage.setItem("inherit_auth_user", JSON.stringify({ id: "u-1", email: "a@b.com", display_name: "Alice" }));

    let connected = false;
    let linkStatus = "suggested";

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith("/organizations")) {
          return mockJsonResponse([{ id: "org-1", name: "Acme", slug: "acme", role: "org_owner" }]);
        }
        if (url.endsWith("/organizations/org-1/projects")) {
          return mockJsonResponse([
            { id: "proj-1", organization_id: "org-1", name: "Telemetry", slug: "telemetry", description: "", status: "active", role: "project_owner" },
          ]);
        }
        if (url.endsWith("/github/repositories") && init?.method === "POST") {
          connected = true;
          return mockJsonResponse({ id: "repo-1", full_name: "octocat-org/telemetry", connection_status: "configured" }, 201);
        }
        if (url.endsWith("/github/repositories")) {
          return mockJsonResponse({
            repositories: connected
              ? [{
                  id: "repo-1",
                  owner: "octocat-org",
                  repo_name: "telemetry",
                  full_name: "octocat-org/telemetry",
                  repo_url: "https://github.com/octocat-org/telemetry",
                  default_branch: "main",
                  visibility: "public",
                  description: "Telemetry repo",
                  connection_status: "synced",
                  sync_cursor_sha: "abc1234",
                  last_synced_at: "2026-12-10T10:00:00Z",
                  last_error: null,
                  metadata: {},
                  latest_sync_run: { id: "run-1", status: "succeeded", commits_fetched: 1, pulls_fetched: 1, files_processed: 1, api_requests_made: 3, bytes_fetched: 1024, error_category: null, error_message: null, started_at: null, completed_at: null },
                }]
              : [],
            risk_signals: connected
              ? [{ signal_type: "unowned_module", severity: "low", label: "signal", title: "Unowned auth_oidc.py", description: "Needs owner", subject_type: "code_component", subject_ref: "auth_oidc.py", evidence_ids: ["c-1"] }]
              : [],
          });
        }
        if (url.includes("/github/contributions/commits/commit-1")) {
          return mockJsonResponse({
            id: "commit-1",
            project_repository_id: "repo-1",
            sha: "abc1234567890",
            branch: "main",
            title: "Harden OIDC verifier",
            message: "Harden OIDC verifier in auth_oidc.py",
            author_name: "Alice",
            author_login: "alice",
            committed_at: "2026-12-10T10:00:00Z",
            html_url: "https://github.com/octocat-org/telemetry/commit/abc1234",
            additions: 10,
            deletions: 2,
            changed_files_count: 1,
            classification_tags: ["security_sensitive"],
            source_record_id: "src-c1",
            files: [
              { id: "f-1", file_path: "backend/app/security/auth_oidc.py", previous_path: null, directory_path: "backend/app/security", change_status: "modified", additions: 10, deletions: 2, diff_excerpt: "+from core import settings", diff_truncated: false, categories: ["security_sensitive"], static_imports: ["core"], source_record_id: "src-f1" },
            ],
            links: [
              { id: "lnk-1", project_repository_id: "repo-1", contribution_type: "commit", contribution_id: "commit-1", target_type: "task", target_id: "task-1", target_label: "Audit OIDC", link_status: linkStatus, origin: linkStatus === "confirmed" ? "human_confirmed" : "deterministic_rule", confidence: 0.8, rationale: "Matched auth_oidc", evidence_source_ids: ["src-c1"], reviewed_by_user_id: null, reviewed_at: null, review_notes: null, created_at: "2026-12-10T10:00:00Z" },
            ],
          });
        }
        if (url.includes("/github/contributions")) {
          return mockJsonResponse({
            commits: connected
              ? [{ id: "commit-1", project_repository_id: "repo-1", sha: "abc1234567890", branch: "main", title: "Harden OIDC verifier", message: "Harden OIDC", author_name: "Alice", author_login: "alice", committed_at: "2026-12-10T10:00:00Z", html_url: "", additions: 10, deletions: 2, changed_files_count: 1, classification_tags: ["security_sensitive"], source_record_id: "src-c1", links: [] }]
              : [],
            pull_requests: [],
          });
        }
        if (url.endsWith("/github/links/lnk-1/review") && init?.method === "POST") {
          linkStatus = "confirmed";
          return mockJsonResponse({ id: "lnk-1", link_status: "confirmed" });
        }
        if (url.includes("/code-map")) {
          return mockJsonResponse({
            components: [
              { id: "cc-1", name: "auth_oidc.py", component_type: "file", repo_path: "backend/app/security/auth_oidc.py", description: "Synced security file", owner_user_id: null, source_ref: "github_sync", verification_status: "verified", last_synced_at: "2026-12-10T10:00:00Z", metadata: { static_imports: ["core"], has_doc_or_decision_link: false } },
            ],
            relationships: [],
            limitations: ["Bounded static AST only."],
          });
        }
        return mockJsonResponse([]);
      })
    );

    render(<App />);
    expect(await screen.findByText("Telemetry")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /github & changes/i }));

    // Connect repository
    fireEvent.change(await screen.findByLabelText(/github repository url/i), {
      target: { value: "https://github.com/octocat-org/telemetry" },
    });
    fireEvent.click(screen.getByRole("button", { name: /connect repository/i }));

    expect(await screen.findByText("octocat-org/telemetry")).toBeInTheDocument();
    expect(await screen.findByText(/Unowned auth_oidc.py/i)).toBeInTheDocument();

    // Inspect commit detail, static import, and confirm suggested knowledge link
    fireEvent.click(await screen.findByText(/Harden OIDC verifier/i));
    expect(await screen.findByText("backend/app/security/auth_oidc.py")).toBeInTheDocument();
    expect(await screen.findByText(/Static imports:/i)).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: /confirm link/i }));
    await waitFor(() => {
      expect(linkStatus).toBe("confirmed");
    });

    // Navigate to Code Map & inspect synced component metadata
    fireEvent.click(screen.getByRole("button", { name: /code map/i }));
    fireEvent.click(await screen.findByText("backend/app/security/auth_oidc.py"));
    expect(await screen.findByText(/No linked docs\/decisions yet/i)).toBeInTheDocument();
  });
});
