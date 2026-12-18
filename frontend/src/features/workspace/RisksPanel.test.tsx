import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { RisksPanel } from "./RisksPanel";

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
  const onError = vi.fn();
  const onNotice = vi.fn();
  render(
    <QueryClientProvider client={qc}>
      <RisksPanel
        token="tok-1"
        baseProjectPath="/organizations/org-1/projects/proj-1"
        viewerRole={viewerRole}
        onError={onError}
        onNotice={onNotice}
      />
    </QueryClientProvider>
  );
  return { onError, onNotice };
}

describe("RisksPanel", () => {
  it("renders risks, supports filtering, and runs risk evaluation", async () => {
    const sampleRisk = {
      id: "r-1",
      organization_id: "org-1",
      project_id: "proj-1",
      risk_key: "unassigned_active_task:task:t-1",
      category: "ownership",
      risk_type: "unassigned_active_task",
      severity: "high",
      status: "open",
      title: "Unassigned active task: Rotate keys",
      description: "Task has no assigned owner.",
      subject_type: "task",
      subject_id: "t-1",
      evidence_classification: "explicit",
      evidence_refs: [{ type: "task", id: "t-1", label: "Rotate keys" }],
      recommended_action: "Assign a responsible project member.",
      first_detected_at: new Date().toISOString(),
      last_detected_at: new Date().toISOString(),
      resolved_at: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/risks/evaluate") && init?.method === "POST") {
        return mockJson({
          evaluated_at: new Date().toISOString(),
          created_count: 1,
          updated_count: 0,
          resolved_count: 0,
          open_count: 1,
          items: [sampleRisk],
        });
      }
      if (url.includes("/risks")) {
        return mockJson({
          total: 1,
          limit: 100,
          offset: 0,
          items: [sampleRisk],
        });
      }
      return mockJson({});
    });
    vi.stubGlobal("fetch", fetchMock);

    const { onNotice } = renderPanel("project_lead");

    await waitFor(() => {
      expect(screen.getByText("Unassigned active task: Rotate keys")).toBeTruthy();
    });
    expect(screen.getByText("task: Rotate keys")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Run Risk Evaluation/i }));
    await waitFor(() => {
      expect(onNotice).toHaveBeenCalledWith(expect.stringContaining("Risk evaluation complete"));
    });

    fireEvent.change(screen.getByLabelText("Filter by category"), { target: { value: "ownership" } });
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("category=ownership"),
        expect.anything()
      );
    });
  });

  it("hides Run Risk Evaluation button for viewer role", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => mockJson({ total: 0, limit: 100, offset: 0, items: [] }))
    );

    renderPanel("viewer");

    await waitFor(() => {
      expect(screen.getByText("No matching project risks found.")).toBeTruthy();
    });
    expect(screen.queryByRole("button", { name: /Run Risk Evaluation/i })).toBeNull();
  });
});
