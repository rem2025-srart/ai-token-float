const $ = (id) => document.getElementById(id);

function formatFull(value) {
  return Math.round(Number(value) || 0).toLocaleString("zh-CN");
}

function formatShort(value) {
  const n = Math.round(Number(value) || 0);
  if (n >= 10000) {
    const wan = n / 10000;
    const text = wan >= 100 ? wan.toFixed(0) : wan.toFixed(1).replace(/\.0$/, "");
    return text + "万";
  }
  if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
  return String(n);
}

const TEN_MILLION = 10000000;

function axisScale(max) {
  const value = Math.max(Number(max) || 0, 0);
  const multiples = [1, 2, 3, 5, 10];
  for (const multiple of multiples) {
    const step = TEN_MILLION * multiple;
    const padded = value <= 0 ? step : value * 1.08;
    const top = Math.max(step, Math.ceil(padded / step) * step);
    if (top / step <= 5) return { step, top };
  }
  const step = TEN_MILLION * 10;
  const padded = value <= 0 ? step : value * 1.08;
  return { step, top: Math.max(step, Math.ceil(padded / step) * step) };
}

function formatAxis(value) {
  const n = Math.round(Number(value) || 0);
  if (n <= 0) return "0";
  return Math.round(n / 10000) + "万";
}

function formatDate(iso) {
  const parts = String(iso || "").split("-");
  if (parts.length < 3) return String(iso || "");
  return `${Number(parts[1])}月${Number(parts[2])}日`;
}

function shortMd(iso) {
  const parts = String(iso || "").split("-");
  if (parts.length < 3) return "";
  return `${Number(parts[1])}/${Number(parts[2])}`;
}

function svgEl(name, attrs) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
  return node;
}

function axisText(x, y, text, anchor, fill) {
  const node = svgEl("text", {
    x: String(x),
    y: String(y),
    fill: fill || "rgba(226,234,255,0.72)",
    "font-size": "11",
    "font-family": "Segoe UI, Microsoft YaHei, sans-serif",
    "text-anchor": anchor || "middle",
  });
  node.textContent = text;
  return node;
}

function weekday(iso) {
  const [y, m, d] = String(iso).split("-").map(Number);
  return new Date(y, m - 1, d).getDay();
}

function cursorOf(day) {
  return (day && day.tokens && day.tokens.cursor) || 0;
}

function paintLine(month) {
  const series = ((month && month.days) || []).map((day) => {
    const known = Array.isArray(day.known) && day.known.includes("cursor");
    return { date: day.date, total: known ? cursorOf(day) : null, known };
  }).filter((item) => item.date);
  const last = series.length ? series[series.length - 1].date : "";
  if (last) $("date").textContent = formatDate(last);
  const svg = $("line");
  const tip = $("tip");
  svg.replaceChildren();
  if (series.length < 2) return;
  const width = 640;
  const height = 250;
  const plotLeft = 78;
  const plotRight = width - 12;
  const plotTop = 16;
  const plotBottom = height - 28;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const known = series.filter((item) => item.known);
  const peak = known.length ? Math.max(...known.map((item) => item.total)) : 0;
  const average = known.length
    ? known.reduce((sum, item) => sum + item.total, 0) / known.length
    : null;
  const scale = axisScale(peak);
  const yOf = (value) => plotBottom - (value / scale.top) * (plotBottom - plotTop);
  const points = series.map((item, index) => {
    const x = plotLeft + (index / (series.length - 1)) * (plotRight - plotLeft);
    const y = item.known ? yOf(item.total) : null;
    return { ...item, x, y };
  });
  const tickCount = Math.round(scale.top / scale.step);
  for (let i = 0; i <= tickCount; i += 1) {
    const value = scale.step * i;
    const y = yOf(value);
    svg.appendChild(svgEl("line", {
      x1: plotLeft,
      x2: plotRight,
      y1: y,
      y2: y,
      stroke: "rgba(255,255,255,0.16)",
      "stroke-width": "1",
    }));
    svg.appendChild(axisText(plotLeft - 8, y + 4, formatAxis(value), "end"));
  }
  svg.appendChild(svgEl("line", {
    x1: plotLeft,
    x2: plotLeft,
    y1: plotTop,
    y2: plotBottom,
    stroke: "rgba(255,255,255,0.28)",
    "stroke-width": "1",
  }));
  svg.appendChild(svgEl("line", {
    x1: plotLeft,
    x2: plotRight,
    y1: plotBottom,
    y2: plotBottom,
    stroke: "rgba(255,255,255,0.28)",
    "stroke-width": "1",
  }));
  const labelStep = Math.max(1, Math.round((series.length - 1) / 5));
  points.forEach((point, index) => {
    const last = index === points.length - 1;
    if (index % labelStep !== 0 && !last) return;
    svg.appendChild(axisText(point.x, height - 8, shortMd(point.date), "middle"));
  });
  if (average != null) {
    const y = yOf(average);
    svg.appendChild(svgEl("line", {
      x1: plotLeft,
      x2: plotRight,
      y1: y,
      y2: y,
      stroke: "#f3d38a",
      "stroke-width": "1.4",
      "stroke-dasharray": "5 4",
    }));
    const labelY = y < plotTop + 16 ? y + 14 : y - 6;
    svg.appendChild(axisText(plotRight - 4, labelY, "平均 " + formatShort(average), "end", "#f3d38a"));
  }
  let path = "";
  let penDown = false;
  points.forEach((point) => {
    if (point.y == null) {
      penDown = false;
      return;
    }
    path += (penDown ? " L" : " M") + point.x.toFixed(1) + " " + point.y.toFixed(1);
    penDown = true;
  });
  const stroke = document.createElementNS("http://www.w3.org/2000/svg", "path");
  stroke.setAttribute("d", path.trim());
  stroke.setAttribute("fill", "none");
  stroke.setAttribute("stroke", "rgba(214,228,255,0.92)");
  stroke.setAttribute("stroke-width", "1.8");
  stroke.setAttribute("stroke-linecap", "round");
  stroke.setAttribute("stroke-linejoin", "round");
  svg.appendChild(stroke);
  points.forEach((point) => {
    if (point.y == null) return;
    const weekend = weekday(point.date) === 0 || weekday(point.date) === 6;
    const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    dot.setAttribute("cx", point.x);
    dot.setAttribute("cy", point.y);
    dot.setAttribute("r", weekend ? 4.2 : 2.4);
    dot.setAttribute("fill", weekend ? "#f4f8ff" : "rgba(198,218,255,0.95)");
    dot.style.cursor = "pointer";
    dot.addEventListener("pointerenter", (event) => {
      const bounds = svg.getBoundingClientRect();
      tip.hidden = false;
      tip.textContent = `${formatDate(point.date)} · ${formatFull(point.total)} token`;
      tip.style.left = (event.clientX - bounds.left + 10) + "px";
      tip.style.top = (event.clientY - bounds.top - 28) + "px";
    });
    dot.addEventListener("pointerleave", () => {
      tip.hidden = true;
    });
    svg.appendChild(dot);
    if (peak <= 0 || point.total !== peak) return;
    svg.appendChild(svgEl("circle", {
      cx: point.x,
      cy: point.y,
      r: "7",
      fill: "none",
      stroke: "#ffb020",
      "stroke-width": "1.6",
    }));
    dot.setAttribute("r", "3.4");
    dot.setAttribute("fill", "#ffb020");
    const above = point.y - 14 >= plotTop;
    let anchor = "middle";
    let labelX = point.x;
    if (point.x > plotRight - 56) {
      anchor = "end";
      labelX = point.x - 10;
    } else if (point.x < plotLeft + 56) {
      anchor = "start";
      labelX = point.x + 10;
    }
    svg.appendChild(axisText(
      labelX,
      above ? point.y - 12 : point.y + 18,
      "最高 " + formatShort(point.total),
      anchor,
      "#ffcc73",
    ));
  });
}

async function load() {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !api.get_month) {
    $("note").textContent = "请从浮窗左上角的「面板」打开。";
    return;
  }
  $("note").textContent = "正在读取近 30 天…";
  try {
    const month = await api.get_month();
    if (!month || month.ok === false) {
      $("note").textContent = (month && month.error) || "没能读到近 30 天";
      return;
    }
    paintLine(month);
    $("note").textContent = month.note || "折线是每一天，大点是周末";
  } catch (err) {
    $("note").textContent = "没能读到近 30 天";
  }
}

window.addEventListener("pywebviewready", load);
if (window.pywebview && window.pywebview.api) load();
