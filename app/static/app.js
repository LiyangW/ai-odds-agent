const state = {
  sessionId: null,
  chatMessages: [],
  isStreaming: false,
  modelName: null,
};

const runBriefingButton = document.getElementById("run-briefing-button");
const briefingOutput = document.getElementById("briefing-output");
const traceOutput = document.getElementById("trace-output");
const snapshotOutput = document.getElementById("snapshot-output");
const providerPill = document.getElementById("provider-pill");
const statusText = document.getElementById("status-text");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const chatOutput = document.getElementById("chat-output");
const chatSubmitButton = document.getElementById("chat-submit-button");
const modelSelect = document.getElementById("model-select");
const modelSummary = document.getElementById("model-summary");

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderInlineMarkdown(text) {
  const codeSegments = [];
  let rendered = escapeHtml(text).replace(/`([^`]+)`/g, (_, code) => {
    const placeholder = `@@CODE_SEGMENT_${codeSegments.length}@@`;
    codeSegments.push(`<code>${code}</code>`);
    return placeholder;
  });

  rendered = rendered.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    (_, label, href) => `<a href="${href}" target="_blank" rel="noreferrer">${label}</a>`,
  );
  rendered = rendered.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  rendered = rendered.replace(/__([^_]+)__/g, "<strong>$1</strong>");
  rendered = rendered.replace(/(^|[\s(])\*([^*]+)\*(?=$|[\s).,!?;:])/g, "$1<em>$2</em>");
  rendered = rendered.replace(/(^|[\s(])_([^_]+)_(?=$|[\s).,!?;:])/g, "$1<em>$2</em>");

  for (const [index, segment] of codeSegments.entries()) {
    rendered = rendered.replace(`@@CODE_SEGMENT_${index}@@`, segment);
  }
  return rendered;
}

function renderMarkdown(markdown) {
  const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
  const html = [];
  let listType = null;
  let paragraphLines = [];
  let quoteLines = [];
  let codeLines = [];
  let inCodeBlock = false;

  function flushParagraph() {
    if (!paragraphLines.length) {
      return;
    }
    html.push(`<p>${renderInlineMarkdown(paragraphLines.join(" "))}</p>`);
    paragraphLines = [];
  }

  function flushList() {
    if (!listType) {
      return;
    }
    html.push(`</${listType}>`);
    listType = null;
  }

  function flushQuote() {
    if (!quoteLines.length) {
      return;
    }
    html.push(`<blockquote>${renderMarkdown(quoteLines.join("\n"))}</blockquote>`);
    quoteLines = [];
  }

  function flushCodeBlock() {
    if (!codeLines.length) {
      html.push("<pre><code></code></pre>");
      return;
    }
    html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
    codeLines = [];
  }

  function flushAll() {
    flushParagraph();
    flushList();
    flushQuote();
  }

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();

    if (inCodeBlock) {
      if (trimmed.startsWith("```")) {
        flushCodeBlock();
        inCodeBlock = false;
      } else {
        codeLines.push(rawLine);
      }
      continue;
    }

    if (trimmed.startsWith("```")) {
      flushAll();
      inCodeBlock = true;
      codeLines = [];
      continue;
    }

    if (!trimmed) {
      flushAll();
      continue;
    }

    if (trimmed.startsWith(">")) {
      flushParagraph();
      flushList();
      quoteLines.push(trimmed.replace(/^>\s?/, ""));
      continue;
    }

    if (quoteLines.length) {
      flushQuote();
    }

    const headingMatch = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (headingMatch) {
      flushParagraph();
      flushList();
      const level = headingMatch[1].length;
      html.push(`<h${level}>${renderInlineMarkdown(headingMatch[2])}</h${level}>`);
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      flushAll();
      html.push("<hr />");
      continue;
    }

    const unorderedMatch = trimmed.match(/^[-*+]\s+(.*)$/);
    if (unorderedMatch) {
      flushParagraph();
      if (listType && listType !== "ul") {
        flushList();
      }
      if (!listType) {
        listType = "ul";
        html.push("<ul>");
      }
      html.push(`<li>${renderInlineMarkdown(unorderedMatch[1])}</li>`);
      continue;
    }

    const orderedMatch = trimmed.match(/^\d+\.\s+(.*)$/);
    if (orderedMatch) {
      flushParagraph();
      if (listType && listType !== "ol") {
        flushList();
      }
      if (!listType) {
        listType = "ol";
        html.push("<ol>");
      }
      html.push(`<li>${renderInlineMarkdown(orderedMatch[1])}</li>`);
      continue;
    }

    if (listType) {
      flushList();
    }

    paragraphLines.push(trimmed);
  }

  if (inCodeBlock) {
    flushCodeBlock();
  }
  flushAll();

  return html.join("");
}

function setStatus(message) {
  statusText.textContent = message;
}

function selectedModelSummary() {
  if (!modelSelect) {
    return "";
  }
  return modelSelect.selectedOptions[0]?.dataset.summary || "";
}

function syncSelectedModel(modelName) {
  if (!modelSelect || !modelName) {
    return;
  }
  modelSelect.value = modelName;
  state.modelName = modelName;
  const summary = selectedModelSummary();
  modelSummary.textContent = summary
    ? `${summary} Ordered from weaker/faster to stronger.`
    : "Ordered from weaker/faster to stronger.";
}

function updateChatControls() {
  chatSubmitButton.disabled = state.isStreaming || !state.sessionId;
  chatInput.disabled = state.isStreaming || !state.sessionId;
}

function renderMessageContent(message) {
  if (!message.content && message.pending) {
    return `<p>Thinking<span class="typing-cursor"></span></p>`;
  }
  return renderMarkdown(message.content || "");
}

function renderChatMessages() {
  if (!state.chatMessages.length) {
    chatOutput.className = "chat-thread empty-state";
    chatOutput.textContent =
      "Run a briefing, then start a conversation. Messages will stay here as you continue asking questions.";
    return;
  }

  chatOutput.className = "chat-thread";
  chatOutput.innerHTML = state.chatMessages
    .map(
      (message) => `
        <article class="chat-message ${message.role}">
          <div class="chat-role">${message.role === "user" ? "You" : "Agent"}</div>
          <div class="chat-bubble ${message.pending ? "pending" : ""}">
            ${renderMessageContent(message)}
          </div>
        </article>
      `,
    )
    .join("");
  chatOutput.scrollTop = chatOutput.scrollHeight;
}

function syncChatHistory(chatHistory) {
  state.chatMessages = (chatHistory || []).map((message) => ({
    role: message.role,
    content: message.content,
    pending: false,
  }));
  renderChatMessages();
}

function safeParseJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function titleCaseWords(text) {
  return String(text || "")
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function humanizeToolName(name) {
  return titleCaseWords(String(name || "tool").replaceAll("_", " "));
}

function formatCompactNumber(value, { digits = 2, signed = false } = {}) {
  const numericValue = Number(value);
  if (!Number.isFinite(numericValue)) {
    return String(value);
  }

  const rounded = Number(numericValue.toFixed(digits));
  const prefix = signed && rounded > 0 ? "+" : "";
  return `${prefix}${String(rounded).replace(/\.0+$|(\.\d*[1-9])0+$/, "$1")}`;
}

function formatPercent(value) {
  return `${formatCompactNumber(value)}%`;
}

function formatOdds(value) {
  return formatCompactNumber(value, { signed: true });
}

function formatMetricValue(key, value) {
  if (value == null) {
    return "None";
  }
  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }
  if (typeof value === "number") {
    if (key.includes("odds")) {
      return formatOdds(value);
    }
    if (
      key.endsWith("_pct")
      || key.includes("probability")
      || key.includes("margin")
      || key.includes("confidence")
    ) {
      return formatPercent(value);
    }
    return formatCompactNumber(value);
  }
  if (Array.isArray(value)) {
    return `${value.length} items`;
  }
  if (typeof value === "object") {
    return `${Object.keys(value).length} fields`;
  }
  return String(value);
}

function renderArgumentChips(argumentsObject) {
  const entries = Object.entries(argumentsObject || {});
  if (!entries.length) {
    return '<p class="trace-empty-value">No tool arguments.</p>';
  }

  return `
    <ul class="trace-chip-list">
      ${entries
        .map(
          ([key, value]) => `
            <li class="trace-chip">
              <span class="trace-chip-label">${escapeHtml(titleCaseWords(key.replaceAll("_", " ")))}</span>
              <span class="trace-chip-value">${escapeHtml(formatMetricValue(key, value))}</span>
            </li>
          `,
        )
        .join("")}
    </ul>
  `;
}

function buildTraceSummary(trace, parsedResult) {
  const toolName = trace.tool_name;
  const argumentCount = Object.keys(trace.arguments || {}).length;
  const metaBits = [`${argumentCount} arg${argumentCount === 1 ? "" : "s"}`];
  const highlights = [];
  let headline = "Tool executed successfully.";

  if (parsedResult && typeof parsedResult === "object" && !Array.isArray(parsedResult)) {
    metaBits.push(`${Object.keys(parsedResult).length} field${Object.keys(parsedResult).length === 1 ? "" : "s"}`);
  }

  if (toolName === "local_deterministic_fallback") {
    const overview = parsedResult?.overview || {};
    headline = `Used local deterministic mode for ${parsedResult?.mode || "this request"}.`;
    if (overview.game_count != null && overview.sportsbook_count != null) {
      highlights.push(`Slate: ${overview.game_count} games across ${overview.sportsbook_count} books`);
    }
    if (parsedResult?.question) {
      highlights.push(`Question: ${parsedResult.question}`);
    }
    if (parsedResult?.llm_error) {
      highlights.push(`LLM error: ${parsedResult.llm_error}`);
    }
  } else if (toolName === "list_games") {
    const games = parsedResult?.games || [];
    headline = `${games.length} games loaded for the current slate.`;
    if (games[0]?.matchup) {
      highlights.push(`First matchup: ${games[0].matchup}`);
    }
    if (games[games.length - 1]?.matchup && games.length > 1) {
      highlights.push(`Last matchup: ${games[games.length - 1].matchup}`);
    }
  } else if (toolName === "get_market_overview") {
    const overview = parsedResult?.overview || {};
    headline = `${overview.game_count ?? 0} games across ${overview.sportsbook_count ?? 0} sportsbooks in the current slate.`;
    if (overview.flagged_anomaly_count != null) {
      highlights.push(`${overview.flagged_anomaly_count} anomalies flagged`);
    }
    if (overview.value_opportunity_count != null) {
      highlights.push(`${overview.value_opportunity_count} value spots`);
    }
    if (overview.arbitrage_count != null) {
      highlights.push(`${overview.arbitrage_count} arbitrage spots`);
    }
    if (overview.sharpest_book) {
      highlights.push(`Sharpest book: ${overview.sharpest_book}`);
    }
  } else if (toolName === "list_flagged_anomalies") {
    const anomalies = parsedResult?.anomalies || [];
    const top = anomalies[0];
    headline = anomalies.length ? `${anomalies.length} anomalies matched the request.` : "No anomalies were returned.";
    if (top?.sportsbook && top?.type) {
      highlights.push(`Top issue: ${top.sportsbook} ${titleCaseWords(String(top.type).replaceAll("_", " "))}`);
    }
    if (top?.matchup) {
      highlights.push(`Game: ${top.matchup}`);
    }
    if (top?.confidence != null) {
      highlights.push(`Confidence: ${formatCompactNumber(top.confidence)}`);
    }
  } else if (toolName === "list_value_opportunities") {
    const opportunities = parsedResult?.value_opportunities || [];
    const best = opportunities[0];
    headline = opportunities.length ? `${opportunities.length} value opportunities found.` : "No value opportunities found.";
    if (best?.sportsbook && best?.side) {
      highlights.push(`Best book: ${best.sportsbook} on ${best.side}`);
    }
    if (best?.odds != null && best?.consensus_fair_odds != null) {
      highlights.push(`Market ${formatOdds(best.odds)} vs fair ${formatOdds(best.consensus_fair_odds)}`);
    }
    if (best?.edge_pct != null) {
      highlights.push(`Edge: ${formatPercent(best.edge_pct)}`);
    }
  } else if (toolName === "list_sportsbook_rankings") {
    const rankings = parsedResult?.sportsbook_rankings || [];
    const top = rankings[0];
    const bottom = rankings[rankings.length - 1];
    headline = `${rankings.length} sportsbooks ranked by vig and reliability.`;
    if (top?.sportsbook) {
      highlights.push(`Top ranked: ${top.sportsbook}`);
    }
    if (bottom?.sportsbook && bottom?.sportsbook !== top?.sportsbook) {
      highlights.push(`Lowest ranked: ${bottom.sportsbook}`);
    }
    if (top?.quality_score != null) {
      highlights.push(`Best quality: ${formatCompactNumber(top.quality_score)}`);
    }
    if (bottom?.quality_score != null) {
      highlights.push(`Lowest quality: ${formatCompactNumber(bottom.quality_score)}`);
    }
  } else if (toolName === "get_game_analysis") {
    const homeTeam = parsedResult?.home_team;
    const awayTeam = parsedResult?.away_team;
    const consensus = parsedResult?.consensus_moneyline || {};
    const homeFairOdds = homeTeam ? consensus[homeTeam]?.fair_odds : null;
    const awayFairOdds = awayTeam ? consensus[awayTeam]?.fair_odds : null;
    headline = parsedResult?.matchup
      ? `${parsedResult.matchup} detailed analysis loaded.`
      : "Game analysis loaded.";
    if (homeTeam && homeFairOdds != null) {
      highlights.push(`${homeTeam}: fair ${formatOdds(homeFairOdds)}`);
    }
    if (awayTeam && awayFairOdds != null) {
      highlights.push(`${awayTeam}: fair ${formatOdds(awayFairOdds)}`);
    }
    if (parsedResult?.flags?.length) {
      highlights.push(`${parsedResult.flags.length} related flags`);
    }
    if (parsedResult?.arbitrage?.length) {
      highlights.push(`Arbitrage: ${formatPercent(parsedResult.arbitrage[0].profit_margin_pct)}`);
    }
  } else if (toolName === "explain_anomaly") {
    headline = parsedResult?.found
      ? `${parsedResult?.sportsbook || "This sportsbook"} anomaly explanation loaded.`
      : "No matching anomaly was found.";
    if (parsedResult?.game?.matchup) {
      highlights.push(`Game: ${parsedResult.game.matchup}`);
    }
    if (parsedResult?.anomaly?.type) {
      highlights.push(`Type: ${titleCaseWords(String(parsedResult.anomaly.type).replaceAll("_", " "))}`);
    }
    if (parsedResult?.anomaly?.confidence != null) {
      highlights.push(`Confidence: ${formatCompactNumber(parsedResult.anomaly.confidence)}`);
    }
  } else if (toolName === "compare_game_consensus") {
    const market = parsedResult?.market || "market";
    const books = parsedResult?.books || [];
    headline = parsedResult?.game?.matchup
      ? `${parsedResult.game.matchup} ${market} consensus compared across ${books.length} books.`
      : `${humanizeToolName(toolName)} executed.`;
    if (market === "moneyline" && parsedResult?.consensus) {
      const teams = Object.keys(parsedResult.consensus);
      if (teams[0]) {
        highlights.push(`${teams[0]} fair ${formatOdds(parsedResult.consensus[teams[0]].fair_odds)}`);
      }
      if (teams[1]) {
        highlights.push(`${teams[1]} fair ${formatOdds(parsedResult.consensus[teams[1]].fair_odds)}`);
      }
    } else if (market === "total" && parsedResult?.consensus?.line != null) {
      highlights.push(`Consensus total: ${formatCompactNumber(parsedResult.consensus.line)}`);
    } else if (market === "spread" && parsedResult?.consensus) {
      const teams = Object.keys(parsedResult.consensus);
      const firstTeam = teams.find((team) => parsedResult.consensus[team]?.line != null);
      if (firstTeam) {
        highlights.push(`${firstTeam} line ${formatCompactNumber(parsedResult.consensus[firstTeam].line, { signed: true })}`);
      }
    }
  } else if (toolName === "get_best_lines_for_game") {
    const best = parsedResult?.best || {};
    headline = parsedResult?.game?.matchup
      ? `Best ${parsedResult.market || "market"} prices for ${parsedResult.game.matchup}.`
      : `${humanizeToolName(toolName)} executed.`;
    for (const [label, details] of Object.entries(best)) {
      if (!details || typeof details !== "object") {
        continue;
      }
      const linePart = details.line != null ? ` ${formatCompactNumber(details.line, { signed: true })}` : "";
      const oddsPart = details.odds != null ? ` ${formatOdds(details.odds)}` : "";
      highlights.push(`${titleCaseWords(label.replaceAll("_", " "))}: ${details.sportsbook}${linePart}${oddsPart}`);
      if (highlights.length === 4) {
        break;
      }
    }
  } else if (toolName === "inspect_arbitrage") {
    headline = parsedResult?.exists
      ? `Arbitrage is available at ${formatPercent(parsedResult.profit_margin_pct)} margin.`
      : `No arbitrage. Best pair implies ${formatPercent(parsedResult?.combined_implied_probability_pct ?? 0)}.`;
    if (parsedResult?.best_pair?.home?.sportsbook && parsedResult?.best_pair?.home?.odds != null) {
      highlights.push(
        `Home: ${parsedResult.best_pair.home.sportsbook} ${formatOdds(parsedResult.best_pair.home.odds)}`,
      );
    }
    if (parsedResult?.best_pair?.away?.sportsbook && parsedResult?.best_pair?.away?.odds != null) {
      highlights.push(
        `Away: ${parsedResult.best_pair.away.sportsbook} ${formatOdds(parsedResult.best_pair.away.odds)}`,
      );
    }
    if (parsedResult?.game?.matchup) {
      highlights.push(`Game: ${parsedResult.game.matchup}`);
    }
  } else if (Array.isArray(parsedResult)) {
    headline = `${parsedResult.length} items returned.`;
  } else if (parsedResult && typeof parsedResult === "object") {
    const scalarHighlights = Object.entries(parsedResult)
      .filter(([, value]) => value == null || ["string", "number", "boolean"].includes(typeof value))
      .slice(0, 4)
      .map(([key, value]) => `${titleCaseWords(key.replaceAll("_", " "))}: ${formatMetricValue(key, value)}`);
    if (scalarHighlights.length) {
      headline = `Returned ${scalarHighlights.length} primary fields.`;
      highlights.push(...scalarHighlights);
    }
  }

  return {
    headline,
    highlights: highlights.slice(0, 4),
    meta: metaBits.join(" • "),
  };
}

function renderTrace(toolTrace) {
  if (!toolTrace || toolTrace.length === 0) {
    traceOutput.classList.add("empty-state");
    traceOutput.textContent = "No tool activity recorded for this response.";
    return;
  }

  traceOutput.classList.remove("empty-state");
  traceOutput.innerHTML = `
    <div class="trace-overview">
      <p class="trace-overview-eyebrow">Execution Path</p>
      <p class="trace-overview-title">${toolTrace.length} tool call${toolTrace.length === 1 ? "" : "s"} captured</p>
      <p class="trace-overview-note">Summaries are shown first. Raw arguments and JSON payloads stay collapsed until you open them.</p>
    </div>
    ${toolTrace
      .map((trace, index) => {
        const renderedArguments = JSON.stringify(trace.arguments ?? {}, null, 2) || "{}";
        const renderedResult = trace.result_json || trace.result_preview || "";
        const parsedResult = safeParseJson(renderedResult);
        const summary = buildTraceSummary(trace, parsedResult);

        return `
          <details class="trace-card trace-item">
            <summary class="trace-summary">
              <span class="trace-step-badge">${String(index + 1).padStart(2, "0")}</span>
              <div class="trace-summary-copy">
                <div class="trace-summary-title-row">
                  <strong>${escapeHtml(humanizeToolName(trace.tool_name))}</strong>
                  <span class="trace-summary-meta">${escapeHtml(summary.meta)}</span>
                </div>
                <p class="trace-summary-headline">${escapeHtml(summary.headline)}</p>
              </div>
              <span class="trace-summary-toggle">Open</span>
            </summary>
            <div class="trace-body">
              ${renderArgumentChips(trace.arguments)}
              ${
                summary.highlights.length
                  ? `
                    <ul class="trace-highlight-list">
                      ${summary.highlights
                        .map((item) => `<li class="trace-highlight">${escapeHtml(item)}</li>`)
                        .join("")}
                    </ul>
                  `
                  : ""
              }
              <details class="trace-raw">
                <summary>View raw arguments and payload</summary>
                <div class="trace-raw-grid">
                  <section class="trace-raw-section">
                    <div class="trace-raw-label">Arguments</div>
                    <pre>${escapeHtml(renderedArguments)}</pre>
                  </section>
                  <section class="trace-raw-section">
                    <div class="trace-raw-label">${trace.result_truncated ? "Full payload" : "Payload"}</div>
                    <pre>${escapeHtml(renderedResult)}</pre>
                  </section>
                </div>
              </details>
            </div>
          </details>
        `;
      })
      .join("")}
  `;
}

function renderSnapshot(analysis) {
  const overview = analysis.overview;
  snapshotOutput.classList.remove("empty-state");
  snapshotOutput.innerHTML = `
    <div class="snapshot-card">
      <span>Games</span>
      <strong>${overview.game_count}</strong>
    </div>
    <div class="snapshot-card">
      <span>Sportsbooks</span>
      <strong>${overview.sportsbook_count}</strong>
    </div>
    <div class="snapshot-card">
      <span>Anomalies</span>
      <strong>${overview.flagged_anomaly_count}</strong>
    </div>
    <div class="snapshot-card">
      <span>Value Spots</span>
      <strong>${overview.value_opportunity_count}</strong>
    </div>
    <div class="snapshot-card">
      <span>Arbitrage</span>
      <strong>${overview.arbitrage_count}</strong>
    </div>
    <div class="snapshot-card">
      <span>Sharpest Book</span>
      <strong>${escapeHtml(overview.sharpest_book || "N/A")}</strong>
    </div>
  `;
}

async function runBriefing() {
  runBriefingButton.disabled = true;
  const selectedModel = modelSelect?.value || null;
  if (selectedModel) {
    syncSelectedModel(selectedModel);
  }
  setStatus(
    selectedModel
      ? `Running the daily analysis with ${selectedModel}...`
      : "Running the daily analysis...",
  );

  try {
    const response = await fetch("/api/briefing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_name: selectedModel }),
    });
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "Failed to generate briefing.");
    }

    state.sessionId = payload.session_id;
    state.modelName = payload.model_name || selectedModel;
    syncSelectedModel(state.modelName);
    providerPill.textContent = payload.provider;
    briefingOutput.classList.remove("empty-state");
    briefingOutput.innerHTML = renderMarkdown(payload.briefing_markdown);
    renderTrace(payload.tool_trace);
    renderSnapshot(payload.analysis);
    syncChatHistory(payload.chat_history || []);
    if (payload.llm_error) {
      setStatus(`LLM unavailable, using local deterministic mode. ${payload.llm_error}`);
    } else {
      setStatus(
        payload.used_llm
          ? `Briefing complete with ${state.modelName}.`
          : `Briefing complete with local deterministic mode (${state.modelName}).`,
      );
    }
  } catch (error) {
    setStatus(error.message);
  } finally {
    runBriefingButton.disabled = false;
    updateChatControls();
  }
}

async function consumeNdjsonStream(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });

    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      if (!line.trim()) {
        continue;
      }
      onEvent(JSON.parse(line));
    }

    if (done) {
      break;
    }
  }

  if (buffer.trim()) {
    onEvent(JSON.parse(buffer));
  }
}

async function submitQuestion(event) {
  event.preventDefault();

  if (!state.sessionId) {
    setStatus("Generate a briefing before asking follow-up questions.");
    return;
  }

  if (state.isStreaming) {
    return;
  }

  const question = chatInput.value.trim();
  if (!question) {
    setStatus("Enter a question before submitting.");
    return;
  }

  const pendingAssistantMessage = {
    role: "assistant",
    content: "",
    pending: true,
  };

  state.chatMessages = [
    ...state.chatMessages,
    {
      role: "user",
      content: question,
      pending: false,
    },
    pendingAssistantMessage,
  ];
  renderChatMessages();
  chatInput.value = "";
  state.isStreaming = true;
  updateChatControls();
  setStatus("Streaming follow-up answer...");

  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: state.sessionId,
        question,
      }),
    });

    if (!response.ok) {
      const payload = await response.json();
      throw new Error(payload.error || "Failed to answer question.");
    }

    await consumeNdjsonStream(response, (eventPayload) => {
      if (eventPayload.type === "start") {
        if (eventPayload.provider) {
          providerPill.textContent = eventPayload.provider;
        }
        if (eventPayload.used_llm === true) {
          setStatus("Streaming follow-up answer...");
        } else if (eventPayload.used_llm === false) {
          setStatus("Streaming deterministic answer...");
        } else {
          setStatus("Thinking through follow-up question...");
        }
        return;
      }

      if (eventPayload.type === "delta") {
        pendingAssistantMessage.content += eventPayload.content;
        renderChatMessages();
        return;
      }

      if (eventPayload.type === "done") {
        pendingAssistantMessage.pending = false;
        pendingAssistantMessage.content = eventPayload.answer;
        syncChatHistory(eventPayload.chat_history || state.chatMessages);
        renderTrace(eventPayload.tool_trace || []);
        providerPill.textContent = eventPayload.provider;
        if (eventPayload.model_name) {
          syncSelectedModel(eventPayload.model_name);
        }
        if (eventPayload.llm_error) {
          setStatus(`LLM unavailable, using local deterministic mode. ${eventPayload.llm_error}`);
        } else {
          setStatus(
            eventPayload.used_llm
              ? `Follow-up answer complete with ${state.modelName || "the selected model"}.`
              : `Follow-up answer complete with local deterministic mode (${state.modelName || "selected model"}).`,
          );
        }
      }
    });
  } catch (error) {
    pendingAssistantMessage.pending = false;
    pendingAssistantMessage.content = `Error: ${error.message}`;
    renderChatMessages();
    setStatus(error.message);
  } finally {
    state.isStreaming = false;
    updateChatControls();
    chatInput.focus();
  }
}

runBriefingButton.addEventListener("click", runBriefing);
chatForm.addEventListener("submit", submitQuestion);
if (modelSelect) {
  syncSelectedModel(modelSelect.value);
  modelSelect.addEventListener("change", () => syncSelectedModel(modelSelect.value));
}
renderChatMessages();
updateChatControls();
