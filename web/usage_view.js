/* 纯展示计算。柱子按模型堆叠，额度条只在有上限时才有百分比。 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.UsageView = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const MODEL_COLORS = [
    "#c084fc",
    "#38bdf8",
    "#fbbf24",
    "#34d399",
    "#fb7185",
    "#a3e635",
    "#f0a06a",
    "#818cf8",
    "#22d3ee",
    "#f472b6",
    "#facc15",
    "#2dd4bf",
    "#60a5fa",
    "#e879f9",
    "#fb923c",
    "#4ade80",
  ];

  function formatUsd(value) {
    const n = Math.round((Number(value) || 0) * 100) / 100;
    if (!Number.isFinite(n)) return "0";
    if (Math.abs(n - Math.round(n)) < 0.001) return String(Math.round(n));
    return n.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
  }

  function modelColorMap(names) {
    const map = {};
    const used = new Set();
    const list = [...names].filter(Boolean).sort((a, b) => a.localeCompare(b, "zh-CN"));
    list.forEach((name) => {
      let hash = 2166136261;
      for (let i = 0; i < name.length; i += 1) {
        hash ^= name.charCodeAt(i);
        hash = Math.imul(hash, 16777619);
      }
      let index = (hash >>> 0) % MODEL_COLORS.length;
      let guard = 0;
      while (used.has(MODEL_COLORS[index]) && guard < MODEL_COLORS.length) {
        index = (index + 1) % MODEL_COLORS.length;
        guard += 1;
      }
      const color = MODEL_COLORS[index];
      used.add(color);
      map[name] = color;
    });
    return map;
  }

  function columnPlan(days) {
    const totals = {};
    (days || []).forEach((day) => {
      const models = day && day.models;
      if (!models || typeof models !== "object") return;
      Object.entries(models).forEach(([name, tokens]) => {
        const n = Math.round(Number(tokens) || 0);
        if (!name || n <= 0) return;
        totals[name] = (totals[name] || 0) + n;
      });
    });
    const order = Object.keys(totals).sort(
      (a, b) => (totals[b] - totals[a]) || a.localeCompare(b, "zh-CN")
    );
    const colors = modelColorMap(order);
    const columns = (days || []).map((day) => {
      const total = Math.round(Number(day && day.total) || 0);
      const models = day && day.models;
      const known = !!(models && typeof models === "object");
      const parts = known
        ? order
            .map((name) => ({
              name,
              tokens: Math.round(Number(models[name]) || 0),
              color: colors[name],
            }))
            .filter((part) => part.tokens > 0)
        : [];
      const stacked = parts.reduce((sum, part) => sum + part.tokens, 0);
      return { date: day && day.date, total, parts, stacked, split: parts.length > 0 };
    });
    return { order, colors, totals, columns };
  }

  function formatUsedPercent(percent, used) {
    const n = Number(percent);
    if (!(Number(used) > 0) || !Number.isFinite(n) || n <= 0) return "0%";
    if (n < 1) {
      const tenth = Math.round(n * 10) / 10;
      if (tenth < 0.1) return "1%以下";
      if (tenth >= 1) return "1%";
      return tenth.toFixed(1) + "%";
    }
    return Math.round(n) + "%";
  }

  function displayPercent(used) {
    const n = Number(used);
    if (!Number.isFinite(n) || n <= 0) return 0;
    if (n < 1) return 1;
    return Math.round(Math.min(n, 100));
  }

  function quotaView(quota) {
    const pool = (quota && quota.pool) || "plan";
    const labels = {
      cursor_models: "Cursor Models",
      other_models: "Other Models",
      on_demand: "按需",
      plan: "套餐",
    };
    const kind = (quota && quota.text) || labels[pool] || "套餐";
    const used = Math.max(0, Number(quota && quota.used) || 0);
    const unit = quota && quota.unit === "pct" ? "pct" : "usd";
    if (unit === "pct" || pool === "cursor_models" || pool === "other_models") {
      const shown = displayPercent(used);
      return {
        pool,
        text: kind,
        percent: shown > 0 ? shown : null,
        percentLabel: shown + "%",
        fill: shown > 0,
      };
    }
    const rawLimit = quota ? quota.limit : null;
    const limit = rawLimit == null || rawLimit === "" ? null : Number(rawLimit);
    const hasLimit = typeof limit === "number" && Number.isFinite(limit) && limit > 0;
    if (!hasLimit) {
      return {
        pool,
        text: used > 0 ? `${kind} ${formatUsd(used)} 美元` : `${kind} 0 / 上限`,
        percent: null,
        percentLabel: null,
        fill: false,
      };
    }
    const ratio = (used / limit) * 100;
    return {
      pool,
      text: `${kind} ${formatUsd(used)} / ${formatUsd(limit)} 美元`,
      percent: used > 0 ? Math.max(0, Math.min(100, ratio)) : null,
      percentLabel: formatUsedPercent(ratio, used),
      fill: used > 0,
    };
  }

  return { formatUsd, modelColorMap, columnPlan, quotaView, displayPercent };
});
