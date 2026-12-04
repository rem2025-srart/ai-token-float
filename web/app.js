const ICON_COLLAPSE = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M6.2 3.2 3 8l3.2 4.8M13 3.2 9.8 8 13 12.8" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const ICON_EXPAND = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M3 3.2 6.2 8 3 12.8M9.8 3.2 13 8l-3.2 4.8" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';

const dateEl = document.getElementById("date");
const totalLabel = document.getElementById("total-label");
const totalEl = document.getElementById("total");
const subline = document.getElementById("subline");
const miniNote = document.getElementById("mini-note");
const backToday = document.getElementById("back-today");
const cols = document.getElementById("cols");
const legendEl = document.getElementById("legend");
const metersEl = document.getElementById("meters");
const projectsEl = document.getElementById("projects");
const spark = document.getElementById("spark");
const btnMonth = document.getElementById("btn-month");
const monthEl = document.getElementById("month");
const monthSum = document.getElementById("month-sum");
const monthChart = document.getElementById("month-chart");
const monthSvg = document.getElementById("month-svg");
const monthTip = document.getElementById("month-tip");
const monthNote = document.getElementById("month-note");
const miniTotal = document.getElementById("mini-total");
const miniBars = document.getElementById("mini-bars");
const sheet = document.getElementById("sheet");
const accountsSheet = document.getElementById("accounts");
const accountList = document.getElementById("account-list");
const accountsError = document.getElementById("accounts-error");
const form = document.getElementById("form");
const sheetHint = document.getElementById("sheet-hint");
const platformSelect = document.getElementById("platform");
const amountInput = document.getElementById("amount");
const newNameInput = document.getElementById("new-name");
const formError = document.getElementById("form-error");
const removeBtn = document.getElementById("remove-platform");
const btnCollapse = document.getElementById("btn-collapse");
const modeAdd = document.getElementById("mode-add");
const modeSet = document.getElementById("mode-set");

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const shown = {};

const state = {
  today: null,
  history: null,
  view: "",
  collapsed: false,
  mode: "add",
  ready: false,
  month: null,
  monthOpen: false,
  monthNote: "",
  monthLoading: false,
  pendingToday: false,
  bootStamp: "",
};

let booted = false;
let saving = false;
let syncing = false;
let removeArmed = false;
let toast = "";
let projectsOpen = false;

function bridge() {
  if (window.pywebview && window.pywebview.api) return window.pywebview.api;
  return null;
}

function formatTokens(value) {
  const n = Math.round(Number(value) || 0);
  const sign = n < 0 ? "-" : "";
  const abs = Math.abs(n);
  if (abs >= 10000) return sign + trim1(abs / 10000) + "万";
  if (abs >= 1000) return sign + trim1(abs / 1000) + "k";
  return sign + String(abs);
}

function trim1(value) {
  const text = value.toFixed(1);
  return text.endsWith(".0") ? text.slice(0, -2) : text;
}

function formatFull(value) {
  return Math.round(Number(value) || 0).toLocaleString("zh-CN");
}

function formatAmount(value) {
  const n = Math.round(Number(value) || 0);
  const sign = n < 0 ? "-" : "";
  const abs = Math.abs(n);
  if (abs >= 100000000) {
    const text = (abs / 100000000).toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
    return sign + text + "亿";
  }
  return formatTokens(n);
}

function formatPct(part, total) {
  if (!total) return "0%";
  const value = (part / total) * 100;
  if (value > 0 && value < 10) return value.toFixed(1) + "%";
  return Math.round(value) + "%";
}

function formatDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  const weeks = "日一二三四五六";
  return `${m}月${d}日 周${weeks[dt.getDay()]}`;
}

function hexToRgba(hex, alpha) {
  const n = parseInt(String(hex).replace("#", ""), 16);
  const r = (n >> 16) & 255;
  const g = (n >> 8) & 255;
  const b = n & 255;
  return `rgba(${r},${g},${b},${alpha})`;
}

function shade(hex, amount) {
  const n = parseInt(String(hex).replace("#", ""), 16);
  const mix = (channel) => {
    if (amount < 0) return Math.round(channel * (1 + amount));
    return Math.round(channel + (255 - channel) * amount);
  };
  const r = mix((n >> 16) & 255);
  const g = mix((n >> 8) & 255);
  const b = mix(n & 255);
  return `rgb(${r},${g},${b})`;
}

function consume(key, next) {
  const from = Object.prototype.hasOwnProperty.call(shown, key) ? shown[key] : 0;
  shown[key] = next;
  return from;
}

function paintNumber(el, key, next) {
  const from = consume(key, next);
  if (reduceMotion || from === next) {
    el.textContent = formatTokens(next);
    return;
  }
  const started = performance.now();
  const duration = 900;
  function frame(now) {
    if (shown[key] !== next) return;
    const t = Math.min(1, (now - started) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    el.textContent = formatTokens(Math.round(from + (next - from) * eased));
    if (t < 1) requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

function viewPlatforms() {
  const meta = (state.today.platforms || []).map(({ id, name, short, color }) => ({
    id, name, short, color,
  }));
  let tokens = {};
  if (state.view === state.today.date) {
    tokens = Object.fromEntries(state.today.platforms.map((item) => [item.id, item.tokens || 0]));
  } else {
    const day = (state.history.days || []).find((item) => item.date === state.view);
    tokens = day ? day.tokens || {} : {};
  }
  return meta.map((item) => ({ ...item, tokens: tokens[item.id] || 0 }));
}

function syncFailure() {
  return ((state.today && state.today.accounts) || []).find((item) => item.enabled && item.ok === false && item.error) || null;
}

function cursorLogin() {
  return accountById("cursor_login");
}

function attentionText() {
  const login = cursorLogin();
  if (login && login.enabled && login.ok === false && login.error) return login.error;
  return "";
}

function cursorToday() {
  const item = ((state.today && state.today.platforms) || []).find((row) => row.id === "cursor");
  return item ? item.tokens || 0 : 0;
}

function cursorChartDays() {
  return ((state.history && state.history.days) || []).map((day) => ({
    date: day.date,
    total: (day.tokens && day.tokens.cursor) || 0,
    models: (day.models && day.models.cursor) || null,
  }));
}

function hasModelSplit() {
  return cursorChartDays().some((day) => day.models && Object.values(day.models).some((value) => Number(value) > 0));
}

function paintSubline() {
  if (toast) {
    subline.textContent = toast;
    subline.className = "subline";
    return;
  }
  if (!state.today) return;
  if (state.view !== state.today.date) {
    subline.textContent = "只读 · 记录仍写入今天";
    subline.className = "subline";
    return;
  }
  if (state.pendingToday) {
    subline.textContent = "今天的用量还在读取，先显示上次记下的数字";
    subline.className = "subline";
    return;
  }
  const notice = attentionText();
  if (notice) {
    subline.textContent = notice;
    subline.className = state.today.sample && !syncFailure() ? "subline sample" : "subline warn";
    return;
  }
  subline.textContent = hasModelSplit() ? "悬停色块查看模型" : "悬停柱子查看明细";
  subline.className = "subline";
}

function flash(text) {
  toast = text;
  paintSubline();
  setTimeout(() => {
    if (toast === text) {
      toast = "";
      paintSubline();
    }
  }, 1600);
}

function render() {
  if (!state.today || !state.history) return;
  const todayTokens = cursorToday();
  dateEl.textContent = formatDate(state.today.date);
  totalLabel.textContent = "今日 Cursor";
  backToday.hidden = true;
  paintNumber(totalEl, "viewTotal", todayTokens);
  paintNumber(miniTotal, "todayTotal", todayTokens);
  if (miniNote) miniNote.textContent = attentionText();
  paintSubline();
  paintCursorChart();
  paintMeters();
  paintProjects();
  paintMini([{ id: "cursor", color: "#c084fc", tokens: todayTokens }]);
  if (state.monthOpen) paintMonth();
}

function paintCursorChart() {
  const days = cursorChartDays();
  const view = window.UsageView;
  const plan = view
    ? view.columnPlan(days)
    : { order: [], colors: {}, columns: days.map((day) => ({ date: day.date, total: day.total, parts: [], stacked: 0, split: false })) };
  paintColumns(plan.columns);
  paintLegend(plan);
}

function paintLegend(plan) {
  if (!legendEl) return;
  legendEl.replaceChildren();
  (plan.order || []).forEach((name) => {
    const item = document.createElement("div");
    item.className = "legend-item";
    const swatch = document.createElement("i");
    swatch.className = "legend-swatch";
    const color = plan.colors[name] || "#c084fc";
    swatch.style.background = color;
    swatch.style.setProperty("--glow", hexToRgba(color, 0.85));
    const label = document.createElement("span");
    label.className = "legend-name";
    label.textContent = name;
    const total = (plan.columns || []).reduce((sum, col) => {
      const part = (col.parts || []).find((row) => row.name === name);
      return sum + (part ? part.tokens : 0);
    }, 0);
    item.title = `${name} · 近 7 天 ${formatFull(total)} token`;
    item.append(swatch, label);
    legendEl.appendChild(item);
  });
}

function paintColumns(list) {
  cols.replaceChildren();
  if (!list.length || list.every((item) => !item.total)) {
    const empty = document.createElement("div");
    empty.className = "empty";
    const notice = attentionText();
    empty.textContent = notice || "还没有 Cursor 的按天 token";
    cols.appendChild(empty);
    return;
  }
  const max = Math.max(...list.map((item) => item.total), 0);
  list.forEach((item, index) => {
    const col = document.createElement("div");
    col.className = "col";
    const val = document.createElement("div");
    val.className = "val";
    const track = document.createElement("div");
    track.className = "track";
    const name = document.createElement("div");
    name.className = "name";
    const label = formatDate(item.date);
    name.textContent = item.date.slice(5).replace("-", "/").replace(/^0/, "").replace("/0", "/");
    name.title = label;
    const parts = item.parts && item.parts.length
      ? item.parts
      : (item.total > 0 ? [{ name: "", tokens: item.total, color: "#c084fc" }] : []);
    let stack = null;
    if (parts.length) {
      stack = document.createElement("div");
      stack.className = "stack";
      const glow = parts[0].color || "#c084fc";
      stack.style.setProperty("--glow", hexToRgba(glow, 0.7));
      parts.forEach((part) => {
        const seg = document.createElement("div");
        seg.className = "seg";
        seg.style.flex = `${Math.max(part.tokens, 1)} 0 0`;
        seg.style.background = part.color || "#c084fc";
        if (part.name) {
          const tip = `${label} · ${part.name} · ${formatFull(part.tokens)} token`;
          seg.title = tip;
          seg.addEventListener("mouseenter", (event) => {
            event.stopPropagation();
            toast = "";
            subline.className = "subline";
            subline.textContent = tip;
          });
        }
        stack.appendChild(seg);
      });
      track.appendChild(stack);
    }
    col.append(val, track, name);
    col.addEventListener("mouseover", (event) => {
      if (event.target.closest && event.target.closest(".seg")) return;
      toast = "";
      subline.className = "subline";
      subline.textContent = `${label} · ${formatFull(item.total)} token`;
    });
    col.addEventListener("mouseleave", paintSubline);
    cols.appendChild(col);
    paintNumber(val, "bar:" + item.date, item.total);
    if (!stack || !item.total) return;
    const pct = max > 0 ? (item.total / max) * 100 : 0;
    const from = consume("pct:" + item.date, pct);
    const delay = shown._opened ? "0ms" : `${index * 55}ms`;
    stack.style.transition = "none";
    stack.style.height = (reduceMotion ? pct : from) + "%";
    if (reduceMotion) return;
    void stack.offsetHeight;
    stack.style.transition = `height 1s cubic-bezier(.16,1,.3,1) ${delay}`;
    stack.style.height = pct + "%";
  });
  shown._opened = true;
}

function accountById(id) {
  return ((state.today && state.today.accounts) || []).find((item) => item.id === id) || null;
}

function classifyQuota(quota) {
  if (!quota) return "";
  if (quota.pool === "cursor_models" || quota.pool === "other_models" || quota.pool === "plan" || quota.pool === "on_demand") {
    return quota.pool;
  }
  const text = String(quota.text || "");
  if (text.includes("Other Models")) return "other_models";
  if (text.includes("Cursor Models")) return "cursor_models";
  if (text.includes("按需")) return "on_demand";
  if (text.includes("套餐")) return "plan";
  return "";
}

function cursorQuotaAccount() {
  const login = accountById("cursor_login");
  const team = accountById("cursor");
  const has = (item) => item && quotaList(item).some((quota) => classifyQuota(quota));
  if (login && login.enabled && has(login)) return login;
  if (team && team.enabled && has(team)) return team;
  if (has(login)) return login;
  if (has(team)) return team;
  return null;
}

function paintProjects() {
  if (!projectsEl) return;
  projectsEl.replaceChildren();
  const account = cursorQuotaAccount() || cursorLogin();
  const rows = (account && Array.isArray(account.projects) ? account.projects : [])
    .filter((item) => item && item.name && Number(item.tokens) > 0);
  const total = rows.reduce((sum, item) => sum + (Number(item.tokens) || 0), 0);
  const entry = document.createElement("button");
  entry.type = "button";
  entry.className = "projects-entry" + (projectsOpen ? " is-open" : "");
  entry.setAttribute("aria-expanded", projectsOpen ? "true" : "false");
  const label = document.createElement("span");
  label.textContent = "按工程";
  const meta = document.createElement("span");
  meta.className = "projects-meta";
  meta.textContent = rows.length ? `近 7 天 · ${rows.length} 项` : "近 7 天";
  entry.append(label, meta);
  entry.addEventListener("click", () => {
    projectsOpen = !projectsOpen;
    paintProjects();
  });
  projectsEl.append(entry);
  if (!projectsOpen) return;
  const panel = document.createElement("div");
  panel.className = "projects-panel";
  if (!rows.length) {
    const empty = document.createElement("div");
    empty.className = "projects-empty";
    empty.textContent = "用量事件只有会话编号，还对不上本机工程";
    panel.append(empty);
    projectsEl.append(panel);
    return;
  }
  const max = Math.max(...rows.map((item) => Number(item.tokens) || 0), 0);
  rows.forEach((item) => {
    const tokens = Number(item.tokens) || 0;
    const row = document.createElement("div");
    row.className = "project";
    const copy = document.createElement("div");
    copy.className = "project-copy";
    const name = document.createElement("div");
    name.className = "project-name";
    name.textContent = item.name;
    copy.append(name);
    if (item.direction) {
      const direction = document.createElement("div");
      direction.className = "project-dir";
      direction.textContent = item.direction;
      copy.append(direction);
    }
    const track = document.createElement("div");
    track.className = "project-track";
    const fill = document.createElement("div");
    fill.className = "project-fill";
    track.append(fill);
    const pct = document.createElement("div");
    pct.className = "project-pct";
    const share = total > 0 ? Math.round((tokens / total) * 100) : 0;
    pct.textContent = share + "%";
    const tip = `${item.name}${item.direction ? " · " + item.direction : ""} · ${formatFull(tokens)} token`;
    row.title = tip;
    row.append(copy, track, pct);
    panel.append(row);
    const width = max > 0 ? (tokens / max) * 100 : 0;
    requestAnimationFrame(() => {
      fill.style.width = width + "%";
    });
  });
  projectsEl.append(panel);
}

function paintMeters() {
  if (!metersEl) return;
  metersEl.replaceChildren();
  const account = cursorQuotaAccount();
  if (!account) return;
  const quotas = quotaList(account);
  const cursorModels = quotas.find((item) => classifyQuota(item) === "cursor_models") || null;
  const otherModels = quotas.find((item) => classifyQuota(item) === "other_models") || null;
  const plan = quotas.find((item) => classifyQuota(item) === "plan") || null;
  const demand = quotas.find((item) => classifyQuota(item) === "on_demand") || null;
  const rows = cursorModels || otherModels
    ? [cursorModels, otherModels].filter(Boolean)
    : [plan, demand].filter(Boolean);
  const card = document.createElement("div");
  card.className = "meter-quota";
  const noteText = account.ok && account.balance_text ? account.balance_text : "";
  if (noteText) {
    const note = document.createElement("div");
    note.className = "meter-note";
    note.textContent = noteText;
    note.title = noteText;
    card.append(note);
  }
  rows.forEach((quota) => {
    const pool = classifyQuota(quota);
    const shown = window.UsageView
      ? window.UsageView.quotaView({ ...quota, pool })
      : { pool, text: quota.text || "", percent: null, percentLabel: null, fill: false };
    const row = document.createElement("div");
    row.className = "quota";
    const track = document.createElement("div");
    track.className = "quota-track";
    const text = document.createElement("div");
    text.className = "quota-text";
    text.textContent = shown.text || "";
    const hint = pool === "cursor_models"
      ? "Cursor Models · Includes Cursor Grok and Composer"
      : pool === "other_models"
        ? "Other Models · Consumed by named models"
        : (shown.text || "");
    text.title = hint;
    if (shown.fill && shown.percent != null) {
      const fill = document.createElement("div");
      fill.className = "quota-fill";
      const color = pool === "other_models" || pool === "on_demand" ? "#38bdf8" : "#c084fc";
      fill.style.setProperty("--glow", hexToRgba(color, 0.8));
      fill.style.background = pool === "other_models" || pool === "on_demand"
        ? "linear-gradient(90deg, #0369a1, #38bdf8)"
        : "linear-gradient(90deg, #7c3aed, #c084fc)";
      track.appendChild(fill);
      requestAnimationFrame(() => {
        fill.style.width = shown.percent + "%";
      });
    }
    if (shown.percentLabel) {
      row.classList.add("has-pct");
      const pct = document.createElement("div");
      pct.className = "quota-pct";
      pct.textContent = shown.percentLabel;
      pct.title = shown.percentLabel;
      row.append(text, track, pct);
    } else {
      row.append(track, text);
    }
    card.append(row);
  });
  if (card.childNodes.length) metersEl.append(card);
}

function meterCard(spec) {
  const card = document.createElement("div");
  card.className = "meter";
  const name = document.createElement("div");
  name.className = "meter-name";
  name.textContent = spec.title;
  const bars = document.createElement("div");
  bars.className = "meter-bars";
  const days = (state.history && state.history.days) || [];
  const series = days.map((day) => ({
    date: day.date,
    tokens: (day.tokens && day.tokens[spec.platform]) || 0,
  }));
  const max = Math.max(...series.map((item) => item.tokens), 0);
  series.forEach((item, index) => {
    const track = document.createElement("div");
    track.className = "meter-bar";
    const fill = document.createElement("div");
    fill.className = "meter-fill";
    fill.style.setProperty("--glow", hexToRgba(spec.color, 0.75));
    fill.style.background = `linear-gradient(180deg, #ffffff 0%, ${spec.color} 42%, ${shade(spec.color, -0.28)} 100%)`;
    const pct = max > 0 && item.tokens ? (item.tokens / max) * 100 : 0;
    fill.title = `${item.date} · ${formatFull(item.tokens)} token`;
    if (item.tokens > 0) track.appendChild(fill);
    bars.appendChild(track);
    if (!item.tokens) return;
    const delay = `${index * 40}ms`;
    fill.style.height = "0%";
    requestAnimationFrame(() => {
      fill.style.transition = `height 1s cubic-bezier(.16,1,.3,1) ${delay}`;
      fill.style.height = pct + "%";
    });
  });
  card.append(name, bars);
  const quotas = quotaList(spec.account).concat(quotaList(spec.extra));
  quotas.forEach((quota) => {
    if (!quota.limit) return;
    const row = document.createElement("div");
    row.className = "quota";
    const track = document.createElement("div");
    track.className = "quota-track";
    const fill = document.createElement("div");
    fill.className = "quota-fill";
    fill.style.setProperty("--glow", hexToRgba(spec.color, 0.8));
    fill.style.background = `linear-gradient(90deg, ${shade(spec.color, -0.2)}, ${spec.color})`;
    const used = Number(quota.used) || 0;
    const pct = used > 0 ? Math.max(0, Math.min(100, (used / Number(quota.limit)) * 100)) : 0;
    if (used > 0) track.appendChild(fill);
    const text = document.createElement("div");
    text.className = "quota-text";
    text.textContent = quota.text || "";
    text.title = quota.text || "";
    row.append(track, text);
    card.append(row);
    if (!(used > 0)) return;
    requestAnimationFrame(() => {
      fill.style.width = pct + "%";
    });
  });
  const noteText = meterNote(spec, quotas);
  if (noteText) {
    const note = document.createElement("div");
    note.className = "meter-note";
    note.textContent = noteText;
    note.title = noteText;
    card.append(note);
  }
  return card;
}

function quotaList(account) {
  if (!account) return [];
  if (Array.isArray(account.quotas) && account.quotas.length) return account.quotas;
  if (account.quota) return [account.quota];
  return [];
}

function meterNote(spec, quotas) {
  const extra = spec.extra;
  const account = spec.account;
  if (extra && extra.enabled && extra.ok === false && extra.error) return extra.error;
  if (extra && extra.balance_text) return extra.balance_text;
  if (extra && extra.detail) return extra.detail;
  const loose = quotas.filter((item) => !item.limit && item.text).map((item) => item.text);
  if (loose.length) return loose.join(" · ");
  if (quotas.some((item) => item.limit)) return "";
  if (account && account.ok === false && account.error) return account.error;
  if (account && account.quota && account.quota.text) return account.quota.text;
  if (spec.note) return spec.note;
  if (account && account.ok && account.detail) return account.detail;
  return spec.empty || "";
}

function paintMini(platforms) {
  miniBars.replaceChildren();
  const max = Math.max(...platforms.map((item) => item.tokens || 0), 0);
  platforms.forEach((item, index) => {
    if (!item.tokens) return;
    const track = document.createElement("div");
    track.className = "mini-track";
    const fill = document.createElement("div");
    fill.className = "mini-fill";
    fill.style.background = item.color;
    fill.style.boxShadow = `0 0 8px ${hexToRgba(item.color, 0.85)}`;
    fill.style.animationDelay = `${index * 0.12}s`;
    const pct = max > 0 ? Math.max(6, (item.tokens / max) * 100) : 0;
    track.appendChild(fill);
    miniBars.appendChild(track);
    requestAnimationFrame(() => {
      fill.style.height = pct + "%";
    });
  });
}

function paintSpark() {
  const days = state.history.days || [];
  spark.replaceChildren();
  if (days.length < 2) return;
  const width = 280;
  const height = 42;
  const max = Math.max(...days.map((item) => item.total), 1);
  const points = days.map((item, index) => {
    const x = 8 + (index / (days.length - 1)) * (width - 16);
    const y = 8 + (1 - item.total / max) * (height - 16);
    return { ...item, x, y };
  });
  const line = points.map((point, index) => `${index ? "L" : "M"}${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(" ");
  const area = `M${points[0].x.toFixed(1)} ${height} ` + points.map((point) => `L${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(" ") + ` L${points[points.length - 1].x.toFixed(1)} ${height} Z`;

  const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
  const gradient = svgEl("linearGradient", { id: "sparkFill", x1: "0", y1: "0", x2: "0", y2: "1" });
  gradient.appendChild(svgEl("stop", { offset: "0%", "stop-color": "rgba(160,196,255,0.38)" }));
  gradient.appendChild(svgEl("stop", { offset: "100%", "stop-color": "rgba(160,196,255,0)" }));
  defs.appendChild(gradient);
  const areaPath = svgEl("path", { d: area, fill: "url(#sparkFill)" });
  const glow = svgEl("path", { d: line, fill: "none", stroke: "rgba(150,190,255,0.35)", "stroke-width": "4", "stroke-linecap": "round", "stroke-linejoin": "round" });
  const stroke = svgEl("path", { d: line, fill: "none", stroke: "rgba(214,228,255,0.92)", "stroke-width": "1.6", "stroke-linecap": "round", "stroke-linejoin": "round" });
  spark.append(defs, areaPath, glow, stroke);
  points.forEach((point) => {
    const selected = point.date === state.view;
    const today = point.date === state.today.date;
    const hit = svgEl("circle", { cx: point.x, cy: point.y, r: 9, fill: "transparent", class: "hit" });
    hit.style.cursor = "pointer";
    const dot = svgEl("circle", {
      cx: point.x,
      cy: point.y,
      r: selected ? 4.2 : 2.7,
      fill: selected ? "#f4f8ff" : (point.total ? "rgba(198,218,255,0.95)" : "rgba(255,255,255,0.32)"),
      stroke: today ? "rgba(255,255,255,0.95)" : "transparent",
      "stroke-width": today ? 1.5 : 0,
    });
    const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
    title.textContent = `${formatDate(point.date)} · ${formatTokens(point.total)}`;
    hit.appendChild(title);
    hit.addEventListener("click", () => {
      state.view = point.date;
      render();
    });
    spark.append(dot, hit);
  });
}

function svgEl(name, attrs) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
  return node;
}

function weekdayIndex(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).getDay();
}

function shiftDate(iso, delta) {
  const [y, m, d] = iso.split("-").map(Number);
  const next = new Date(y, m - 1, d + delta);
  const monthText = String(next.getMonth() + 1).padStart(2, "0");
  const dayText = String(next.getDate()).padStart(2, "0");
  return `${next.getFullYear()}-${monthText}-${dayText}`;
}

function shortMd(iso) {
  const parts = iso.split("-");
  return `${Number(parts[1])}/${Number(parts[2])}`;
}

function cursorMonthSeries() {
  return ((state.month && state.month.days) || []).map((day) => {
    const knownList = Array.isArray(day.known) ? day.known : [];
    const known = knownList.includes("cursor");
    const total = (day.tokens && day.tokens.cursor) || 0;
    return { date: day.date, total: known ? total : null, known };
  });
}

function weekendAnchor(iso, dates) {
  const day = weekdayIndex(iso);
  if (day === 6) return true;
  if (day !== 0) return false;
  return !dates.has(shiftDate(iso, -1));
}

function paintMonth() {
  if (!monthSvg || !state.monthOpen) return;
  const series = cursorMonthSeries();
  const dates = new Set(series.map((item) => item.date));
  const known = series.filter((item) => item.known);
  const sum = known.reduce((total, item) => total + item.total, 0);
  monthSum.replaceChildren();
  const sumText = series.length ? formatAmount(sum) : (state.monthLoading ? "…" : "0");
  monthSum.append(document.createTextNode(sumText));
  if (series.length) {
    const meta = document.createElement("span");
    meta.textContent = known.length ? `${known.length} 天有记录` : "还没有按天记录";
    monthSum.appendChild(meta);
  }
  const bits = [];
  if (state.monthNote) bits.push(state.monthNote);
  const missing = series.length - known.length;
  if (series.length && missing) bits.push(`${missing} 天还没有记到，线会断开`);
  if (series.length && !state.monthLoading) bits.push("折线是每一天，大点是周末");
  if (monthNote) monthNote.textContent = bits.join(" · ");
  drawMonth(series, dates);
}

function drawMonth(series, dates) {
  monthSvg.replaceChildren();
  if (monthTip) monthTip.hidden = true;
  const width = Math.max(monthChart.clientWidth, 220);
  const height = Math.max(monthChart.clientHeight, 140);
  monthSvg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const padL = 8;
  const padR = 10;
  const padT = 14;
  const padB = 24;
  const plotW = Math.max(width - padL - padR, 1);
  const plotH = Math.max(height - padT - padB, 1);
  const max = Math.max(...series.map((item) => (item.known ? item.total : 0)), 1);
  const count = series.length;
  const points = series.map((item, index) => {
    const x = count <= 1 ? padL + plotW / 2 : padL + (index / (count - 1)) * plotW;
    const y = item.known ? padT + (1 - item.total / max) * plotH : null;
    const dow = weekdayIndex(item.date);
    return {
      ...item,
      x,
      y,
      weekend: dow === 0 || dow === 6,
      anchor: weekendAnchor(item.date, dates),
    };
  });
  const baseline = padT + plotH;
  const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
  const gradient = svgEl("linearGradient", { id: "monthFill", x1: "0", y1: "0", x2: "0", y2: "1" });
  gradient.appendChild(svgEl("stop", { offset: "0%", "stop-color": "rgba(192,132,252,0.34)" }));
  gradient.appendChild(svgEl("stop", { offset: "100%", "stop-color": "rgba(192,132,252,0)" }));
  defs.appendChild(gradient);
  monthSvg.appendChild(defs);
  monthSvg.appendChild(svgEl("line", {
    x1: padL,
    y1: baseline,
    x2: width - padR,
    y2: baseline,
    stroke: "rgba(255,255,255,0.16)",
    "stroke-width": "1",
  }));
  points.forEach((point) => {
    if (!point.anchor) return;
    monthSvg.appendChild(svgEl("line", {
      x1: point.x,
      y1: padT,
      x2: point.x,
      y2: baseline,
      stroke: "rgba(255,214,160,0.16)",
      "stroke-width": "1",
    }));
  });

  let segment = [];
  const flush = () => {
    if (segment.length < 2) {
      segment = [];
      return;
    }
    const line = segment.map((point, index) => `${index ? "L" : "M"}${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(" ");
    const area = `M${segment[0].x.toFixed(1)} ${baseline} ` + segment.map((point) => `L${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(" ") + ` L${segment[segment.length - 1].x.toFixed(1)} ${baseline} Z`;
    monthSvg.appendChild(svgEl("path", { d: area, fill: "url(#monthFill)" }));
    monthSvg.appendChild(svgEl("path", {
      d: line,
      fill: "none",
      stroke: "rgba(192,132,252,0.32)",
      "stroke-width": "5",
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
    }));
    monthSvg.appendChild(svgEl("path", {
      d: line,
      fill: "none",
      stroke: "#e9d5ff",
      "stroke-width": "1.7",
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
    }));
    segment = [];
  };
  points.forEach((point) => {
    if (point.y == null) flush();
    else segment.push(point);
  });
  flush();

  points.forEach((point) => {
    if (!point.anchor) return;
    monthSvg.appendChild(svgEl("line", {
      x1: point.x,
      y1: baseline,
      x2: point.x,
      y2: baseline + 4,
      stroke: "rgba(255,214,160,0.9)",
      "stroke-width": "1.4",
    }));
    const label = svgEl("text", {
      x: point.x,
      y: height - 5,
      fill: "rgba(255,220,170,0.92)",
      "font-size": "10",
      "text-anchor": point.x < padL + 16 ? "start" : (point.x > width - padR - 16 ? "end" : "middle"),
    });
    label.textContent = shortMd(point.date);
    monthSvg.appendChild(label);
  });
  points.forEach((point) => {
    if (point.y == null) return;
    if (point.weekend) {
      monthSvg.appendChild(svgEl("circle", {
        cx: point.x,
        cy: point.y,
        r: 7,
        fill: "rgba(255,214,160,0.16)",
      }));
    }
    monthSvg.appendChild(svgEl("circle", {
      cx: point.x,
      cy: point.y,
      r: point.weekend ? 4.1 : 2,
      fill: point.weekend ? "#ffe3a3" : (point.total ? "#f3e8ff" : "rgba(255,255,255,0.38)"),
      stroke: point.weekend ? "rgba(255,255,255,0.92)" : "transparent",
      "stroke-width": point.weekend ? 1.3 : 0,
    }));
  });
  monthSvg.appendChild(svgEl("rect", {
    x: padL,
    y: padT,
    width: plotW,
    height: plotH,
    fill: "transparent",
  }));
  monthSvg._points = points;
  monthSvg._width = width;
}

function onMonthMove(event) {
  const points = monthSvg._points || [];
  if (!points.length || !monthTip || !monthChart) return;
  const rect = monthSvg.getBoundingClientRect();
  if (!rect.width) return;
  const scale = (monthSvg._width || rect.width) / rect.width;
  const px = (event.clientX - rect.left) * scale;
  let best = points[0];
  let bestDist = Infinity;
  points.forEach((point) => {
    const dist = Math.abs(point.x - px);
    if (dist < bestDist) {
      best = point;
      bestDist = dist;
    }
  });
  const step = points.length > 1 ? Math.abs(points[1].x - points[0].x) : 24;
  if (bestDist > step * 0.8) {
    monthTip.hidden = true;
    return;
  }
  monthTip.textContent = best.known
    ? `${formatDate(best.date)} · ${formatFull(best.total)} token`
    : `${formatDate(best.date)} · 这一天还没有记录`;
  monthTip.hidden = false;
  const host = monthChart.getBoundingClientRect();
  let left = event.clientX - host.left + 10;
  const tipW = monthTip.offsetWidth || 140;
  if (left + tipW > host.width - 4) left = event.clientX - host.left - tipW - 8;
  monthTip.style.left = `${Math.max(4, left)}px`;
  monthTip.style.top = `${Math.max(4, event.clientY - host.top - 30)}px`;
}

let monthTicket = 0;

async function openMonth() {
  if (state.collapsed || !monthEl) return;
  const ticket = ++monthTicket;
  state.monthOpen = true;
  state.monthLoading = true;
  state.monthNote = "正在向 Cursor 读取近 30 天…";
  document.body.classList.add("is-month");
  monthEl.hidden = false;
  if (btnMonth) btnMonth.disabled = true;
  paintMonth();
  const api = bridge();
  if (!api || !api.get_month) {
    state.monthLoading = false;
    state.monthNote = "请重新启动浮窗后再看近一月";
    if (btnMonth) btnMonth.disabled = false;
    paintMonth();
    return;
  }
  try {
    const res = await api.get_month();
    if (ticket !== monthTicket) return;
    if (!res || res.ok === false) throw new Error((res && res.error) || "读取失败");
    state.month = res;
    if (res.week) state.history = res.week;
    state.monthNote = res.note || "";
  } catch (err) {
    if (ticket !== monthTicket) return;
    state.monthNote = "没能读到近一个月，图上仍是本机已有记录";
  } finally {
    if (ticket === monthTicket) {
      state.monthLoading = false;
      if (btnMonth) btnMonth.disabled = false;
      render();
    }
  }
}

function closeMonth() {
  monthTicket += 1;
  state.monthOpen = false;
  state.monthLoading = false;
  document.body.classList.remove("is-month");
  if (monthEl) monthEl.hidden = true;
  if (monthTip) monthTip.hidden = true;
  if (btnMonth) btnMonth.disabled = false;
}

function adopt(res) {
  if (res.today) state.today = res.today;
  if (res.history) state.history = res.history;
  const dates = new Set((state.history.days || []).map((item) => item.date));
  if (!dates.has(state.view)) state.view = state.today.date;
  render();
}

function showError(text, ok) {
  formError.textContent = text || "";
  formError.classList.toggle("ok", !!ok);
}

function fillSelect(prefer) {
  const current = prefer || platformSelect.value;
  platformSelect.replaceChildren();
  (state.today.platforms || []).forEach((item) => {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.name;
    platformSelect.appendChild(option);
  });
  if ([...platformSelect.options].some((item) => item.value === current)) {
    platformSelect.value = current;
  }
}

function setMode(mode) {
  state.mode = mode;
  modeAdd.classList.toggle("on", mode === "add");
  modeSet.classList.toggle("on", mode === "set");
}

function showAccounts(text, ok) {
  accountsError.textContent = text || "";
  accountsError.classList.toggle("ok", !!ok);
}

function accountStatusText(item) {
  if (!item || item.mode === "manual") return "";
  const bits = [];
  if (item.ok === false && item.error) bits.push(item.error);
  else if (item.detail) bits.push(item.detail);
  if (item.at) bits.push(String(item.at).replace("T", " ").slice(5, 16));
  return bits.join(" · ");
}

function secretField(name, placeholder, saved) {
  const input = document.createElement("input");
  input.type = "password";
  input.dataset.field = name;
  input.autocomplete = "off";
  input.spellcheck = false;
  input.placeholder = saved ? "已保存，留空则不修改" : placeholder;
  return input;
}

function actionButton(label, onClick, danger) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (danger) button.className = "linkish";
  button.addEventListener("click", onClick);
  return button;
}

function paintAccounts() {
  const items = (state.today && state.today.accounts) || [];
  const focused = document.activeElement;
  if (focused && accountList.contains(focused) && focused.matches("input")) {
    items.forEach((item) => {
      const status = accountList.querySelector(`[data-status="${item.id}"]`);
      if (!status) return;
      status.textContent = accountStatusText(item);
      status.classList.toggle("ok", item.ok === true && !item.error);
      status.classList.toggle("bad", item.ok === false);
    });
    return;
  }
  accountList.replaceChildren();
  items.forEach((item) => {
    const row = document.createElement("div");
    row.className = "acct";
    row.dataset.id = item.id;
    const title = document.createElement("div");
    title.className = "acct-name";
    title.textContent = item.name;
    const hint = document.createElement("p");
    hint.className = "acct-hint";
    hint.textContent = item.hint;
    row.append(title, hint);
    if (item.mode !== "manual") {
      if (item.key === "aksk") {
        row.append(secretField("ak", "Access Key ID", item.has_secret));
        row.append(secretField("sk", "Secret Access Key", item.has_secret));
      } else if (item.key === "text") {
        row.append(secretField("secret", item.key_label || "API Key", item.has_secret));
      } else {
        const label = document.createElement("label");
        label.className = "check";
        const box = document.createElement("input");
        box.type = "checkbox";
        box.dataset.field = "enabled";
        box.checked = !!item.enabled;
        label.append(box, document.createTextNode(item.check_label || "读取本机日志"));
        row.append(label);
      }
      const actions = document.createElement("div");
      actions.className = "acct-actions";
      actions.append(
        actionButton("保存", () => saveAccount(item)),
        actionButton("同步", () => syncOne(item.id)),
        actionButton("清除", () => clearAccount(item.id), true),
      );
      row.append(actions);
    }
    const status = document.createElement("p");
    status.dataset.status = item.id;
    status.className = "acct-status";
    status.textContent = accountStatusText(item);
    status.classList.toggle("ok", item.ok === true && !item.error);
    status.classList.toggle("bad", item.ok === false);
    row.append(status);
    accountList.appendChild(row);
  });
}

async function openAccounts() {
  if (!state.today) return;
  if (state.collapsed) {
    await toggleCollapse();
    if (state.collapsed) return;
  }
  closeSheet();
  showAccounts("");
  paintAccounts();
  accountsSheet.hidden = false;
}

function closeAccounts() {
  accountsSheet.hidden = true;
}

function adoptAccounts(res) {
  if (res && res.accounts && state.today) state.today.accounts = res.accounts;
  adopt(res || {});
  if (!accountsSheet.hidden) paintAccounts();
}

async function saveAccount(item) {
  const api = bridge();
  if (!api || syncing) return;
  const row = accountList.querySelector(`[data-id="${item.id}"]`);
  if (!row) return;
  let payload = {};
  if (item.mode === "local") {
    const box = row.querySelector("[data-field=enabled]");
    payload = { enabled: !!(box && box.checked) };
  } else if (item.key === "aksk") {
    payload = {
      ak: row.querySelector("[data-field=ak]").value,
      sk: row.querySelector("[data-field=sk]").value,
    };
  } else {
    payload = { secret: row.querySelector("[data-field=secret]").value };
  }
  showAccounts("");
  try {
    const res = await api.save_account(item.id, payload);
    if (!res || res.ok === false) {
      showAccounts((res && res.error) || "保存失败");
      return;
    }
    adoptAccounts(res);
    showAccounts("已保存", true);
  } catch (err) {
    showAccounts("保存失败");
  }
}

async function clearAccount(id) {
  const api = bridge();
  if (!api || syncing) return;
  showAccounts("");
  try {
    const res = await api.clear_account(id);
    if (!res || res.ok === false) {
      showAccounts((res && res.error) || "清除失败");
      return;
    }
    adoptAccounts(res);
    showAccounts("已清除", true);
  } catch (err) {
    showAccounts("清除失败");
  }
}

async function syncOne(id) {
  await runSync(id);
}

async function runSync(id) {
  const api = bridge();
  if (!api || syncing) return;
  syncing = true;
  const allButton = document.getElementById("sync-all");
  allButton.disabled = true;
  showAccounts(id ? "正在同步…" : "正在同步全部…");
  try {
    const res = await api.sync_now(id || "");
    if (res) adoptAccounts(res);
    if (!res || res.ok === false) {
      showAccounts((res && res.error) || "同步失败");
      return;
    }
    showAccounts("同步完成", true);
  } catch (err) {
    showAccounts("同步失败");
  } finally {
    syncing = false;
    allButton.disabled = false;
  }
}

async function openSheet() {
  if (!state.today) return;
  if (state.collapsed) {
    await toggleCollapse();
    if (state.collapsed) return;
  }
  closeAccounts();
  fillSelect();
  setMode("add");
  amountInput.value = "";
  newNameInput.value = "";
  showError("");
  removeArmed = false;
  removeBtn.textContent = "移除当前平台";
  sheetHint.textContent = `记入今天 · ${formatDate(state.today.date)}`;
  sheet.hidden = false;
  amountInput.focus();
}

function closeSheet() {
  sheet.hidden = true;
  removeArmed = false;
}

function parseAmount(raw, allowZero) {
  const text = String(raw || "").trim().replace(/[,，\s]/g, "");
  if (!/^\d+$/.test(text)) return { error: "请输入整数" };
  const value = Number(text);
  if (!Number.isSafeInteger(value) || value > 100000000) return { error: "数量太大" };
  if (value === 0 && !allowZero) return { error: "追加数量要大于 0" };
  return { value };
}

async function onSubmit(event) {
  event.preventDefault();
  const api = bridge();
  if (!api || saving) return;
  if (!platformSelect.value) {
    showError("请选择平台");
    return;
  }
  const parsed = parseAmount(amountInput.value, state.mode === "set");
  if (parsed.error) {
    showError(parsed.error);
    return;
  }
  saving = true;
  try {
    const res = state.mode === "add"
      ? await api.add_tokens(platformSelect.value, parsed.value)
      : await api.set_tokens(platformSelect.value, parsed.value);
    if (!res || res.ok === false) {
      showError((res && res.error) || "保存失败");
      return;
    }
    adopt(res);
    closeSheet();
    flash("已记入今天");
  } catch (err) {
    showError("保存失败");
  } finally {
    saving = false;
  }
}

async function onAddPlatform() {
  const api = bridge();
  if (!api) return;
  const name = newNameInput.value.trim();
  if (!name) {
    showError("请填写平台名称");
    return;
  }
  try {
    const res = await api.add_platform(name);
    if (!res || res.ok === false) {
      showError((res && res.error) || "添加失败");
      return;
    }
    adopt(res);
    newNameInput.value = "";
    fillSelect(res.platform && res.platform.id);
    showError("已添加，可以记一笔", true);
  } catch (err) {
    showError("添加失败");
  }
}

async function onRemovePlatform() {
  const api = bridge();
  if (!api || !platformSelect.value) {
    showError("请选择平台");
    return;
  }
  if (!removeArmed) {
    removeArmed = true;
    removeBtn.textContent = "再点一次确认移除";
    return;
  }
  try {
    const res = await api.remove_platform(platformSelect.value);
    if (!res || res.ok === false) {
      showError((res && res.error) || "移除失败");
      return;
    }
    adopt(res);
    fillSelect();
    removeArmed = false;
    removeBtn.textContent = "移除当前平台";
    showError("已移除", true);
  } catch (err) {
    showError("移除失败");
  }
}

async function toggleCollapse() {
  const api = bridge();
  if (!api) return;
  const next = !state.collapsed;
  document.body.classList.toggle("is-collapsed", next);
  setCollapseIcon(next);
  try {
    const res = await api.set_collapsed(next);
    if (!res || res.ok === false) throw new Error((res && res.error) || "");
    state.collapsed = !!res.collapsed;
  } catch (err) {
    document.body.classList.toggle("is-collapsed", state.collapsed);
    setCollapseIcon(state.collapsed);
    subline.textContent = "无法切换大小";
  }
}

function setCollapseIcon(collapsed) {
  btnCollapse.innerHTML = collapsed ? ICON_EXPAND : ICON_COLLAPSE;
  btnCollapse.title = collapsed ? "展开" : "收起";
  btnCollapse.setAttribute("aria-label", btnCollapse.title);
}

async function init() {
  if (booted) return;
  const api = bridge();
  if (!api) return;
  booted = true;
  document.body.classList.add("is-booting");
  try {
    let prepared = null;
    if (api.prepare_today) prepared = await api.prepare_today();
    const [today, history] = await Promise.all([api.get_today(), api.get_history(7)]);
    if (!today || today.ok === false) throw new Error((today && today.error) || "读取失败");
    if (!history || history.ok === false) throw new Error((history && history.error) || "读取失败");
    state.today = today;
    state.history = history;
    state.view = today.date;
    state.pendingToday = !!(prepared && prepared.pending);
    const login = cursorLogin();
    state.bootStamp = (login && login.at) || "";
    state.ready = true;
    render();
  } catch (err) {
    subline.textContent = "读取用量失败";
    booted = false;
  } finally {
    document.body.classList.remove("is-booting");
  }
}

document.getElementById("btn-collapse").addEventListener("click", toggleCollapse);
if (btnMonth) btnMonth.addEventListener("click", openMonth);
document.getElementById("month-back").addEventListener("click", closeMonth);
if (monthSvg) {
  monthSvg.addEventListener("pointermove", onMonthMove);
  monthSvg.addEventListener("pointerleave", () => {
    if (monthTip) monthTip.hidden = true;
  });
}
document.getElementById("btn-accounts").addEventListener("click", openAccounts);
document.getElementById("btn-add").addEventListener("click", openSheet);
document.getElementById("sync-all").addEventListener("click", () => runSync(""));
document.getElementById("accounts-close").addEventListener("click", closeAccounts);
document.getElementById("btn-min").addEventListener("click", async () => {
  const api = bridge();
  if (!api) return;
  try { await api.minimize_window(); } catch (err) { /* 进程还在，窗口留在原地 */ }
});
document.getElementById("btn-close").addEventListener("click", async () => {
  const api = bridge();
  if (api) {
    try { await api.close_window(); } catch (err) { /* 窗口会自己结束 */ }
  }
});
backToday.addEventListener("click", () => {
  if (!state.today) return;
  state.view = state.today.date;
  render();
});
form.addEventListener("submit", onSubmit);
document.getElementById("cancel").addEventListener("click", closeSheet);
document.getElementById("add-platform").addEventListener("click", onAddPlatform);
removeBtn.addEventListener("click", onRemovePlatform);
modeAdd.addEventListener("click", () => setMode("add"));
modeSet.addEventListener("click", () => setMode("set"));
platformSelect.addEventListener("change", () => {
  removeArmed = false;
  removeBtn.textContent = "移除当前平台";
});
sheet.addEventListener("click", (event) => {
  if (event.target === sheet) closeSheet();
});
accountsSheet.addEventListener("click", (event) => {
  if (event.target === accountsSheet) closeAccounts();
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  if (!sheet.hidden) {
    closeSheet();
    return;
  }
  if (!accountsSheet.hidden) {
    closeAccounts();
    return;
  }
  if (monthEl && !monthEl.hidden) closeMonth();
});
document.addEventListener("contextmenu", (event) => event.preventDefault());
spark.addEventListener("click", (event) => event.stopPropagation());

async function refreshQuiet() {
  const api = bridge();
  if (!api || !state.ready || saving || syncing) return;
  try {
    const jobs = [api.get_today(), api.get_history(7)];
    if (state.monthOpen && !state.monthLoading) jobs.push(api.get_history(30));
    const [today, history, month] = await Promise.all(jobs);
    if (!today || today.ok === false || !history || history.ok === false) return;
    state.today = today;
    state.history = history;
    if (state.pendingToday) {
      const login = cursorLogin();
      const stamp = (login && login.at) || "";
      if (stamp && stamp !== state.bootStamp) state.pendingToday = false;
    }
    if (month && month.ok !== false && state.month) {
      state.month = { ...state.month, today: month.today, days: month.days };
    }
    render();
    if (!accountsSheet.hidden) paintAccounts();
  } catch (err) { /* 下一轮再读 */ }
}

window.addEventListener("pywebviewready", init);
if (window.pywebview && window.pywebview.api) init();

let warmPolls = 0;
function scheduleRefresh() {
  const delay = warmPolls < 12 ? 2000 : 20000;
  setTimeout(async () => {
    if (!state.ready) {
      scheduleRefresh();
      return;
    }
    await refreshQuiet();
    warmPolls += 1;
    scheduleRefresh();
  }, delay);
}
scheduleRefresh();

setTimeout(() => {
  if (!bridge()) {
    document.body.classList.remove("is-booting");
    subline.textContent = "请用 run.bat 启动";
  }
}, 1800);

const RESIZE_EDGES = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];
const RESIZE_CURSOR = {
  n: "ns-resize",
  s: "ns-resize",
  e: "ew-resize",
  w: "ew-resize",
  ne: "nesw-resize",
  sw: "nesw-resize",
  nw: "nwse-resize",
  se: "nwse-resize",
};

let resizeGesture = 0;
let resizeDrag = null;
let resizeQueued = null;
let resizeBusy = false;
let resizeFinish = false;
let resizeLock = false;

function resizeScale(box) {
  const css = window.innerWidth || 0;
  if (!box || !box.w || css < 20) return 1;
  const ratio = box.w / css;
  if (Math.abs(ratio - 1) < 0.08) return 1;
  const dpr = window.devicePixelRatio || 1;
  if (dpr > 0 && Math.abs(ratio - dpr) < 0.08) return dpr;
  if (ratio < 0.5 || ratio > 4) return 1;
  return ratio;
}

function clearResizeCursor() {
  document.body.classList.remove("is-resizing");
  document.body.style.removeProperty("--resize-cursor");
}

function pumpResize() {
  if (resizeBusy) return;
  const api = bridge();
  if (!resizeQueued) {
    if (!resizeFinish) return;
    resizeFinish = false;
    resizeBusy = true;
    clearResizeCursor();
    const done = () => {
      resizeBusy = false;
      pumpResize();
    };
    if (api && api.end_resize) api.end_resize().then(done, done);
    else done();
    return;
  }
  const job = resizeQueued;
  resizeQueued = null;
  if (!api || !api.apply_resize || job.gesture !== resizeGesture) {
    pumpResize();
    return;
  }
  resizeBusy = true;
  api.apply_resize(job.edge, job.dx, job.dy).then(() => {}, () => {}).then(() => {
    resizeBusy = false;
    pumpResize();
  });
}

function setupResize() {
  document.querySelectorAll(".resize-handle").forEach((handle) => {
    handle.addEventListener("mousedown", (event) => {
      event.preventDefault();
      event.stopPropagation();
    });
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      const api = bridge();
      const edge = handle.dataset.edge;
      if (!api || !api.begin_resize || !RESIZE_EDGES.includes(edge)) return;
      if (resizeDrag || resizeBusy || resizeFinish || resizeLock) return;
      event.preventDefault();
      event.stopPropagation();
      const gesture = ++resizeGesture;
      const sx = event.screenX;
      const sy = event.screenY;
      resizeFinish = false;
      resizeDrag = { gesture, edge, scale: 1, ready: false };
      document.body.classList.add("is-resizing");
      document.body.style.setProperty("--resize-cursor", RESIZE_CURSOR[edge] || "default");
      try { handle.setPointerCapture(event.pointerId); } catch (err) { /* 边缘以外仍靠坐标差 */ }
      const begun = api.begin_resize();
      begun.then((box) => {
        if (!resizeDrag || resizeDrag.gesture !== gesture) return;
        if (!box || box.ok === false) {
          resizeDrag = null;
          resizeFinish = true;
          pumpResize();
          return;
        }
        resizeDrag.scale = resizeScale(box);
        resizeDrag.ready = true;
      }).catch(() => {
        if (!resizeDrag || resizeDrag.gesture !== gesture) return;
        resizeDrag = null;
        resizeFinish = true;
        pumpResize();
      });

      function onMove(ev) {
        if (!resizeDrag || resizeDrag.gesture !== gesture || !resizeDrag.ready) return;
        const scale = resizeDrag.scale || 1;
        resizeQueued = {
          gesture,
          edge,
          dx: (ev.screenX - sx) * scale,
          dy: (ev.screenY - sy) * scale,
        };
        pumpResize();
      }
      function onUp(ev) {
        handle.removeEventListener("pointermove", onMove);
        handle.removeEventListener("pointerup", onUp);
        handle.removeEventListener("pointercancel", onUp);
        const drag = resizeDrag;
        if (drag && drag.gesture === gesture) resizeDrag = null;
        resizeLock = true;
        const finishAt = (scale, moved) => {
          if (gesture !== resizeGesture) {
            resizeLock = false;
            return;
          }
          if (moved) {
            resizeQueued = {
              gesture,
              edge,
              dx: (ev.screenX - sx) * scale,
              dy: (ev.screenY - sy) * scale,
            };
          }
          resizeFinish = true;
          pumpResize();
          resizeLock = false;
        };
        if (drag && drag.ready) {
          finishAt(drag.scale || 1, true);
          return;
        }
        begun.then((box) => {
          if (!box || box.ok === false) {
            finishAt(1, false);
            return;
          }
          finishAt(resizeScale(box), true);
        }).catch(() => finishAt(1, false));
      }
      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", onUp);
      handle.addEventListener("pointercancel", onUp);
    });
  });
}

setupResize();

function watchCompact() {
  const panel = document.querySelector(".panel");
  if (!panel) return;
  const apply = () => {
    const narrow = panel.clientWidth < 276;
    const short = panel.clientHeight < 520;
    document.body.classList.toggle("is-compact", narrow || short);
    document.body.classList.toggle("is-narrow", narrow);
    if (state.monthOpen) paintMonth();
  };
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(apply).observe(panel);
  }
  apply();
}

watchCompact();
