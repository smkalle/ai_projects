import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { createRoot } from "react-dom/client";
import { act } from "react";
import App from "./rubber-ducky-cicd.jsx";

afterEach(() => {
  document.body.innerHTML = "";
  localStorage.clear();
});

describe("Rubber Ducky dashboard", () => {
  it("renders the main dashboard shell", async () => {
    const container = document.createElement("div");
    document.body.appendChild(container);

    await act(async () => {
      createRoot(container).render(<App />);
    });

    expect(document.body.textContent).toContain("Rubber Ducky");
    expect(document.body.textContent).toContain("Dashboard");
    expect(document.body.textContent).toContain("Live Runner");
  });
});
