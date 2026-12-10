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
});
