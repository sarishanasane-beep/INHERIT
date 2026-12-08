import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";
import { StatusBadge } from "./components/StatusBadge";
import { sanitizeHtml } from "./lib/sanitize";

describe("INHERIT Frontend", () => {
  it("renders LoginPage when unauthenticated", () => {
    sessionStorage.clear();
    render(<App />);
    expect(screen.getByText("INHERIT")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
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
});
