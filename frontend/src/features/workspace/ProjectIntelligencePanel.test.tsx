import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ProjectIntelligencePanel } from "./ProjectIntelligencePanel";

function mockJson(data: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(data), {
      status,
      headers: { "Content-Type": "application/json" },
    })
  );
}

function renderPanel(viewerRole = "project_lead") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const onNavigateTab = vi.fn();
  const onError = vi.fn();
  const onNotice = vi.fn();
  render(
    <QueryClientProvider client={qc}>
      <ProjectIntelligencePanel
        token="tok-1"
        baseProjectPath="/organizations/org-1/projects/proj-1"
        viewerRole={viewerRole}
        onNavigateTab={onNavigateTab}
        onError={onError}
        onNotice={onNotice}
      />
    </QueryClientProvider>
  );
  return { onNavigateTab, onError, onNotice };
}

describe("ProjectIntelligencePanel", () => {
  it("renders health, risks, dependencies, recommendations, and alerts lifecycles", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/health")) {
        return mockJson({
          overall_status: "attention_required",
          state_criteria: {},
          dimensions: [
            {
              dimension: "ownership_clarity",
              label: "Ownership Clarity",
              status: "attention_required",
              summary: "1 unassigned active task.",
              indicators: [{ name: "unassigned_active_tasks", value: 1 }],
              supporting_risk_ids: ["r-1"],
              data_coverage_note: "Evaluated from tasks.",
            },
          ],
          measured_indicators: [{ key: "unassigned_active_tasks", label: "Active tasks without owners", value: 1 }],
          supporting_risk_refs: [],
          evidence_refs: [],
          last_evaluated_at: new Date().toISOString(),
          data_coverage_limitations: [],
          recommended_next_action: "Assign an owner to task Rotate keys.",
        });
      }
      if (url.includes("/risks")) {
        return mockJson({
          total: 1,
          limit: 100,
          offset: 0,
          items: [
            {
              id: "r-1",
              organization_id: "org-1",
              project_id: "proj-1",
              risk_key: "unassigned_active_task:task:t-1",
              category: "ownership",
              risk_type: "unassigned_active_task",
              severity: "high",
              status: "open",
              title: "Unassigned active task: Rotate keys",
              description: "Task has no owner.",
              subject_type: "task",
              subject_id: "t-1",
              evidence_classification: "explicit",
              evidence_refs: [{ type: "task", id: "t-1", label: "Rotate keys" }],
              recommended_action: "Assign owner.",
              first_detected_at: new Date().toISOString(),
              last_detected_at: new Date().toISOString(),
              resolved_at: null,
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            },
          ],
        });
      }
      if (url.includes("/dependencies")) {
        return mockJson({
          total: 1,
          limit: 100,
          offset: 0,
          summary: { explicit_count: 1, inferred_count: 0, unknown_count: 0, concentration_count: 0 },
          items: [
            {
              id: "d-1",
              source_type: "member",
              source_id: "u-1",
              source_label: "Alice",
              target_type: "decision",
              target_id: "dec-1",
              target_label: "Use RLS",
              relationship_type: "decision_author",
              classification: "explicit",
              confidence: 1.0,
              evidence_strength: "explicit",
              supporting_evidence: [{ type: "decision", id: "dec-1", label: "Use RLS" }],
              last_observed_at: new Date().toISOString(),
              risk_refs: [],
            },
          ],
          concentrations: [],
        });
      }
      if (url.includes("/recommendations/rec-1/action") && init?.method === "POST") {
        return mockJson({ id: "rec-1", status: "accepted" });
      }
      if (url.includes("/recommendations")) {
        return mockJson({
          total: 1,
          limit: 100,
          offset: 0,
          items: [
            {
              id: "rec-1",
              organization_id: "org-1",
              project_id: "proj-1",
              recommendation_key: "rec:1",
              category: "ownership",
              priority: "high",
              title: "Assign owner to task: Rotate keys",
              explanation: "Task has no owner.",
              suggested_action: "Assign a member.",
              supporting_risk_ids: ["r-1"],
              evidence_refs: [{ type: "task", id: "t-1", label: "Rotate keys" }],
              affected_entities: [],
              evidence_strength: "explicit",
              status: "open",
              generation_mode: "deterministic",
              invalidation_condition: "underlying_risk_resolved",
              acted_by_user_id: null,
              acted_at: null,
              expires_at: null,
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            },
          ],
        });
      }
      if (url.includes("/alerts/al-1/action") && init?.method === "POST") {
        return mockJson({ id: "al-1", status: "acknowledged" });
      }
      if (url.includes("/alerts")) {
        return mockJson({
          total: 1,
          limit: 100,
          offset: 0,
          unread_count: 1,
          items: [
            {
              id: "al-1",
              organization_id: "org-1",
              project_id: "proj-1",
              recipient_user_id: "u-1",
              risk_id: "r-1",
              trigger_type: "new_high_risk",
              severity: "high",
              status: "new",
              title: "[HIGH] Unassigned active task: Rotate keys",
              message: "Task has no owner.",
              evidence_refs: [],
              idempotency_key: "k-1",
              resolution_reason: null,
              acknowledged_at: null,
              resolved_at: null,
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            },
          ],
        });
      }
      return mockJson({});
    });
    vi.stubGlobal("fetch", fetchMock);

    const { onNavigateTab, onNotice } = renderPanel("project_lead");

    await waitFor(() => {
      expect(screen.getByText(/Assign an owner to task Rotate keys/i)).toBeTruthy();
    });

    // Switch to Risks & click Inspect task
    fireEvent.click(screen.getByRole("tab", { name: /Risks/i }));
    await waitFor(() => expect(screen.getByText("Unassigned active task: Rotate keys")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /Inspect task/i }));
    expect(onNavigateTab).toHaveBeenCalledWith("tasks");

    // Switch to Dependencies
    fireEvent.click(screen.getByRole("tab", { name: /Dependencies/i }));
    await waitFor(() => expect(screen.getAllByText("Use RLS").length).toBeGreaterThan(0));

    // Switch to Recommendations & Accept
    fireEvent.click(screen.getByRole("tab", { name: /Recommendations/i }));
    await waitFor(() => expect(screen.getByText("Assign owner to task: Rotate keys")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith("Recommendation updated."));

    // Switch to Alerts & Acknowledge
    fireEvent.click(screen.getByRole("tab", { name: /Alerts/i }));
    await waitFor(() => expect(screen.getByText("[HIGH] Unassigned active task: Rotate keys")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith("Alert updated."));
  });
});
