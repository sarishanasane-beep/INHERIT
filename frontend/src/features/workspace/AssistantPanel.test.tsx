import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AssistantPanel } from "./AssistantPanel";

function mockJson(data: unknown, status = 200) {
  return Promise.resolve(
    new Response(status === 204 ? null : JSON.stringify(data), {
      status,
      headers: status === 204 ? {} : { "Content-Type": "application/json" },
    })
  );
}

function renderPanel() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <AssistantPanel
        token="tok-1"
        baseProjectPath="/organizations/org-1/projects/proj-1"
        onError={vi.fn()}
        onNotice={vi.fn()}
      />
    </QueryClientProvider>
  );
}

describe("AssistantPanel Chat UX & Modes", () => {
  it("supports mode selection, Enter vs Shift+Enter, Markdown rendering, timestamps, rename, and delete", async () => {
    let conversations = [
      {
        id: "c-1",
        organization_id: "org-1",
        project_id: "proj-1",
        title: "Existing General Chat",
        visibility: "private_ai",
        mode: "general",
        owner_user_id: "u-1",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
    ];
    let messagesByConvo: Record<string, unknown[]> = {
      "c-1": [
        {
          id: "m-1",
          conversation_id: "c-1",
          author_user_id: "u-1",
          role: "user",
          content: "Show me a Python function",
          citations: [],
          shared_to_project: false,
          created_at: "2026-12-17T10:15:00Z",
        },
        {
          id: "m-2",
          conversation_id: "c-1",
          author_user_id: null,
          role: "assistant",
          content: "## Example\n\n```python\ndef hello():\n    return 42\n```\n\n| Key | Value |\n| --- | --- |\n| ok | true |",
          citations: [],
          shared_to_project: false,
          created_at: "2026-12-17T10:15:02Z",
        },
      ],
    };

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/assistant/conversations") && (!init?.method || init.method === "GET")) {
        return mockJson(conversations);
      }
      if (url.endsWith("/conversations/c-1/messages")) {
        return mockJson(messagesByConvo["c-1"] ?? []);
      }
      if (url.endsWith("/conversations/c-2/messages")) {
        return mockJson(messagesByConvo["c-2"] ?? []);
      }
      if (url.endsWith("/assistant/ask") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        const newConvo = {
          id: "c-2",
          organization_id: "org-1",
          project_id: "proj-1",
          title: body.question,
          visibility: "private_ai",
          mode: body.mode,
          owner_user_id: "u-1",
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        };
        conversations = [newConvo, ...conversations];
        messagesByConvo["c-2"] = [
          {
            id: "m-3",
            conversation_id: "c-2",
            author_user_id: "u-1",
            role: "user",
            content: body.question,
            citations: [],
            shared_to_project: false,
            created_at: new Date().toISOString(),
          },
          {
            id: "m-4",
            conversation_id: "c-2",
            author_user_id: null,
            role: "assistant",
            content: "General answer ready.",
            citations: [],
            shared_to_project: false,
            created_at: new Date().toISOString(),
          },
        ];
        return mockJson({
          conversation_id: "c-2",
          mode: body.mode,
          message_id: "m-4",
          answer: "General answer ready.",
          uncertainty_note: null,
          citations: [],
        });
      }
      if (url.endsWith("/assistant/conversations/c-1") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body));
        conversations = conversations.map((c) => (c.id === "c-1" ? { ...c, title: body.title } : c));
        return mockJson(conversations[0]);
      }
      if (url.endsWith("/assistant/conversations/c-1") && init?.method === "DELETE") {
        conversations = conversations.filter((c) => c.id !== "c-1");
        return mockJson({}, 204);
      }
      if (url.includes("/messages/m-1/edit") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        messagesByConvo["c-1"] = [
          {
            id: "m-1-edit",
            conversation_id: "c-1",
            author_user_id: "u-1",
            role: "user",
            content: body.question,
            citations: [],
            shared_to_project: false,
            created_at: new Date().toISOString(),
          },
          {
            id: "m-2-edit",
            conversation_id: "c-1",
            author_user_id: null,
            role: "assistant",
            content: "Edited answer ready.",
            citations: [],
            shared_to_project: false,
            created_at: new Date().toISOString(),
          },
        ];
        return mockJson({
          conversation_id: "c-1",
          mode: "general",
          message_id: "m-2-edit",
          answer: "Edited answer ready.",
          uncertainty_note: null,
          citations: [],
        });
      }
      if (url.includes("/messages/m-2-edit/regenerate") && init?.method === "POST") {
        messagesByConvo["c-1"] = [
          messagesByConvo["c-1"][0],
          {
            id: "m-2-regen",
            conversation_id: "c-1",
            author_user_id: null,
            role: "assistant",
            content: "Regenerated answer ready.",
            citations: [],
            shared_to_project: false,
            created_at: new Date().toISOString(),
          },
        ];
        return mockJson({
          conversation_id: "c-1",
          mode: "general",
          message_id: "m-2-regen",
          answer: "Regenerated answer ready.",
          uncertainty_note: null,
          citations: [],
        });
      }
      return mockJson({});
    });
    vi.stubGlobal("fetch", fetchMock);

    renderPanel();

    // Existing conversation appears under Today
    expect(await screen.findByText("Today")).toBeInTheDocument();
    expect(screen.getByText("Existing General Chat")).toBeInTheDocument();

    // Select General AI mode and test Shift+Enter vs Enter
    fireEvent.click(screen.getByRole("radio", { name: /general ai/i }));
    const box = screen.getByPlaceholderText(/ask any general or coding question/i) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "Line 1" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(fetchMock).not.toHaveBeenCalledWith(
      expect.stringContaining("/assistant/ask"),
      expect.anything()
    );

    fireEvent.keyDown(box, { key: "Enter", shiftKey: false });
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/assistant/ask"),
        expect.objectContaining({
          method: "POST",
          body: expect.stringContaining('"mode":"general"'),
        })
      )
    );

    // Switch to existing conversation and verify Markdown + code block + table + alignment
    fireEvent.click(screen.getByText("Existing General Chat"));
    expect(await screen.findByText("Example")).toBeInTheDocument();
    expect(screen.getByText("python")).toBeInTheDocument();
    expect(screen.getByText("true")).toBeInTheDocument();

    // User bubble right-aligned, Assistant left-aligned
    const userBubble = screen.getByText("Show me a Python function").closest(".flex");
    expect(userBubble).toHaveClass("justify-end");
    const assistantBubble = screen.getByText("Example").closest(".flex");
    expect(assistantBubble).toHaveClass("justify-start");

    // Edit & resend user message, then regenerate assistant response
    fireEvent.click(screen.getByRole("button", { name: /edit & resend/i }));
    const editBox = screen.getByLabelText("Edit user message");
    fireEvent.change(editBox, { target: { value: "Show me an async Python function" } });
    fireEvent.click(screen.getByRole("button", { name: /save & resend/i }));
    expect(await screen.findByText("Edited answer ready.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /regenerate/i }));
    expect(await screen.findByText("Regenerated answer ready.")).toBeInTheDocument();

    // Rename conversation
    fireEvent.click(screen.getByRole("button", { name: /rename existing general chat/i }));
    const renameInput = screen.getByLabelText("Conversation title");
    fireEvent.change(renameInput, { target: { value: "Python Helper" } });
    fireEvent.click(screen.getByRole("button", { name: /save title/i }));
    await waitFor(() => expect(screen.getAllByText("Python Helper").length).toBeGreaterThan(0));

    // Delete with confirmation
    fireEvent.click(screen.getByRole("button", { name: /delete python helper/i }));
    expect(screen.getByText("Delete chat?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
    await waitFor(() => expect(screen.queryByText("Python Helper")).not.toBeInTheDocument());
  });
});
