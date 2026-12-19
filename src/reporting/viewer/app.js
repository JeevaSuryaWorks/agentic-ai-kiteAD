const fileInput = document.querySelector("#trace-file");
const summary = document.querySelector("#trace-summary");
const panels = Object.fromEntries(
  ["plan", "actions", "dom", "errors", "output"].map((id) => [id, document.querySelector(`#${id}`)]),
);

function appendText(parent, tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  parent.append(element);
  return element;
}

function resetPanels() {
  for (const [id, panel] of Object.entries(panels)) {
    panel.replaceChildren();
    appendText(panel, "h2", id === "actions" ? "Actions" : id === "dom" ? "DOM evidence" : id[0].toUpperCase() + id.slice(1));
  }
}

function loadTrace(trace) {
  if (!trace || trace.schema_version !== 1 || typeof trace.title !== "string" ||
      typeof trace.plan !== "string" || !Array.isArray(trace.steps) ||
      !Array.isArray(trace.errors) || typeof trace.output !== "string") {
    throw new Error("Unsupported trace. Expected schema_version 1 with plan, steps, errors, and output.");
  }
  resetPanels();
  summary.replaceChildren();
  appendText(summary, "h2", `${trace.title} · ${trace.scenario_id || "unknown scenario"}`);
  appendText(summary, "p", trace.verified ? "Verified trace" : "Unverified trace", `status${trace.verified ? "" : " unverified"}`);
  appendText(panels.plan, "p", trace.plan);
  for (const [index, step] of trace.steps.entries()) {
    const action = step.action || {};
    const card = document.createElement("article");
    card.className = "step";
    appendText(card, "h3", `${index + 1}. ${step.name || action.type || "Action"}`);
    appendText(card, "p", `Action: ${action.type || "unknown"}${action.selector ? ` · ${action.selector}` : ""}`);
    panels.actions.append(card);

    const evidence = document.createElement("article");
    evidence.className = "step";
    appendText(evidence, "h3", step.name || `Step ${index + 1}`);
    appendText(evidence, "p", `Expected: ${step.expected || "Not recorded"}`);
    appendText(evidence, "p", `Actual: ${step.actual || "Not recorded"}`);
    if (typeof step.dom === "string" && step.dom) {
      const dom = document.createElement("pre");
      dom.textContent = step.dom;
      evidence.append(dom);
    }
    if (typeof step.screenshot === "string" && step.screenshot.startsWith("data:image/")) {
      const image = document.createElement("img");
      image.className = "evidence-image";
      image.src = step.screenshot;
      image.alt = `Screenshot for ${step.name || "trace step"}`;
      evidence.append(image);
    } else if (step.screenshot) {
      appendText(evidence, "p", `Screenshot reference: ${step.screenshot}`);
    }
    panels.dom.append(evidence);
  }
  if (trace.errors.length) {
    for (const error of trace.errors) {
      const card = document.createElement("article");
      card.className = "step error";
      appendText(card, "h3", error.type || "Error");
      appendText(card, "p", error.message || JSON.stringify(error));
      panels.errors.append(card);
    }
  } else {
    appendText(panels.errors, "p", "No errors recorded.");
  }
  appendText(panels.output, "p", trace.output);
}

fileInput.addEventListener("change", async (event) => {
  const [file] = event.target.files;
  if (!file) return;
  try {
    loadTrace(JSON.parse(await file.text()));
  } catch (error) {
    summary.replaceChildren();
    appendText(summary, "p", error.message, "status error-text");
  }
});

