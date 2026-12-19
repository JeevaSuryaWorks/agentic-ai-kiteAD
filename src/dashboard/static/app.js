const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
let selectedTraceId = null;
let activeRunId = null;
let runServerReady = false;
let toastTimer;

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { ...(options.body ? { "Content-Type": "application/json" } : {}), ...options.headers },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function notify(message, error = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("error", error);
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 4200);
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function downloadText(name, text, type = "text/plain") {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

function setView(name) {
  $$(".view").forEach((view) => view.classList.toggle("active", view.id === `view-${name}`));
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === name));
  if (name === "traces") loadTraces();
  if (name === "evaluations") loadEvaluations();
}

function addTraceRow(container, trace, onSelect) {
  const row = element("div", undefined, "trace-row");
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.setAttribute("aria-label", `Open trace ${trace.title}`);
  const icon = element("span", "⌁", "trace-icon");
  const body = element("span", undefined, "trace-row-body");
  body.append(element("span", trace.title, "trace-row-title"));
  body.append(element("span", `${trace.step_count} steps · ${new Date(trace.modified_at).toLocaleString()}`, "trace-row-meta"));
  row.append(icon, body, element("span", trace.verified ? "VERIFIED" : "INCOMPLETE", `trace-status${trace.verified ? "" : " unverified"}`));
  row.addEventListener("click", onSelect);
  row.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(); }
  });
  container.append(row);
}

async function loadTraces() {
  const data = await api("/api/traces");
  $("#stat-traces").textContent = String(data.traces.length);
  const recent = $("#recent-traces");
  const all = $("#all-traces");
  recent.replaceChildren();
  all.replaceChildren();
  if (!data.traces.length) {
    recent.append(element("p", "No captured traces yet. Start an authorized run to see its real evidence here.", "muted"));
    all.append(element("p", "No captured traces found in the configured trace directory.", "muted"));
  }
  data.traces.forEach((trace) => {
    addTraceRow(recent, trace, () => openTrace(trace.id, false));
    addTraceRow(all, trace, () => openTrace(trace.id, true));
  });
  if (data.errors.length) notify(`${data.errors.length} trace file(s) could not be validated. Check the API response.`, true);
}

function renderTrace(trace, allView) {
  const suffix = allView ? "-all" : "";
  const detail = $(`#trace-detail${suffix}`);
  detail.classList.remove("hidden");
  $(`#trace-title${suffix}`).textContent = trace.title;
  $(`#trace-meta${suffix}`).textContent = `${trace.scenario_id} · ${trace.verified ? "Verified" : "Not verified"} · ${trace.steps.length} actions`;
  const timeline = $(`#trace-actions${suffix}`);
  timeline.replaceChildren();
  trace.steps.forEach((step, index) => {
    const item = element("article", undefined, "timeline-item");
    item.append(element("span", String(index + 1), "timeline-number"));
    const body = element("div");
    const action = typeof step.action === "string" ? step.action : `${step.action.name} ${JSON.stringify(step.action.arguments || {})}`;
    body.append(element("h3", action));
    body.append(element("p", `Expected: ${step.expected_result}`));
    body.append(element("p", `Observed: ${step.actual_result}`));
    if (step.assertion) body.append(element("p", `Verifier: ${step.assertion}`));
    if (step.dom_snapshot) body.append(element("pre", step.dom_snapshot));
    item.append(body);
    timeline.append(item);
  });
  const output = $(`#trace-output${suffix}`);
  output.textContent = JSON.stringify({ replay_assertions: trace.replay_assertions || [], errors: trace.errors, final_output: trace.final_output }, null, 2);
  output.classList.remove("hidden");
  detail.dataset.traceId = trace.scenario_id;
  selectedTraceId = trace.scenario_id;
}

async function openTrace(id, allView) {
  try { renderTrace(await api(`/api/traces/${encodeURIComponent(id)}`), allView); }
  catch (error) { notify(error.message, true); }
}

async function loadConfig() {
  const config = await api("/api/config");
  $("#backend-status").textContent = "Local backend connected";
  $("#provider-label").textContent = config.provider_configured ? `${config.provider} ready` : `${config.provider} not configured`;
  $(".provider-badge").classList.toggle("ready", config.provider_configured);
  runServerReady = config.provider_configured && config.page_data_sharing_enabled;
  $("#start-run").disabled = !runServerReady;
  $("#run-limit").textContent = !config.provider_configured
    ? "Configure a provider, model, credential, and token pricing on the server before starting."
    : !config.page_data_sharing_enabled
      ? "Enable ALLOW_PAGE_DATA_TO_LLM on the server and confirm below for this run."
      : config.mutating_actions_enabled
        ? "Server is ready; mutating clicks still require both per-run consent and the checkbox below."
        : "Server is ready for read-only exploration; mutating actions are disabled server-side.";
}

async function loadRuns() {
  const { runs } = await api("/api/runs");
  $("#stat-run").textContent = runs.length ? runs[0].status.replaceAll("_", " ") : "—";
  const active = runs.find((run) => ["queued", "running"].includes(run.status));
  if (active) {
    activeRunId = active.id;
    await refreshRun(active.id);
  }
}

async function refreshRun(id) {
  const data = await api(`/api/runs/${encodeURIComponent(id)}`);
  const panel = $("#run-progress");
  panel.classList.remove("hidden");
  const state = data.state || {};
  const lines = [
    `Status: ${data.status}`,
    `Steps: ${state.steps_taken || 0} · Tokens: ${state.tokens_used || 0} · Estimated cost: $${Number(state.cost_usd || 0).toFixed(6)}`,
  ];
  if (data.error) lines.push(`Error: ${data.error}`);
  const recent = (state.trace_steps || []).slice(-4).map((step) => `${step.action.name || step.action}: ${step.actual_result}`).join("\n");
  panel.replaceChildren(element("strong", `Run ${data.status.replaceAll("_", " ")}`), element("div", lines.join("\n"), "run-summary"));
  if (recent) panel.append(element("pre", recent));
  if (!["queued", "running"].includes(data.status)) {
    $("#start-run").disabled = !runServerReady;
    activeRunId = null;
    await loadTraces();
    notify(`Run finished: ${data.status.replaceAll("_", " ")}`, data.status === "failed");
  }
}

async function submitRun(event) {
  event.preventDefault();
  const button = $("#start-run");
  button.disabled = true;
  try {
    const result = await api("/api/runs", {
      method: "POST",
      body: JSON.stringify({
        url: $("#target-url").value.trim(),
        story: $("#qa-story").value.trim(),
        headless: true,
        confirm_page_data_sharing: $("#share-consent").checked,
        confirm_mutating_actions: $("#mutate-consent").checked,
      }),
    });
    activeRunId = result.id;
    $("#run-progress").classList.remove("hidden");
    notify("Run queued. Progress will update here.");
    await refreshRun(result.id);
    await loadRuns();
  } catch (error) {
    button.disabled = false;
    notify(error.message, true);
  }
}

async function generateReport(allView) {
  const id = selectedTraceId;
  if (!id) return notify("Select a trace first.", true);
  try {
    const result = await api("/api/reports", { method: "POST", body: JSON.stringify({ trace_id: id }) });
    const output = $(`#trace-output${allView ? "-all" : ""}`);
    output.textContent = result.markdown;
    output.classList.remove("hidden");
    downloadText(`${id}.md`, result.markdown, "text/markdown");
    notify("Report generated and downloaded.");
  } catch (error) { notify(error.message, true); }
}

async function exportTrace(allView) {
  const id = selectedTraceId;
  if (!id) return notify("Select a trace first.", true);
  const baseUrl = window.prompt("Optional staging base URL for relative trace URLs:", "");
  if (baseUrl === null) return;
  try {
    const result = await api("/api/exports", { method: "POST", body: JSON.stringify({ trace_id: id, base_url: baseUrl || null }) });
    downloadText(`${id}.spec.ts`, result.source, "text/typescript");
    notify("Verified Playwright spec generated and downloaded.");
  } catch (error) { notify(error.message, true); }
}

async function indexDocument(event) {
  event.preventDefault();
  try {
    let metadata;
    try { metadata = JSON.parse($("#doc-metadata").value || "{}"); }
    catch { throw new Error("Metadata must be valid JSON."); }
    const result = await api("/api/rag/documents", {
      method: "POST",
      body: JSON.stringify({ document_id: $("#doc-id").value, content: $("#doc-content").value, metadata }),
    });
    notify(`Indexed ${result.chunks_indexed} chunk(s) locally.`);
    $("#stat-rag").textContent = "INDEXED";
    $("#knowledge-form").reset();
    $("#doc-metadata").value = "{}";
  } catch (error) { notify(error.message, true); }
}

async function searchKnowledge(event) {
  event.preventDefault();
  try {
    const data = await api(`/api/rag/search?q=${encodeURIComponent($("#rag-query").value)}`);
    const results = $("#rag-results");
    results.replaceChildren();
    if (!data.results.length) results.append(element("p", "No matching indexed context.", "muted"));
    data.results.forEach((item) => {
      const card = element("article", undefined, "result-card");
      card.append(element("h3", item.document_id), element("p", item.content));
      card.append(element("small", `Lexical relevance ${item.score.toFixed(3)} · ${JSON.stringify(item.metadata)}`));
      results.append(card);
    });
  } catch (error) { notify(error.message, true); }
}

async function submitEvaluation(event) {
  event.preventDefault();
  try {
    let dataset;
    let runs;
    try {
      dataset = JSON.parse($("#dataset-json").value);
      runs = JSON.parse($("#runs-json").value);
    } catch { throw new Error("Both evaluation fields must contain valid JSON."); }
    const result = await api("/api/evaluations", { method: "POST", body: JSON.stringify({ dataset, runs }) });
    notify("Comparison saved from the supplied measured runs.");
    $("#evaluation-form").reset();
    await loadEvaluations();
    showEvaluation(result.comparison);
  } catch (error) { notify(error.message, true); }
}

function showEvaluation(comparison) {
  const list = $("#evaluation-results");
  const card = element("article", undefined, "result-card");
  card.append(element("h3", `${comparison.scenario_count} scenarios · ${comparison.agents.length} agents`));
  comparison.agents.forEach((agent) => {
    const detect = agent.detection_rate === null ? "N/A" : `${(agent.detection_rate * 100).toFixed(1)}%`;
    const falsePositive = agent.false_positive_rate === null ? "N/A" : `${(agent.false_positive_rate * 100).toFixed(1)}%`;
    card.append(element("p", `${agent.agent}: detection ${detect}, false positives ${falsePositive}, ${agent.avg_latency_ms} ms, $${agent.token_cost_usd}`));
  });
  list.prepend(card);
}

async function loadEvaluations() {
  const { evaluations } = await api("/api/evaluations");
  $("#stat-evals").textContent = String(evaluations.length);
  const list = $("#evaluation-results");
  list.replaceChildren();
  if (!evaluations.length) list.append(element("p", "No comparisons yet. Supply a verified dataset and measured runs above.", "muted"));
  evaluations.forEach((item) => {
    const card = element("article", undefined, "result-card");
    card.append(element("h3", `${item.scenario_count} scenarios · ${item.id}`));
    item.agents.forEach((agent) => {
      const detection = agent.detection_rate === null ? "N/A" : `${(agent.detection_rate * 100).toFixed(1)}%`;
      const fp = agent.false_positive_rate === null ? "N/A" : `${(agent.false_positive_rate * 100).toFixed(1)}%`;
      card.append(element("p", `${agent.agent}: detection ${detection}, false positives ${fp}, ${agent.avg_latency_ms} ms, $${agent.token_cost_usd}`));
    });
    list.append(card);
  });
}

$$(".nav-item").forEach((button) => button.addEventListener("click", () => setView(button.dataset.view)));
$$("[data-open-view]").forEach((button) => button.addEventListener("click", () => setView(button.dataset.openView)));
$("#run-form").addEventListener("submit", submitRun);
$("#knowledge-form").addEventListener("submit", indexDocument);
$("#search-form").addEventListener("submit", searchKnowledge);
$("#evaluation-form").addEventListener("submit", submitEvaluation);
$("#refresh-traces").addEventListener("click", () => loadTraces().catch((error) => notify(error.message, true)));
$("#refresh-evaluations").addEventListener("click", () => loadEvaluations().catch((error) => notify(error.message, true)));
$("#make-report").addEventListener("click", () => generateReport(false));
$("#make-export").addEventListener("click", () => exportTrace(false));
$("#make-report-all").addEventListener("click", () => generateReport(true));
$("#make-export-all").addEventListener("click", () => exportTrace(true));

Promise.all([loadConfig(), loadTraces(), loadRuns(), loadEvaluations()])
  .catch((error) => { $("#backend-status").textContent = "Backend connection error"; notify(error.message, true); });
setInterval(() => {
  if (activeRunId) refreshRun(activeRunId).catch((error) => notify(error.message, true));
}, 1500);
