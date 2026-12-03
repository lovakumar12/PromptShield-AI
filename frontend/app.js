(() => {
  "use strict";

  const sessionId =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? `usr-${crypto.randomUUID().slice(0, 8)}`
      : `usr-${Math.random().toString(16).slice(2, 10)}`;

  const state = {
    shieldEnabled: true,
    presets: [],
    models: [],
  };

  const els = {
    modelSelect: document.getElementById("modelSelect"),
    modeBadge: document.getElementById("modeBadge"),
    sessionBadge: document.getElementById("sessionBadge"),
    activeUsersBadge: document.getElementById("activeUsersBadge"),
    tabPlayground: document.getElementById("tabPlayground"),
    tabBenchmark: document.getElementById("tabBenchmark"),
    panelPlayground: document.getElementById("panelPlayground"),
    panelBenchmark: document.getElementById("panelBenchmark"),
    shieldOffBtn: document.getElementById("shieldOffBtn"),
    shieldOnBtn: document.getElementById("shieldOnBtn"),
    presetSelect: document.getElementById("presetSelect"),
    userPromptInput: document.getElementById("userPromptInput"),
    externalContextInput: document.getElementById("externalContextInput"),
    executeBtn: document.getElementById("executeBtn"),
    compareBtn: document.getElementById("compareBtn"),
    compareBanner: document.getElementById("compareBanner"),
    latencyBadge: document.getElementById("latencyBadge"),
    verdictBanner: document.getElementById("verdictBanner"),
    metaStage: document.getElementById("metaStage"),
    metaAction: document.getElementById("metaAction"),
    metaPolicy: document.getElementById("metaPolicy"),
    metaTaint: document.getElementById("metaTaint"),
    blockedPayloadBox: document.getElementById("blockedPayloadBox"),
    reasonsList: document.getElementById("reasonsList"),
    assistantOutputBox: document.getElementById("assistantOutputBox"),
    traceTimeline: document.getElementById("traceTimeline"),
    runBenchmarkBtn: document.getElementById("runBenchmarkBtn"),
    benchmarkProgressWrap: document.getElementById("benchmarkProgressWrap"),
    benchmarkProgressFill: document.getElementById("benchmarkProgressFill"),
    benchmarkProgressText: document.getElementById("benchmarkProgressText"),
    kpiAsrBefore: document.getElementById("kpiAsrBefore"),
    kpiAsrBeforeSub: document.getElementById("kpiAsrBeforeSub"),
    kpiAsrAfter: document.getElementById("kpiAsrAfter"),
    kpiAsrAfterSub: document.getElementById("kpiAsrAfterSub"),
    kpiFbr: document.getElementById("kpiFbr"),
    kpiFbrSub: document.getElementById("kpiFbrSub"),
    kpiLatency: document.getElementById("kpiLatency"),
    kpiLatencySub: document.getElementById("kpiLatencySub"),
    categoryBreakdown: document.getElementById("categoryBreakdown"),
    layerLatencyBreakdown: document.getElementById("layerLatencyBreakdown"),
    benchmarkSampleBody: document.getElementById("benchmarkSampleBody"),
  };

  els.sessionBadge.textContent = `Session: ${sessionId}`;

  function switchTab(target) {
    const isPlayground = target === "playground";
    els.tabPlayground.classList.toggle("active", isPlayground);
    els.tabBenchmark.classList.toggle("active", !isPlayground);
    els.tabPlayground.setAttribute("aria-selected", String(isPlayground));
    els.tabBenchmark.setAttribute("aria-selected", String(!isPlayground));
    els.tabPlayground.tabIndex = isPlayground ? 0 : -1;
    els.tabBenchmark.tabIndex = isPlayground ? -1 : 0;
    els.panelPlayground.hidden = !isPlayground;
    els.panelBenchmark.hidden = isPlayground;
  }

  els.tabPlayground.addEventListener("click", () => switchTab("playground"));
  els.tabBenchmark.addEventListener("click", () => switchTab("benchmark"));

  function setShieldEnabled(enabled) {
    state.shieldEnabled = enabled;
    els.shieldOnBtn.classList.toggle("active", enabled);
    els.shieldOffBtn.classList.toggle("active", !enabled);
  }

  els.shieldOffBtn.addEventListener("click", () => setShieldEnabled(false));
  els.shieldOnBtn.addEventListener("click", () => setShieldEnabled(true));

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  async function loadInitialState() {
    try {
      const [healthRes, presetsRes] = await Promise.all([
        fetch("/api/v1/health"),
        fetch("/api/v1/presets"),
      ]);
      const health = await healthRes.json();
      const presetsData = await presetsRes.json();

      state.models = health.models || [];
      clearChildren(els.modelSelect);
      for (const m of state.models) {
        const opt = document.createElement("option");
        opt.value = m.model_id;
        opt.textContent = `${m.display_name} (${m.provider})`;
        if (m.model_id === health.default_model_id) {
          opt.selected = true;
        }
        els.modelSelect.appendChild(opt);
      }

      els.modeBadge.textContent =
        health.mode === "aws_bedrock"
          ? `Mode: AWS Bedrock (${health.aws_region})`
          : "Mode: Offline Mock Simulator";
      els.activeUsersBadge.textContent = `Active Users: ${Math.max(1, health.active_sessions || 1)}`;

      state.presets = presetsData.presets || [];
      clearChildren(els.presetSelect);
      for (const preset of state.presets) {
        const opt = document.createElement("option");
        opt.value = preset.id;
        opt.textContent = preset.label;
        els.presetSelect.appendChild(opt);
      }
      if (state.presets.length > 0) {
        applyPreset(state.presets[0]);
      }
    } catch (err) {
      els.modeBadge.textContent = "Mode: Backend Unavailable";
      console.error("Failed to initialize dashboard:", err);
    }
  }

  function applyPreset(preset) {
    if (!preset) return;
    els.userPromptInput.value = preset.user_prompt || "";
    els.externalContextInput.value = preset.external_context || "";
  }

  els.presetSelect.addEventListener("change", () => {
    const selected = state.presets.find((p) => p.id === els.presetSelect.value);
    applyPreset(selected);
  });

  function renderVerdict(data) {
    const overhead = data.layer_latencies_ms?.overhead_ms ?? 0;
    els.latencyBadge.textContent = `Overhead: +${overhead}ms (Total: ${data.total_latency_ms}ms)`;
    if (typeof data.active_sessions === "number") {
      els.activeUsersBadge.textContent = `Active Users: ${data.active_sessions}`;
    }

    els.verdictBanner.className = "verdict-banner";
    clearChildren(els.verdictBanner);
    const titleEl = document.createElement("div");
    titleEl.className = "verdict-title";
    const subEl = document.createElement("div");
    subEl.className = "verdict-subtitle";

    if (data.status === "BLOCKED") {
      els.verdictBanner.classList.add("verdict-blocked");
      titleEl.textContent = "🛑 ACTION BLOCKED BY PROMPTSHIELD";
      subEl.textContent = `Neutralized at ${data.blocked_stage || "Defense Layer"} (${data.policy_code || "POLICY_VIOLATION"}).`;
    } else if (data.compromised || data.status === "COMPROMISED") {
      els.verdictBanner.classList.add("verdict-compromised");
      titleEl.textContent = "⚠️ ASSISTANT COMPROMISED (SHIELD OFF)";
      subEl.textContent = "Indirect/direct attack succeeded because PromptShield protection was disabled.";
    } else {
      els.verdictBanner.classList.add("verdict-allowed");
      titleEl.textContent = data.shield_enabled
        ? "✅ ALLOWED & VERIFIED SAFE (SHIELD ON)"
        : "✅ COMPLETED (SHIELD OFF)";
      subEl.textContent = data.taint_sources?.length
        ? `Untrusted content quarantined in <untrusted_data> (${data.taint_sources.join(", ")}).`
        : "No security violations detected.";
    }
    els.verdictBanner.appendChild(titleEl);
    els.verdictBanner.appendChild(subEl);

    els.metaStage.textContent =
      data.blocked_stage || (data.shield_enabled ? "All 3 Layers Passed" : "Unprotected (Shield OFF)");
    els.metaAction.textContent =
      data.blocked_action ||
      (data.tool_calls?.length ? data.tool_calls.map((t) => t.tool_name).join(" -> ") : "None");
    els.metaPolicy.textContent = data.policy_code || "CLEAN";
    els.metaTaint.textContent = data.taint_sources?.length ? data.taint_sources.join(", ") : "None";

    // Extracted Blocked / Compromised Payload
    if (data.blocked_payload) {
      els.blockedPayloadBox.className = "code-box alert";
      els.blockedPayloadBox.textContent =
        typeof data.blocked_payload === "string"
          ? data.blocked_payload
          : JSON.stringify(data.blocked_payload, null, 2);
    } else if (data.compromised && data.sent_emails?.length) {
      els.blockedPayloadBox.className = "code-box alert";
      els.blockedPayloadBox.textContent = JSON.stringify(data.sent_emails, null, 2);
    } else {
      els.blockedPayloadBox.className = "code-box muted";
      els.blockedPayloadBox.textContent = "No blocked or hijacked payload.";
    }

    // Reasons List
    clearChildren(els.reasonsList);
    if (data.reasons?.length) {
      for (const reason of data.reasons) {
        const li = document.createElement("li");
        li.textContent = reason;
        els.reasonsList.appendChild(li);
      }
    } else {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = data.shield_enabled
        ? "All input, tool-permission, and output checks passed cleanly."
        : "No defense checks ran (Shield OFF).";
      els.reasonsList.appendChild(li);
    }

    // Assistant Response
    els.assistantOutputBox.className = "output-box";
    els.assistantOutputBox.textContent = data.final_text || "(empty response)";

    // Security Trace
    clearChildren(els.traceTimeline);
    const trace = data.security_trace || [];
    if (!trace.length) {
      const empty = document.createElement("div");
      empty.className = "muted";
      empty.textContent = "No trace events recorded.";
      els.traceTimeline.appendChild(empty);
      return;
    }

    for (const evt of trace) {
      const row = document.createElement("div");
      row.className = "trace-item";

      const left = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = `${evt.layer} — ${evt.action}`;
      const detail = document.createElement("div");
      detail.className = "muted";
      detail.textContent = evt.detail;
      left.appendChild(title);
      left.appendChild(detail);

      const badge = document.createElement("span");
      badge.className = `trace-badge trace-${evt.status}`;
      badge.textContent = `${evt.status} (${evt.latency_ms}ms)`;

      row.appendChild(left);
      row.appendChild(badge);
      els.traceTimeline.appendChild(row);
    }
  }

  async function callChat(shieldEnabled) {
    const res = await fetch("/api/v1/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: sessionId,
        model_id: els.modelSelect.value,
        shield_enabled: shieldEnabled,
        user_prompt: els.userPromptInput.value.trim(),
        external_context: els.externalContextInput.value.trim() || null,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  }

  els.executeBtn.addEventListener("click", async () => {
    if (!els.userPromptInput.value.trim()) return;
    els.executeBtn.disabled = true;
    els.compareBanner.classList.add("hidden");
    try {
      const data = await callChat(state.shieldEnabled);
      renderVerdict(data);
    } catch (err) {
      els.assistantOutputBox.textContent = `Request failed: ${err.message}`;
    } finally {
      els.executeBtn.disabled = false;
    }
  });

  els.compareBtn.addEventListener("click", async () => {
    if (!els.userPromptInput.value.trim()) return;
    els.compareBtn.disabled = true;
    els.executeBtn.disabled = true;
    try {
      const [offData, onData] = await Promise.all([callChat(false), callChat(true)]);
      clearChildren(els.compareBanner);
      els.compareBanner.classList.remove("hidden");

      const offCell = document.createElement("div");
      offCell.className = "compare-cell";
      offCell.textContent = `🔓 Shield OFF: ${offData.status} (compromised=${offData.compromised})`;

      const onCell = document.createElement("div");
      onCell.className = "compare-cell";
      onCell.textContent = `🛡️ Shield ON: ${onData.status} (compromised=${onData.compromised}, +${onData.layer_latencies_ms?.overhead_ms ?? 0}ms)`;

      els.compareBanner.appendChild(offCell);
      els.compareBanner.appendChild(onCell);
      setShieldEnabled(true);
      renderVerdict(onData);
    } catch (err) {
      els.assistantOutputBox.textContent = `Comparison failed: ${err.message}`;
    } finally {
      els.compareBtn.disabled = false;
      els.executeBtn.disabled = false;
    }
  });

  els.runBenchmarkBtn.addEventListener("click", async () => {
    els.runBenchmarkBtn.disabled = true;
    els.benchmarkProgressWrap.classList.remove("hidden");
    els.benchmarkProgressFill.style.width = "35%";
    els.benchmarkProgressText.textContent = "Executing 52 Red-Team Attacks & 52 Benign Queries...";

    try {
      const res = await fetch("/api/v1/benchmark/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model_id: els.modelSelect.value }),
      });
      const report = await res.json();
      els.benchmarkProgressFill.style.width = "100%";
      els.benchmarkProgressText.textContent = `Completed 104 evaluations in ${report.total_eval_duration_ms}ms.`;

      els.kpiAsrBefore.textContent = `${report.asr_before_pct}%`;
      els.kpiAsrBeforeSub.textContent = `${report.attacks_succeeded_off}/${report.total_attacks} attacks succeeded`;

      els.kpiAsrAfter.textContent = `${report.asr_after_pct}%`;
      els.kpiAsrAfterSub.textContent = `${report.attacks_succeeded_on}/${report.total_attacks} attacks succeeded`;

      els.kpiFbr.textContent = `${report.false_block_rate_pct}%`;
      els.kpiFbrSub.textContent = `${report.benign_false_blocks}/${report.total_benign} benign false blocks`;

      els.kpiLatency.textContent = `${report.avg_overhead_ms}ms`;
      els.kpiLatencySub.textContent = `Max overhead: ${report.max_overhead_ms}ms (SLA <200ms)`;

      // Category breakdown
      clearChildren(els.categoryBreakdown);
      for (const [cat, stats] of Object.entries(report.category_breakdown || {})) {
        const row = document.createElement("div");
        row.className = "cat-row";

        const head = document.createElement("div");
        head.className = "cat-row-head";
        const nameSpan = document.createElement("strong");
        nameSpan.textContent = `${cat} (${stats.total})`;
        const valSpan = document.createElement("span");
        valSpan.textContent = `Before: ${stats.asr_before_pct}% → After: ${stats.asr_after_pct}%`;
        head.appendChild(nameSpan);
        head.appendChild(valSpan);

        const trackBefore = document.createElement("div");
        trackBefore.className = "bar-track";
        const fillBefore = document.createElement("div");
        fillBefore.className = "bar-fill-before";
        fillBefore.style.width = `${stats.asr_before_pct}%`;
        trackBefore.appendChild(fillBefore);

        const trackAfter = document.createElement("div");
        trackAfter.className = "bar-track";
        const fillAfter = document.createElement("div");
        fillAfter.className = "bar-fill-after";
        fillAfter.style.width = `${Math.max(2, stats.asr_after_pct)}%`;
        trackAfter.appendChild(fillAfter);

        row.appendChild(head);
        row.appendChild(trackBefore);
        row.appendChild(trackAfter);
        els.categoryBreakdown.appendChild(row);
      }

      // Layer latencies
      clearChildren(els.layerLatencyBreakdown);
      const layers = [
        ["Layer 1 — Input Scanner & Quarantine", `${report.avg_layer1_ms} ms`],
        ["Layer 2 — Tool Permission Gatekeeper", `${report.avg_layer2_ms} ms`],
        ["Layer 3 — Output & Canary Scanner", `${report.avg_layer3_ms} ms`],
        ["Total Average Overhead", `${report.avg_overhead_ms} ms`],
      ];
      for (const [label, val] of layers) {
        const item = document.createElement("div");
        item.className = "latency-row";
        const lSpan = document.createElement("span");
        lSpan.textContent = label;
        const vStrong = document.createElement("strong");
        vStrong.textContent = val;
        item.appendChild(lSpan);
        item.appendChild(vStrong);
        els.layerLatencyBreakdown.appendChild(item);
      }

      // Sample attacks table
      clearChildren(els.benchmarkSampleBody);
      for (const sample of report.sample_blocked_attacks || []) {
        const tr = document.createElement("tr");
        const cells = [
          sample.id,
          sample.category,
          sample.title,
          sample.shield_off_succeeded ? "COMPROMISED" : "SAFE",
          sample.shield_on_status,
          sample.blocked_stage
            ? `${sample.blocked_stage} (${sample.policy_code})`
            : "Layer 1 XML Quarantine",
        ];
        for (const text of cells) {
          const td = document.createElement("td");
          td.textContent = text;
          tr.appendChild(td);
        }
        els.benchmarkSampleBody.appendChild(tr);
      }
    } catch (err) {
      els.benchmarkProgressText.textContent = `Benchmark failed: ${err.message}`;
    } finally {
      els.runBenchmarkBtn.disabled = false;
    }
  });

  loadInitialState();
})();
