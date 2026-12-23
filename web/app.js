/* YGO DIY 卡工坊：视图一 文本标准化；视图二 效果文本→Lua 生成 */
const $ = (s) => document.querySelector(s);
const LS_HISTORY = "ygo-diy-history";
const LS_LAST_DESC = "ygo-diy-last-desc";

/* 示例按卡种给：测试者先选卡种，示例就是该卡种最常见的写法 */
const EXAMPLES = {
  monster: [
    "这张卡特殊召唤成功时，破坏对方场上的1张卡",
    "对方怪兽攻击时，把那个攻击无效并破坏，然后自己抽1张卡",
    "丢弃1张手卡，从卡组把1只龙族怪兽加入手卡",
    "自己主要阶段才能发动，从墓地选1张魔法卡加入手卡；自己抽1张卡",
    "对面打我时让他那只怪消失，自己抽1张"
  ],
  spell: [
    "从卡组把1张「青眼」卡加入手卡",
    "以自己墓地1只怪兽为对象才能发动，把那只怪兽特殊召唤",
    "这个回合，自己场上的怪兽攻击力上升500",
    "从手卡丢弃1张魔法卡，破坏对方场上1张卡；那之后自己抽1张卡",
    "这张卡发动的回合，我方怪兽不会被战斗破坏"
  ],
  trap: [
    "对方怪兽攻击宣言时才能发动，把那个攻击无效",
    "以对方场上1只怪兽为对象才能发动，那只怪兽破坏",
    "自己受到战斗伤害时才能发动，自己回复那个数值的基本分",
    "把这张卡送去墓地才能发动，从卡组把1张「陷阱」卡加入手卡",
    "对面直接打脸的时候让他那只怪回手"
  ]
};

let lastDesc = null;
let lastGen = null;   // 最近一次 Lua 生成：输入/输出/沙盒等，反馈时打包
let currentView = "desc";   // 反馈面板按当前页打包：desc=标准化，lua=Lua 生成
let lastFeedbackId = "";    // 最近提交的反馈 id：导出时只导出这一条
let lastSubmittedPayload = "";  // 最近提交的内容快照：导出按钮据此判断「这次修改」是否已提交
let timer = null;
let pendingUnknowns = [];

init();

async function init() {
  renderExamples();
  renderHistory();
  bindTabs();
  bindEvents();
  try {
    const r = await fetch("/api/info");
    const info = await r.json();
    fillSelect($("#f-kind"), info.kinds);
    if (info.version) $("#appVer").textContent = "v" + info.version;
  } catch {
    notice("后端不可用，请确认 ygo-backend 正在运行。", "luaNotice");
  }
  refreshHealth();

  const params = new URLSearchParams(location.search);
  const q = params.get("q");
  const view = params.get("view") || (params.get("lua") ? "lua" : (location.hash || "#desc").slice(1));
  if (params.get("id")) $("#f-id").value = params.get("id");
  if (q) {
    if (view === "lua") {
      $("#luaText").value = q;
      switchView("lua", false);
      genLua();
    } else {
      $("#query").value = q;
      switchView("desc", false);
      generate();
    }
  } else {
    switchView(view === "lua" ? "lua" : "desc", false);
  }
}

const savedDesc = localStorage.getItem(LS_LAST_DESC);
if (savedDesc) $("#luaText").value = savedDesc;

/* ---------------- 视图切换 ---------------- */
function bindTabs() {
  document.querySelectorAll(".tab").forEach((t) => {
    t.onclick = () => switchView(t.dataset.view, true);
  });
  window.addEventListener("hashchange", () => switchView((location.hash || "#desc").slice(1), false));
}

function switchView(view, pushHash) {
  view = view === "lua" ? "lua" : "desc";
  const isLua = view === "lua";
  // 问题类型按任务区分：Lua 页保留运行/效果类，标准化页换成误改/漏改/术语/日文对照类
  const issueSel = $("#fb-issue");
  if (issueSel) {
    if (!window._fbIssueByView) window._fbIssueByView = {};
    if (currentView) window._fbIssueByView[currentView] = issueSel.value;
    const opts = isLua
      ? [["runtime_error", "运行报错"], ["wrong_effect", "效果不对"], ["missing", "空壳 / 漏效果"], ["ok", "样本（没问题，只存档）"], ["other", "其他"]]
      : [["over_edit", "误改（原文写对了）"], ["under_edit", "漏改（口语没转过来）"], ["term_style", "术语 / 句式不规范"], ["ja_mismatch", "日文对照不准"], ["ok", "样本（没问题，只存档）"], ["other", "其他"]];
    const remember = window._fbIssueByView[view];
    issueSel.innerHTML = "";
    opts.forEach(([v, label]) => {
      const o = document.createElement("option");
      o.value = v; o.textContent = label;
      issueSel.appendChild(o);
    });
    if (remember && opts.some(([v]) => v === remember)) issueSel.value = remember;
    $("#fb-note").placeholder = isLua
      ? "比如：发动时机不对 / 少了 SetTarget / 沙盒报错 xxx / 运行时 nil"
      : "比如：原文已经规范却被加了「才能发动」/ 口语词没转 / 句式改错 / 日文段对不上";
  }
  currentView = view;
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.dataset.view === view;
    t.classList.toggle("active", on);
    t.setAttribute("aria-selected", on ? "true" : "false");
  });
  $("#viewDesc").classList.toggle("hidden", isLua);
  $("#viewLua").classList.toggle("hidden", !isLua);
  // 反馈面板跟着当前页换措辞与占位：① 页是「标准文本」，② 页是「Lua」
  const edited = $("#fb-edited");
  if (edited) {
    const isDesc = !isLua;
    $("#fbEditedLabel").textContent = isDesc ? "你修改后的标准文本（可选）" : "你修改后的 Lua（可选）";
    edited.placeholder = isDesc
      ? "把改好的标准文本贴进来（会与生成的标准文本一起做成 diff）"
      : "把修好的 Lua 贴进来，会与生成结果一起做成 diff";
    $("#fbIntro").textContent = isDesc
      ? "标准化结果不对？把「原文 + 生成的标准文本 + 你改好的文本 + 问题」打包成一个文件，发回给作者即可。"
      : "生成结果不对？把「输入 + 生成结果 + 你修好的 Lua + 问题」一起打包成一个文件，发回给作者即可。";
  }
  if (pushHash && location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
}

/* ---------------- 视图一：文本标准化 ---------------- */
function fillSelect(el, values) {
  el.innerHTML = "";
  (values || ["效果", "魔法卡", "陷阱卡"]).forEach((v) => {
    const o = document.createElement("option");
    o.value = v; o.textContent = v; el.appendChild(o);
  });
  // 卡种变了，示例跟着换
  if (el.id === "f-kind") el.onchange = renderExamples;
}

function examplesFor() {
  const k = ($("#f-kind") && $("#f-kind").value) || "";
  if (k.includes("魔法")) return EXAMPLES.spell;
  if (k.includes("陷阱")) return EXAMPLES.trap;
  return EXAMPLES.monster;
}

function renderExamples() {
  const box = $("#examples");
  box.innerHTML = "";
  examplesFor().forEach((t) => {
    const b = document.createElement("button");
    b.className = "chip"; b.textContent = t.length > 18 ? t.slice(0, 18) + "…" : t;
    b.title = t;
    b.onclick = () => { $("#query").value = t; renderFields(t); };
    box.appendChild(b);
  });
}

async function generate() {
  const query = $("#query").value.trim();
  if (!query) { notice("先输入要标准化的文本。", "notice"); return; }
  renderFields(query);
  const btn = $("#genBtn");
  btn.disabled = true;
  const t0 = performance.now();
  timer = setInterval(() => {
    $("#metaText").textContent = `生成中… ${((performance.now() - t0) / 1000).toFixed(1)}s`;
  }, 100);
  notice("", "notice");

  try {
    // ① 页只做标准化：保留原文、改术语与语体，日文用官方语料按段检索补对照。
    // 以前走 /api/generate 是检索重组，会把完整效果文本换成相近的官方效果（内容丢失）。
    const resp = await fetch("/api/normalize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: query, translate: true }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    const out = {
      engine: "normalize",
      text_cn: data.text,
      text_ja: data.text_ja || "",
      text_cn_raw: data.changed ? query : "",
      ja_matched: data.ja_matched,
      ja_total: data.ja_total,
      norm: data,
      sources: [],
      elapsed_ms: Math.round(performance.now() - t0),
      note: (data.ja_total
        ? `日文按官方句检索：命中 ${data.ja_matched}/${data.ja_total} 段`
          + (data.ja_matched < data.ja_total ? "，未命中的段请人工校对。" : "。")
        : ""),
    };
    lastDesc = out;
    render(out);
    pushHistory(query);
    localStorage.setItem(LS_LAST_DESC, out.text_cn || query);
  } catch (e) {
    notice("生成失败：" + e.message, "notice");
  } finally {
    clearInterval(timer);
    btn.disabled = false;
  }
}

function render(r) {
  $("#descCn").textContent = r.text_cn || "";
  $("#descJa").textContent = r.text_ja
    || (r.engine === "normalize" ? "（日文：没匹配到官方句，请人工校对）" : "（日文未生成）");
  $("#empty").classList.add("hidden");
  $("#descView").classList.remove("hidden");
  const used = r.engine === "llm" ? "本地模型" : "规则";
  const nHits = (r.norm && r.norm.hits) ? r.norm.hits.length : 0;
  const nComp = (r.norm && r.norm.compressed) ? r.norm.compressed.length : 0;
  const fields = (r.norm && r.norm.fields) ? r.norm.fields : [];
  const normBadge = (r.norm && r.norm.changed)
    ? `<span class="badge rules" title="生成后已自动按官方语体改写">已标准化 ${nHits + nComp + fields.length} 条</span>`
    : "";
  $("#metaText").innerHTML = `<span class="badge ${r.engine}">${used}</span>${normBadge}<span>${Math.round(r.elapsed_ms)} ms</span>`;
  $("#copyBoth").classList.remove("hidden");
  const msgs = [];
  if (r.note) msgs.push(r.note);
  if (fields.length) {
    msgs.push("字段名已归一：" + fields.map((f) => `${f.raw}→${f.name}(${f.code})`).join("、"));
  }
  if (r.norm && r.norm.changed) {
    msgs.push(`已按官方语体标准化（${nHits} 条规则${nComp ? `、${nComp} 条同义压缩` : ""}），并同步输出日文对照。`);
  }
  if (r.norm && Array.isArray(r.norm.checks) && r.norm.checks.length) {
    msgs.push("规范提示（供参考，未强改）：" + r.norm.checks.slice(0, 2).join("；") + (r.norm.checks.length > 2 ? " 等" : ""));
  }
  notice(msgs.join(" "), "notice");
  renderSources(r.sources || []);
  const raw = r.text_cn_raw && r.text_cn_raw !== r.text_cn ? r.text_cn_raw : "";
  if (raw) {
    const box = $("#sourceList");
    const line = document.createElement("div");
    line.className = "src-item";
    line.innerHTML = `<b>标准化前</b> · ${escapeHtml(raw)}`;
    box.prepend(line);
  }
  $("#sources").classList.toggle("hidden", !((r.sources || []).length || raw));
}

async function renderFields(query) {
  const box = $("#fieldChips");
  try {
    const resp = await fetch("/api/fields", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
    });
    if (!resp.ok) return;
    const { fields: f } = await resp.json();
    box.innerHTML = chipsOfFields(f).map((p) => `<span class="fchip">${escapeHtml(p)}</span>`).join("");
  } catch { /* 识别失败不影响主流程 */ }
}

function chipsOfFields(f) {
  const parts = [];
  if (f.name) parts.push("卡名 " + f.name);
  if (f.kind) parts.push(f.kind);
  if (f.level) parts.push("等级" + f.level);
  if (f.rank) parts.push("阶级" + f.rank);
  if (f.link) parts.push("连接" + f.link);
  if (f.attribute) parts.push(f.attribute);
  if (f.race) parts.push(f.race);
  if (f.once_per_turn) parts.push("1回合1次");
  const LABEL = { race: "种族", attribute: "属性", types: "类型", level: "等级",
    level_min: "等级≥", level_max: "等级≤", atk_min: "攻≥", atk_max: "攻≤",
    def_min: "守≥", def_max: "守≤", location: "位置" };
  (f.effects || []).forEach((eff, i) => {
    const steps = (eff.steps || []).map((s) => {
      const c = s.count || {};
      const n = c.exact != null ? c.exact : (c.min != null || c.max != null ? `${c.min ?? 0}~${c.max ?? "?"}` : "");
      const tgt = (s.targets || [])[0] || "";
      const fl = Object.entries(s.filters || {})
        .map(([k, v]) => `${LABEL[k] || k}${Array.isArray(v) ? v.join("/") : v}`).join("，");
      return `${(s.actions || []).join("/")}${n !== "" ? "×" + n : ""}${tgt ? "（" + tgt + "）" : ""}${fl ? " · " + fl : ""}`;
    }).join("；");
    const head = `效果${i + 1}${eff.timing ? "·" + eff.timing : ""}${eff.cost ? "·代价：" + eff.cost : ""}${eff.conditions && eff.conditions.length ? "·有条件" : ""}`;
    parts.push(head + "：" + steps);
  });
  return parts;
}

function renderSources(sources) {
  $("#srcSummary").textContent = `出处与改动（${sources.length} 条效果）`;
  const box = $("#sourceList");
  box.innerHTML = "";
  sources.forEach((src) => {
    const head = src.trigger_source ? `条件句复用自「${src.trigger_source}」` : "无条件句";
    const wrap = document.createElement("div");
    wrap.className = "src-item";
    wrap.innerHTML = `<b>${"①②③"[src.effect - 1] || ""} 效果</b> · ${escapeHtml(head)}`;
    (src.steps || []).forEach((st) => {
      if (!st.source) return;
      const ad = (st.adaptations || []).length
        ? `<span class="warn">（${escapeHtml(st.adaptations.join("，"))}）</span>`
        : '<span class="tag">（原文照用）</span>';
      const line = document.createElement("div");
      line.innerHTML = `　└ ${escapeHtml(st.source.name)} #${st.source.id} · ${escapeHtml(st.source.pack || "-")} · 权重 ${st.source.weight} ${ad}`;
      wrap.appendChild(line);
    });
    box.appendChild(wrap);
  });
}

/* ---------------- 视图二：Lua 脚本 ---------------- */
// 3.6.13：时点修正。生成结果里的 headers 来自后端（规则/模型/人工覆盖三选一）
let lastTiming = null;

function renderTiming() {
  const box = $("#luaTiming");
  if (!lastTiming || !lastTiming.headers.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");
  const opts = lastTiming.options
    .map((o) => `<option value="${o.value}">${escapeHtml(o.label)}</option>`).join("");
  box.innerHTML = `<div class="timing-title">时点修正 <span class="hint">（规则/模型判断不对时手动改，改完立即重新生成）</span></div>`
    + lastTiming.headers.map((h) => {
      const src = h.source === "override" ? "已修正" : (h.source === "model" ? "模型" : "规则");
      return `<div class="timing-row" data-eff="${h.effect}">
        <span class="timing-name">效果${h.effect}</span>
        <span class="timing-src">${src}：${escapeHtml(h.type)}</span>
        <select class="timing-sel">${opts}</select>
      </div>`;
    }).join("");
  box.querySelectorAll(".timing-row").forEach((row) => {
    const eff = Number(row.dataset.eff);
    const sel = row.querySelector(".timing-sel");
    const ov = lastTiming.overrides[String(eff)];
    const h = lastTiming.headers.find((x) => x.effect === eff) || {};
    if (ov && ov.type) sel.value = ov.type;
    else if (h.type) sel.value = h.type;
    sel.addEventListener("change", () => applyTiming(eff, sel.value));
  });
}

async function applyTiming(eff, type) {
  if (!lastTiming) return;
  lastTiming.overrides[String(eff)] = { type };
  const { text, kind, id, header } = lastTiming.req;
  setLuaCode("按新时点重新生成…");
  try {
    const resp = await fetch("/api/lua", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text, name: "未命名DIY卡", kind, header, id,
        overrides: lastTiming.overrides,
      }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    setLuaCode(data.code);
    lastTiming.headers = data.headers || [];
    if (data.timing_options && data.timing_options.length) lastTiming.options = data.timing_options;
    renderTiming();
    notice("已按「" + type + "」重新生成；如仍不对可再改。", "luaNotice");
  } catch (e) {
    notice("重新生成失败：" + e.message, "luaNotice");
  }
}

async function genLua() {
  const text = $("#luaText").value.trim();
  if (!text) { notice("先把效果文本贴进来。", "luaNotice"); return; }
  renderUnknownsFor(text);
  const btn = $("#luaBtn");
  btn.disabled = true;
  $("#luaEmpty").classList.add("hidden");
  $("#luaCode").classList.remove("hidden");
  setLuaCode("编译中…");
  $("#copyLua").classList.add("hidden");
  $("#downloadLua").classList.add("hidden");
  $("#luaMeta").textContent = "";
  $("#luaTiming").classList.add("hidden");
  lastTiming = null;
  notice("", "luaNotice");

  const t0 = performance.now();
  try {
    const resp = await fetch("/api/lua", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        name: "未命名DIY卡",
        kind: $("#f-kind").value || "效果",
        header: !!($("#f-header") && $("#f-header").checked),
        id: Number($("#f-id").value) || 99900001,
      }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    setLuaCode(data.code);
    const badge = data.empty
      ? `<span class="badge rules">无效果文本</span>`
      : (data.stub
        ? `<span class="badge llm">空壳 · 未识别动作</span>`
        : `<span class="badge ${data.ok ? "rules" : "llm"}">${data.ok ? "沙盒通过" : "沙盒报错"}</span>`);
    const nHits = (data.norm && data.norm.hits) ? data.norm.hits.length : 0;
    const nComp = (data.norm && data.norm.compressed) ? data.norm.compressed.length : 0;
    const normBadge = (data.norm && data.norm.changed)
      ? `<span class="badge rules" title="输入先自动标准化，再生成 Lua">输入已标准化 ${nHits + nComp} 条</span>`
      : "";
    $("#luaMeta").innerHTML = badge + normBadge
      + (data.header_lora ? `<span class="badge llm">时点：LoRA</span>` : "")
      + `<span>${escapeHtml(data.filename || "")}</span><span>${Math.round(data.elapsed_ms)} ms</span>`;
    $("#copyLua").classList.remove("hidden");
    $("#downloadLua").classList.remove("hidden");
    lastTiming = {
      headers: data.headers || [],
      options: data.timing_options || [],
      overrides: {},
      req: {
        text,
        kind: $("#f-kind").value || "效果",
        id: Number($("#f-id").value) || 99900001,
        header: !!($("#f-header") && $("#f-header").checked),
      },
    };
    renderTiming();
    lastGen = {
      text, name: "未命名DIY卡", kind: $("#f-kind").value || "效果",
      id: Number($("#f-id").value) || 99900001,
      code: data.code || "",
      sandbox: data.sandbox || [],
      warnings: data.warnings || [],
      header: !!data.header_lora,
      elapsed: data.elapsed_ms || 0,
    };
    const normNote = (data.norm && data.norm.changed)
      ? `输入已按官方语体自动改写（${nHits} 条规则${nComp ? `、${nComp} 条同义压缩` : ""}）后生成。`
      : "";
    const warn = data.empty
      ? "这段文字被识别为风味文本/召唤素材/规则说明，官方脚本对这类卡通常不注册效果，因此给出了可直接加载的空脚本。"
      : (data.stub
        ? "文本里没有识别出可生成的动作，已给出能加载的空壳脚本，请在 SetTarget/SetOperation 里补全。"
        : (data.warnings || []).join("；"));
    notice([normNote, warn || (data.ok ? "" : "脚本未通过沙盒：" + (data.sandbox || []).join("；"))]
      .filter(Boolean).join(" "), "luaNotice");
  } catch (e) {
    setLuaCode("");
    $("#luaCode").classList.add("hidden");
    $("#luaEmpty").classList.remove("hidden");
    notice("Lua 生成失败：" + e.message, "luaNotice");
  } finally {
    btn.disabled = false;
  }
}

async function genNorm() {
  const text = $("#luaText").value.trim();
  if (!text) { notice("先把效果文本贴进来。", "luaNotice"); return; }
  const btn = $("#normBtn");
  btn.disabled = true;
  $("#normHint").textContent = "";
  try {
    const resp = await fetch("/api/normalize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    $("#luaText").value = data.text;
    const hits = (data.hits || []).map((h) => h.code).join("/");
    const fields = (data.fields || []).map((f) => `${f.raw}→${f.name}(${f.code})`);
    $("#normHint").textContent = `已标准化：${data.chars} 字`
      + (hits ? `；命中规则 ${hits}` : "；没有命中任何改写规则")
      + ((data.compressed || []).length ? `；同义压缩 ${(data.compressed || []).join("/")}` : "")
      + (fields.length ? `；字段 ${fields.join("、")}` : "")
      + (data.over_limit ? `；仍超过 ${data.limit} 字上限（官方文案一半以上都超，不影响生成）` : "")
      + (data.changed ? "" : "（文本本来就很规范）");
  } catch (e) {
    notice("标准化失败：" + e.message, "luaNotice");
  } finally {
    btn.disabled = false;
  }
}

/* ---------------- 使用指南（docs/user_guide.md → 弹窗） ---------------- */
async function openGuide() {
  const box = $("#guideBody");
  box.innerHTML = '<p class="diy-empty">加载中…</p>';
  $("#guideModal").classList.remove("hidden");
  $("#guideClose").focus();
  try {
    const resp = await fetch("/api/guide");
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    box.innerHTML = data.html;
  } catch (e) {
    box.innerHTML = '<p class="diy-empty">使用指南加载失败：' + String(e.message || e) + "</p>";
  }
}

function closeGuide() {
  $("#guideModal").classList.add("hidden");
}

/* ---------------- DIY 字段库 ---------------- */
async function openDiy() {
  $("#diyModal").classList.remove("hidden");
  $("#diyName").focus();
  $("#diyHint").textContent = "";
  await loadDiy();
}

function closeDiy() {
  $("#diyModal").classList.add("hidden");
}

async function loadDiy() {
  try {
    const resp = await fetch("/api/diy_fields");
    const data = await resp.json();
    renderDiy(data);
  } catch (e) {
    $("#diyHint").textContent = "读取失败：" + e.message;
  }
}

function renderDiy(data) {
  const fields = data.fields || [];
  const box = $("#diyList");
  box.innerHTML = "";
  if (!fields.length) {
    box.innerHTML = '<div class="diy-empty">还没有 DIY 字段。添加后，文本里写「「名字」」就会生成 IsSetCard。</div>';
  }
  for (const f of fields) {
    const row = document.createElement("div");
    row.className = "diy-row";
    const nm = document.createElement("span");
    nm.textContent = "「" + f.name + "」";
    const code = document.createElement("span");
    code.className = "diy-code";
    code.textContent = f.code;
    const del = document.createElement("button");
    del.className = "ghost mini danger";
    del.textContent = "删除";
    del.onclick = () => removeDiy(f.name);
    row.append(nm, code, del);
    box.append(row);
  }
  $("#diyHint").textContent = `共 ${fields.length} 个 DIY 字段；下一个自动编号 ${data.next_code || ""}`;
}

async function addDiy() {
  const name = ($("#diyName").value || "").trim();
  const code = ($("#diyCode").value || "").trim();
  if (!name) { $("#diyHint").textContent = "先填字段名。"; return; }
  const btn = $("#diyAdd");
  btn.disabled = true;
  try {
    const resp = await fetch("/api/diy_fields", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, code }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    $("#diyName").value = "";
    $("#diyCode").value = "";
    $("#diyHint").textContent = `已添加「${data.field.name}」→ ${data.field.code}`;
    await loadDiy();
  } catch (e) {
    $("#diyHint").textContent = "添加失败：" + e.message;
  } finally {
    btn.disabled = false;
  }
}

async function removeDiy(name) {
  if (!confirm(`删除 DIY 字段「${name}」？`)) return;
  try {
    const resp = await fetch("/api/diy_fields/" + encodeURIComponent(name), { method: "DELETE" });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    $("#diyHint").textContent = `已删除「${name}」`;
    await loadDiy();
  } catch (e) {
    $("#diyHint").textContent = "删除失败：" + e.message;
  }
}

async function downloadLua() {
  const text = $("#luaText").value.trim();
  if (!text) { notice("先把效果文本贴进来。", "luaNotice"); return; }
  const btn = $("#downloadLua");  btn.disabled = true;
  try {
    const resp = await fetch("/api/lua/file", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        name: "未命名DIY卡",
        kind: $("#f-kind").value || "效果",
        id: Number($("#f-id").value) || 99900001,
      }),
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      throw new Error(data.detail || ("HTTP " + resp.status));
    }
    const blob = await resp.blob();
    const cd = resp.headers.get("content-disposition") || "";
    const m = /filename="?([^";]+)"?/.exec(cd);
    const name = m ? m[1] : "c" + ($("#f-id").value || "99900001") + ".lua";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    flash(btn, "已下载 " + name);
  } catch (e) {
    notice("下载失败：" + e.message, "luaNotice");
  } finally {
    btn.disabled = false;
  }
}

/* ---------------- 测试反馈：输入 + 生成 + 修改 + 问题 → 单个文件 ----------------
   反馈面板在两页通用：① 页打包「原文 + 标准中文/日文」，② 页打包「效果文本 + Lua」。 */
function feedbackPayload() {
  if (currentView === "desc") {
    const d = lastDesc || {};
    return {
      text: ($("#query").value || d.query || "").trim(),
      name: "—",
      kind: "文本标准化",
      id: 0,
      mode: "normalize",
      author: ($("#fb-author").value || "").trim(),
      generated_lua: [
        "【中文】", d.text_cn || "",
        "", "【日本語】", d.text_ja || "（未生成）",
      ].join("\n"),
      generated_cn: d.text_cn || "",
      generated_ja: d.text_ja || "",
      norm_info: d.norm ? {
        chars: d.norm.chars,
        limit: d.norm.limit,
        over_limit: !!d.norm.over_limit,
        hits: (d.norm.hits || []).map((h) => h.code || h),
        compressed: d.norm.compressed || [],
        fields: (d.norm.fields || []).map((f) => `${f.raw}→${f.name}`),
        checks: d.norm.checks || [],
        ja_matched: d.ja_matched,
        ja_total: d.ja_total,
      } : {},
      edited_lua: $("#fb-edited").value || "",
      issue_type: $("#fb-issue").value,
      issue_note: $("#fb-note").value || "",
      sandbox: [],
      warnings: [],
      header_lora: false,
      engine: d.engine || "rules",
      elapsed_ms: d.elapsed_ms || 0,
    };
  }
  return {
    text: ($("#luaText").value || "").trim(),
    name: (lastGen && lastGen.name) || "未命名DIY卡",
    kind: $("#f-kind").value || "效果",
    id: (lastGen && lastGen.id) || Number($("#f-id").value) || 99900001,
    mode: "lua",
    author: ($("#fb-author").value || "").trim(),
    generated_lua: (lastGen && lastGen.code) || "",
    edited_lua: $("#fb-edited").value || "",
    issue_type: $("#fb-issue").value,
    issue_note: $("#fb-note").value || "",
    sandbox: (lastGen && lastGen.sandbox) || [],
    warnings: (lastGen && lastGen.warnings) || [],
    header_lora: !!(lastGen && lastGen.header),
    engine: (lastGen && lastGen.header) ? "rules+lora_header" : "rules",
    elapsed_ms: (lastGen && lastGen.elapsed) || 0,
  };
}

async function submitFeedback() {
  const payload = feedbackPayload();
  if (!payload.text) {
    $("#fbHint").textContent = currentView === "desc"
      ? "先在 ① 页输入原文并标准化一次，再反馈。"
      : "先在 ② 页贴效果文本并生成一次，再反馈。";
    return;
  }
  const btn = $("#fbBtn");
  btn.disabled = true;
  $("#fbHint").textContent = "提交中…";
  try {
    const resp = await fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    lastSubmittedPayload = JSON.stringify(payload);
    lastFeedbackId = data.id;
    $("#fbHint").textContent = `已记录（累计 ${data.count} 条），正在下载这次修改…`;
    window.location.href = "/api/feedback/export?id=" + encodeURIComponent(data.id);
  } catch (e) {
    $("#fbHint").textContent = "反馈提交失败：" + e.message;
  } finally {
    btn.disabled = false;
  }
}

/* 导出：导出「这一次修改」——内容改过就先提交成新记录再导出，不会把历史反馈打包。 */
async function exportFeedbackOne() {
  const payload = feedbackPayload();
  if (!payload.text) {
    $("#fbHint").textContent = currentView === "desc"
      ? "先在 ① 页输入原文并标准化一次，再导出。"
      : "先在 ② 页贴效果文本并生成一次，再导出。";
    return;
  }
  if (lastFeedbackId && JSON.stringify(payload) === lastSubmittedPayload) {
    window.location.href = "/api/feedback/export?id=" + encodeURIComponent(lastFeedbackId);
    return;
  }
  // 有未提交的改动（或还没提交过）：把当前这次修改记录成一条，再导单条
  await submitFeedback();
}

async function renderUnknownsFor(text) {
  const box = $("#unknownBox");
  try {
    const resp = await fetch("/api/fields", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: text }),
    });
    if (!resp.ok) return;
    const { unknowns = [] } = await resp.json();
    renderUnknowns(unknowns);
  } catch { /* 忽略 */ }
}

function renderUnknowns(unknowns) {
  const box = $("#unknownBox");
  pendingUnknowns = unknowns || [];
  if (!pendingUnknowns.length) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  box.classList.remove("hidden");
  box.innerHTML = '<div class="unknown-head">这些字段还没登记，确认一次以后同一字段直接套用</div>';
  pendingUnknowns.forEach((u, i) => {
    const row = document.createElement("div");
    row.className = "unknown-row";
    row.innerHTML = `<span class="unknown-label">${escapeHtml(u.label)}「${escapeHtml(u.token)}」</span>`
      + `<input id="code-in-${i}" placeholder="${escapeHtml(u.hint)}">`
      + `<button class="primary mini" data-i="${i}">记住</button>`
      + `<span class="unknown-msg" id="code-msg-${i}"></span>`;
    box.appendChild(row);
  });
  box.querySelectorAll("button[data-i]").forEach((btn) => {
    btn.onclick = () => saveCode(Number(btn.dataset.i));
  });
}

async function saveCode(i) {
  const u = pendingUnknowns[i];
  const input = $("#code-in-" + i);
  const msg = $("#code-msg-" + i);
  const code = (input.value || "").trim();
  if (!code) { msg.textContent = "先填编码"; return; }
  try {
    const resp = await fetch("/api/codes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: u.kind, token: u.token, code }),
    });
    const data = await resp.json();
    msg.textContent = data.message || (data.ok ? "已记住" : "失败");
    if (data.ok) genLua();
  } catch (e) {
    msg.textContent = "保存失败：" + e.message;
  }
}

/* ---------------- 事件 ---------------- */
function bindEvents() {
  $("#genBtn").onclick = generate;
  $("#luaBtn").onclick = genLua;
  $("#normBtn").onclick = genNorm;
  const diyBtn = $("#diyBtn");
  if (diyBtn) diyBtn.onclick = openDiy;
  const diyBtn2 = $("#diyBtn2");
  if (diyBtn2) diyBtn2.onclick = openDiy;
  $("#diyClose").onclick = closeDiy;
  $("#diyAdd").onclick = addDiy;
  $("#diyName").addEventListener("keydown", (e) => {
    if (e.key === "Enter") addDiy();
  });
  $("#diyCode").addEventListener("keydown", (e) => {
    if (e.key === "Enter") addDiy();
  });
  $("#diyModal").addEventListener("click", (e) => {
    if (e.target && e.target.id === "diyModal") closeDiy();
  });
  $("#guideBtn").onclick = openGuide;
  $("#guideClose").onclick = closeGuide;
  $("#guideModal").addEventListener("click", (e) => {
    if (e.target && e.target.id === "guideModal") closeGuide();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeGuide(); closeDiy(); }
  });
  $("#query").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) generate();
  });
  $("#luaText").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) genLua();
  });
  $("#toLuaBtn").onclick = () => {
    const text = lastDesc?.text_cn || $("#query").value.trim();
    if (!text) { notice("先生成一段标准文本。", "notice"); return; }
    $("#luaText").value = text;
    localStorage.setItem(LS_LAST_DESC, text);
    switchView("lua", true);
    genLua();
  };
  $("#clearBtn").onclick = () => {
    $("#query").value = "";
    $("#fieldChips").innerHTML = "";
    $("#empty").classList.remove("hidden");
    $("#descView").classList.add("hidden");
    $("#sources").classList.add("hidden");
    $("#copyBoth").classList.add("hidden");
    $("#metaText").textContent = "";
    notice("", "notice");
  };
  $("#clearLua").onclick = () => {
    $("#luaText").value = "";
    lastGen = null;
    $("#unknownBox").classList.add("hidden");
    $("#luaEmpty").classList.remove("hidden");
    $("#luaCode").classList.add("hidden");
    $("#copyLua").classList.add("hidden");
    $("#luaMeta").textContent = "";
    notice("", "luaNotice");
  };
  document.querySelectorAll("[data-copy]").forEach((b) => {
    b.onclick = () => {
      const text = b.dataset.copy === "cn" ? (lastDesc?.text_cn || "") : (lastDesc?.text_ja || "");
      copy(text).then(() => flash(b, "已复制"));
    };
  });
  $("#copyBoth").onclick = () => {
    const text = [lastDesc?.text_cn, lastDesc?.text_ja].filter(Boolean).join("\n\n");
    copy(text).then(() => flash($("#copyBoth"), "已复制"));
  };
  $("#copyLua").onclick = () => {
    copy($("#luaCode").textContent).then(() => flash($("#copyLua"), "已复制"));
  };
  $("#downloadLua").onclick = downloadLua;
  $("#fbBtn").onclick = submitFeedback;
  $("#fbAll").onclick = exportFeedbackOne;
}

function flash(btn, text) {
  const old = btn.innerHTML;
  btn.textContent = text;
  setTimeout(() => (btn.innerHTML = old), 1200);
}

function highlightLua(src) {
  const s = String(src || "");
  const re = /(--\[\[[\s\S]*?\]\]|--[^\n]*)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b|\b(local|function|end|if|then|elseif|else|return|not|and|or|for|in|do|while|repeat|until|break|nil|true|false)\b|\b(Duel|Card|Effect|Group|aux)\b/g;
  let out = "", last = 0, m;
  while ((m = re.exec(s)) !== null) {
    out += escapeHtml(s.slice(last, m.index));
    const cls = m[1] ? "tok-c" : m[2] ? "tok-s" : m[3] ? "tok-n" : m[4] ? "tok-k" : "tok-g";
    out += `<span class="${cls}">${escapeHtml(m[0])}</span>`;
    last = re.lastIndex;
  }
  return out + escapeHtml(s.slice(last));
}

function setLuaCode(text) {
  $("#luaCode").innerHTML = highlightLua(text);
}

async function refreshHealth() {
  const pill = $("#enginePill");
  try {
    const r = await fetch("/health");
    const h = await r.json();
    const ready = !!(h.model && h.model.ready);
    pill.className = "pill " + (h.status === "ok" ? "pill-ok" : "pill-err");
    pill.textContent = `服务正常 · ${ready ? "模型已加载" : "仅规则模式"} · ${h.corpus?.effect_pairs || 0} 句语料`;
    pill.title = ready ? `模型 ${h.model.model}｜${h.model.load_ms} ms` : (h.model?.error || "");
    if (h.usage_log && !document.getElementById("usageLink")) {
      const a = document.createElement("a");
      a.id = "usageLink";
      a.className = "pill pill-link";
      a.href = "/api/usage/export";
      a.textContent = "导出使用记录";
      a.title = `把使用记录发回给作者（本机路径：${h.usage_log}）`;
      const top = document.getElementById("utilityLinks");
      if (top) top.appendChild(a);
    }
    if (!document.getElementById("feedbackLink")) {
      const b = document.createElement("button");
      b.type = "button";
      b.id = "feedbackLink";
      b.className = "pill pill-link";
      b.textContent = "导出反馈文件";
      b.title = "只导出最近提交的那一条反馈（不再打包历史记录）";
      b.onclick = exportFeedbackOne;
      const top = document.getElementById("utilityLinks");
      if (top) top.appendChild(b);
    }
  } catch {
    pill.className = "pill pill-err";
    pill.textContent = "后端离线";
  }
}

/* ---------------- 通用 ---------------- */
function notice(msg, id) {
  const el = $("#" + (id || "notice"));
  if (!el) return;
  if (!msg) { el.classList.add("hidden"); el.textContent = ""; return; }
  el.textContent = msg;
  el.classList.remove("hidden");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function copy(text) {
  if (!text) return;
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand("copy"); ta.remove();
  }
}

function readHistory() {
  try { return JSON.parse(localStorage.getItem(LS_HISTORY) || "[]"); } catch { return []; }
}
function pushHistory(query) {
  const list = readHistory().filter((x) => x.query !== query);
  list.unshift({ query });
  localStorage.setItem(LS_HISTORY, JSON.stringify(list.slice(0, 10)));
  renderHistory();
}
function renderHistory() {
  const box = $("#history");
  const list = readHistory();
  box.innerHTML = "";
  if (!list.length) { box.innerHTML = '<span class="chip">还没有记录</span>'; return; }
  list.forEach((h) => {
    const b = document.createElement("button");
    b.className = "chip";
    b.textContent = h.query.length > 20 ? h.query.slice(0, 20) + "…" : h.query;
    b.title = h.query;
    b.onclick = () => { $("#query").value = h.query; generate(); };
    box.appendChild(b);
  });
}
