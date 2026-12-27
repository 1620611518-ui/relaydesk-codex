"use strict";
const $ = (id) => document.getElementById(id),
  main = $("main"),
  pop = $("pop"),
  mobile = location.hostname !== "127.0.0.1";
const paths = {
  play: "M6 4l13 8-13 8z",
  pause: "M8 5v14M16 5v14",
  plus: "M12 5v14M5 12h14",
  check: "M4 12l5 5L20 6",
  phone: "M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2M11 18h2",
  box: "M3 8l9-5 9 5v9l-9 5-9-5zM3 8l9 5 9-5M12 13v9",
  wallet: "M20 8H5a2 2 0 010-4h12v4M3 6v12a2 2 0 002 2h15V8M21 12h-6v4h6z",
  arrow: "M6 12h12m-5-5 5 5-5 5",
  close: "M6 6l12 12M18 6L6 18",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  list: "M4 6h2M4 12h2M4 18h2M10 6h10M10 12h10M10 18h10",
  code: "M7 6l-5 6 5 6M17 6l5 6-5 6M14 3l-4 18",
  doc: "M5 3h10l4 4v14H5zM9 11h6M9 15h4",
  refresh: "M4 10a8 8 0 0114-4l2 3m0-6v6h-6M20 14a8 8 0 01-14 4l-2-3m0 6v-6h6",
  off: "M12 2v9M6 5a9 9 0 1012 0",
  review: "M16 16l5 5M10 3a7 7 0 100 14 7 7 0 100-14",
  warn: "M12 8v5m0 3v.1M12 3l10 17H2z",
  copy: "M8 8h12v13H8zM15 5V3H4v13h1",
};
function icon(n) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[n]}"/></svg>`;
}
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
const btn = (action, text, glyph, cls = "") =>
  `<button class="${cls}" data-act="${action}">${glyph ? icon(glyph) : ""}${text}</button>`;
const yuan = (x) => "¥" + (x / 1e6).toFixed(x % 10000 ? 6 : 2);
const status = {
  waiting: "待执行",
  running: "执行中",
  retry: "待修复",
  review: "待审核",
  handoff: "待接手",
  blocked: "依赖阻塞",
  done: "已完成",
  uncertain: "待核账",
  budget: "预算暂停",
  ready: "待启动",
  paused: "已暂停",
  finished: "已结束",
};
const tag = (s) => `<span class="tag ${s}">${status[s]}</span>`;
const labels = { all: "全部", attention: "待处理", done: "已完成" };
let state,
  view = "all",
  selected = 0,
  which = -1,
  id = 0,
  cache = "",
  token = location.hash.slice(1),
  busy = false,
  toastTimer,
  version = 0;
if (mobile && token) history.replaceState(null, "", "/");
function toast(text) {
  $("toast").hidden = false;
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), 4400);
}
async function api(path, body) {
  const opts = {
    headers: mobile
      ? { "X-View": token }
      : { "X-Relay": "desk", "Content-Type": "application/json" },
    signal: AbortSignal.timeout(6500),
  };
  if (body) {
    opts.method = "POST";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path, opts),
    data = await r.json();
  if (!r.ok) throw Error(data.error || "请求未完成");
  return data;
}
async function update(force = false) {
  const v = ++version;
  try {
    const s = await api("/state" + (id && !mobile ? "/" + id : ""));
    if (v !== version) return;
    $("online").className = "ok";
    $("online").textContent = mobile ? "只读在线" : "本机在线";
    const key = JSON.stringify(s);
    if (!force && key === cache) return;
    cache = key;
    state = s;
    id = s.batch?.id || 0;
    render();
  } catch (e) {
    $("online").className = "bad";
    $("online").textContent = "已离线 · 信息可能过期";
    if (!state || mobile)
      main.innerHTML =
        "<h2>连接不可用</h2><p>请检查电脑是否在线，手机端需重新打开有效链接。</p>";
    cache = "";
  }
}
function render() {
  const { batch: b, wallet: w } = state;
  if (!b) return;
  const tasks = b.tasks;
  const count = (s) => tasks.filter((t) => t.state == s).length;
  const pending = count("review") + count("handoff");
  const completed = tasks.filter((t) =>
    ["review", "done", "handoff"].includes(t.state),
  ).length;
  const run = b.status === "running";
  if (!mobile)
    $("nav").innerHTML =
      btn("budget", "月度预算", "wallet", "link") +
      btn("share", state.viewer ? "查看分享" : "手机查看", "phone", "link") +
      btn("quit", "关闭服务", "off", "link");
  const budget = `<div class="money"><div>${icon("wallet")} 本月已记账</div><strong>${yuan(w.used + w.external)}</strong><span> / ¥30.00</span><div class="meter"><i class="m${Math.min(10, Math.ceil((w.limit - w.left) / 3e6))}"></i></div></div>`;
  const phase = b.channel
    ? {
        flash: "Codex · Flash 批量开发",
        patch: "Codex · Flash 修改建议",
        pro: "Codex · Pro 审查",
        offline: "Codex · 本地验收",
        capture: "图文 · 本机",
      }[b.channel]
    : b.live
      ? "OpenCode · DeepSeek"
      : b.offer
        ? "回执 " + esc(b.offer.slice(-6))
        : b.draft && !mobile
          ? "自定义 · 离线验收"
          : "离线演练";
  const options = mobile
    ? ""
    : `<select id="batch" aria-label="切换批次">${state.batches.map((x) => `<option value="${x.id}" ${x.id === id ? "selected" : ""}>#${String(x.id).padStart(3, "0")}　${esc(x.title)} · ${status[x.intake_state || x.status]}</option>`).join("")}</select>`;
  let controls = "";
  if (!mobile) {
    if (!run && tasks.some((t) => t.state === "running"))
      controls = "<span>当前请求结束后暂停</span>";
    else if (run) controls = btn("pause", "暂停队列", "pause", "solid");
    else if (b.status === "uncertain")
      controls = btn("settle", "核对费用", "wallet", "solid");
    else if (b.status !== "finished")
      controls = btn(
        "start",
        b.status === "ready" ? "启动批次" : "继续执行",
        "play",
        "solid",
      );
    controls += btn("relay", "Codex 协作", "box");
    controls += '<a class="button" href="/capture">图文任务</a>';
    controls += '<a class="button" href="/rework">返工成本对照</a>';
    controls += btn(
      "add",
      "导入任务单",
      "plus",
      b.status === "finished" ? "solid" : "",
    );
  }
  main.innerHTML = `<div class="titlebar"><div><div class="over">${mobile ? "只读看板" : "工作台"}<b>/</b> 批次 ${String(id).padStart(3, "0")} <span class="mode">${phase}</span></div>
 <h1>${mobile ? "任务进度" : b.channel === "capture" ? esc(tasks[0].spec.title) : esc(b.title)} ${tag(b.channel === "capture" ? tasks[0].state : b.status)}</h1></div><div class="actions">${controls}</div></div>
 ${b.offer && !mobile ? `<div class="receipt">${icon("check")}<span>离线演练 · ${Date.now() / 1000 - b.accepted < 1800 ? "近半小时的最新演练统计可由 GPT 只读查询" : "演练回执已停止分享"}</span></div>` : ""}
 ${!mobile && b.channel ? relayInfo(b) : ""}
 <section class="summary"><div class="progress"><div class="gauge p${Math.round((completed / tasks.length) * 12)}"><b>${completed}<small>/${tasks.length}</small></b></div>
 <div><b>任务进度</b><p>${count("blocked") ? count("blocked") + " 项依赖阻塞" : run ? "串行执行中" : "已处理 " + completed + " 项"}</p></div></div>
 <div class="stat"><div>${icon("review")} 待审核</div><strong>${count("review")}</strong> 项</div>
 <div class="stat"><div>${icon("warn")} 需接手</div><strong>${count("handoff")}</strong> 项</div>${budget}</section>
 <div class="section"><h2>任务队列</h2>${options}<span class="time">更新于 ${b.updated.slice(5, 16).replace("T", " ")}</span></div>
 <div id="stage"></div>
  <footer>${mobile ? "匿名进度 · 无操作权限" : b.channel === "capture" ? "本机图文任务 · 未保存原图" : b.live ? "仅向 DeepSeek 发送已确认的任务字段和前次验证反馈" : "使用任务单中的候选答案，本机未调用付费模型"}<span>${mobile ? "每 2 秒检查一次" : "主项目保持不变 · 合并前需 Codex 审核"}</span></footer>`;
  if (mobile) {
    $("stage").innerHTML = tasks
      .map(
        (t, i) =>
          `<div class="phoneRow"><b>任务 ${i + 1}</b><span>${t.resolved ? "Codex" : t.report ? "本地检查" : b.live ? "DeepSeek" : "离线演练"}</span>${tag(t.state)}<small>修复 ${Math.max(0, t.tries - 1)}${b.live && b.retry_limit ? "/" + b.retry_limit : " 次"}</small></div>`,
      )
      .join("");
    return;
  }
  draw();
}
function draw() {
  const b = state.batch,
    tasks = b.tasks;
  const visible = tasks
    .map((t, i) => i)
    .filter(
      (i) =>
        view === "all" ||
        (view === "resolved" && !!tasks[i].resolution) ||
        (view === "attention"
          ? ["review", "handoff", "uncertain"].includes(tasks[i].state)
          : view === "done" && tasks[i].state === "done"),
    );
  if (!visible.includes(selected)) {
    selected = visible[0] ?? 0;
    which = -1;
  }
  const fixed = tasks.filter((t) => t.resolution).length;
  const tabs = Object.entries(
    fixed ? { ...labels, resolved: "接手记录 " + fixed } : labels,
  )
    .map(([k, v]) =>
      btn("filter:" + k, v, null, view === k ? "tab active" : "tab"),
    )
    .join("");
  const rows = visible
    .map((i) => {
      const t = tasks[i],
        s = t.spec,
        report = s.kind === "report";
      return `<button class="row ${selected === i ? "picked" : ""}" data-act="select:${i}">
  <span class="idx">${String(i + 1).padStart(2, "0")}</span><span class="task"><b>${esc(s.title)}</b><small>${s.kind === "capture" ? "图文材料" : report ? "本地程序" : s.files ? Object.keys(s.files).length + " 份片段" : esc(s.file)}${s.depends ? " · 依赖 " + s.depends.join("、") : ""}</small></span>
  <span class="who">${s.kind === "capture" || t.resolution ? "Codex" : report ? "本地程序" : b.live ? "DeepSeek" : b.draft || b.channel ? "本地验收" : "模拟开发"}</span>
  <span class="tries">${s.kind === "capture" || report || s.files || (b.live && b.round_limit === 1) ? "—" : b.live ? Math.max(0, t.tries - 1) + " / " + (b.round_limit ? b.round_limit - 1 : 2) : Math.max(0, t.tries - 1) + " 次"}</span>${tag(t.state)}</button>`;
    })
    .join("");
  $("stage").innerHTML =
    `<div class="panel queue"><div class="toolbar">${tabs}</div><div class="cols"><span>序号</span><span>任务名称</span><span>执行方</span><span>修复</span><span>状态</span></div>
 ${rows || '<p class="empty">当前筛选下没有任务</p>'}
 <div class="export">${tasks.some((t) => ["handoff", "blocked"].includes(t.state)) ? `<a class="button solid" href="/issues/${id}">${icon("warn")}只导出异常</a>` : ""}<a class="button" href="/review/${id}">${icon("download")}完整审核单</a>
 <a class="button" href="/brief/${id}">${icon("doc")}进度简报</a></div></div>
 <aside class="panel detail">${visible.length ? details(tasks[selected]) : "<p>选择其他筛选项查看详情</p>"}</aside>`;
}
function relayInfo(b) {
  if (b.channel === "capture")
    return (
      '<div class="receipt">' +
      icon("doc") +
      "<span>仅保存文字 · 未调用付费模型 · " +
      (b.tasks[0].receipt ? "Codex 已回填结论" : "等待在 Codex 对话中接手") +
      "</span></div>"
    );
  const rounds = b.group_usage || [];
  const total = rounds.reduce((sum, r) => sum + r.cost, b.reconciled_cost || 0);
  const fixed = b.tasks.filter((t) => t.resolution).length;
  const local = b.tasks.reduce(
    (sum, t) => sum + (t.spec.local_cases?.length || 0),
    0,
  );
  const publicCount = b.tasks.reduce(
    (sum, t) => sum + (t.spec.cases?.length || 0),
    0,
  );
  const info =
    rounds.length || b.reconciled_cost != null
      ? `${rounds.length + Number(b.reconciled_cost != null)} 次请求 · 本批估算 ${yuan(total)}`
      : b.live
        ? "启动前需在本机核对内容与费用"
        : "离线验收 · ¥0.00";
  const counts = local
    ? ` · 公开用例 ${publicCount} 项 · 本地复核 ${local} 项`
    : "";
  const resolved = fixed ? ` · Codex 接手 ${fixed} 项` : "";
  return `<div class="receipt">${icon("check")}<span>${info}${counts}${resolved} · 仅生成候选，未合并</span></div>`;
}
function details(t) {
  if (t.spec.kind === "capture") {
    const s = t.spec,
      v = s.verification;
    return `<h3>${esc(s.goal)}</h3>
      ${v ? `<div class="note ${v.passed ? "positive" : "negative"}">批次 ${v.batch} · 第 ${v.task} 项 · ${esc(v.note)}</div><p>${esc(v.goal)}</p>` : ""}
      <details open><summary>已核对的材料</summary><pre>${esc(s.material)}</pre></details>
      ${t.receipt ? `<h3>Codex 结论</h3><pre>${esc(t.receipt)}</pre>` : `<p>在本工作区的 Codex 对话中发送</p><pre>请用 relaydesk 接手图文批次 ${id}，复核后回填结论。</pre>`}`;
  }
  const s = t.spec,
    h = t.resolution ? [...t.history, t.resolution] : t.history,
    k = which < 0 ? h.length - 1 : which,
    a = h[k];
  const trace = h
    .map((x, i) =>
      btn(
        "history:" + i,
        x === t.resolution ? "Codex 接手" : i ? "修复 " + i : "首次提交",
        x.ok ? "check" : "close",
        "trace " + (x.ok ? "pass " : "fail ") + (k === i ? "chosen" : ""),
      ),
    )
    .join("");
  const caseList = (title, rows) =>
    rows?.length
      ? `<details><summary>${title} · ${rows.length} 项</summary>${rows
          .map(
            (c) =>
              `<div class="case"><code>${esc(c.slice(0, -1).join(", "))}</code>${icon("arrow")}<code>${esc(c.at(-1))}</code></div>`,
          )
          .join("")}</details>`
      : "";
  const diff = a?.diff
    .split("\n")
    .slice(3)
    .filter(Boolean)
    .map(
      (l) =>
        `<div class="${l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : ""}">${esc(l)}</div>`,
    )
    .join("");
  return `<div class="detailtop"><span>${icon("code")} 任务详情</span> <small>${h.length} 次提交</small></div>
 <h3>${esc(s.title)}</h3><p>${esc(s.goal || "汇总依赖任务的验收结果")}</p>
 <div class="tracebar">${trace}</div>
 <div class="note ${a ? (a.ok ? "positive" : "negative") : ""}">${esc(a?.note || t.note)}</div>
 ${
   s.files
     ? Object.entries(s.files)
         .map(
           ([name, text]) =>
             `<details><summary>${esc(name)} · 原始片段</summary><pre>${esc(text)}</pre></details>`,
         )
         .join("")
     : ""
 }
 ${a?.proposal ? `<div class="code"><div class="file">待核实的模型建议</div><pre>${esc(JSON.stringify(a.proposal, null, 2))}</pre></div>` : ""}
 ${s.file ? `<div class="code"><div class="file">${esc(s.file)} <span>${a ? "候选差异" : "原始表达式"}</span></div><pre>${a ? diff || "没有可用差异" : esc(s.before)}</pre></div>` : ""}
 ${a?.tokens ? `<p>输入 ${a.tokens[0]} · 输出 ${a.tokens[1]} tokens · ${yuan(a.cost)}</p>` : ""}
 ${caseList(s.local_cases ? "公开用例" : "验收用例", s.cases)}
 ${caseList("本地复核", s.local_cases)}
 ${caseList("接手追加", a?.cases)}
 <div class="next">${icon("arrow")} ${{ review: "交由 Codex 批量审核", handoff: "停止重试，交由 Codex 接手", blocked: "等待依赖问题解决后重新导入", done: "已自动验收", uncertain: "先核账，本次不会重发" }[t.state] || "由本地队列处理"}</div>`;
}
function modal(title, html) {
  pop.innerHTML = `<div class="section"><h2>${title}</h2>${btn("close", "关闭", "close", "link")}</div>${html}<p role="alert" id="error"></p>`;
  if (!pop.open) pop.showModal();
}
const right = (...buttons) =>
  '<div class="right">' + buttons.join("") + "</div>";
function amount(x = 0) {
  return `<input id="amount" type="number" min="0" max="30" step="0.000001" value="${x / 1e6}" aria-label="费用（元）">`;
}
let draft, quote;
function draftPrompt(paid) {
  const task = {
    title: "Double",
    file: "double.py",
    goal: "Double x",
    args: ["x"],
    before: "x",
    cases: [
      [0, 0],
      [2, 4],
    ],
  };
  if (!paid) task.answers = ["x*2"];
  const example = JSON.stringify({ title: "Demo", tasks: [task] });
  return `请把下面的虚构需求拆成 1 至 3 项任务。仅输出一个可点击的 Markdown 链接 [在本机预览](http://127.0.0.1:8787/draft#v1=这里替换成编码后的JSON)。不要打开链接、不要调用工具。只用虚构数据，链接会留在聊天中。
JSON 结构示例 ${example}
用简短中文标题和目标，文件名用唯一的小写英文 .py。每项为只涉及整数或布尔值的 Python 单行返回表达式，支持比较、加减乘、整除、取余和条件表达式，无函数调用。before 写待修正的表达式。cases 中每组末项是期望值，至少包含一个能暴露原错误的边界值。依赖前序任务可加 depends:[1]。${paid ? "不提供 answers。只生成待确认的开发任务。" : "answers 写 1 至 3 个候选表达式，供本机离线验收。"}
将紧凑 JSON 用 URL 百分号编码，汉字可原样保留。引号写 %22，空格写 %20，百分号写 %25，括号写 %28 和 %29。示例链接 http://127.0.0.1:8787/draft#v1=${encodeURIComponent(example)}
需求如下
`;
}
async function openDraft() {
  const encoded = token;
  token = "";
  history.replaceState(null, "", "/");
  await update();
  try {
    if (!encoded.startsWith("v1=") || encoded.length > 48003)
      throw Error("链接缺少任务内容或过长，请重新生成。");
    const raw = decodeURIComponent(encoded.slice(3));
    const info = await api("/draft-check", { raw });
    if (info.id) {
      id = info.id;
      selected = 0;
      await update(true);
      return toast("已打开原批次，没有重复创建");
    }
    draft = { raw, confirm: info.live ? "prepare-only" : "offline" };
    const rows = info.plan.tasks
      .map(
        (t, i) =>
          `<details><summary>${i + 1}. ${esc(t.title)} · ${t.cases ? t.cases.length + " 个用例" : "本地汇总"}</summary><pre>${esc(JSON.stringify(t, null, 2))}</pre></details>`,
      )
      .join("");
    modal(
      "预览自定义任务",
      `<div class="note ${info.live ? "negative" : "positive"}">${info.live ? "OpenCode + DeepSeek · 只保存草稿，付费发送需另行确认" : "离线验收 · ¥0 · 使用链接内的候选答案"}</div><h3>${esc(info.plan.title)}</h3><p>${info.plan.tasks.length} 项任务，展开核对内容。此链接来自外部，请确认来源和用例。</p>${rows}<p>导入后仍需本机启动。NexusDock 不会收到这批任务的内容或结果。</p>` +
        right(
          btn("close", "取消"),
          btn(
            "draft-save",
            info.live ? "仅保存待确认任务" : "导入离线任务",
            "check",
            "solid",
          ),
        ),
    );
  } catch (e) {
    modal(
      "无法预览任务",
      `<p>${esc(e instanceof URIError ? "链接编码不完整" : e.message)}</p><p>未创建任务。可请 GPT 重新生成链接，或手动导入 JSON。</p>` +
        right(btn("close", "关闭"), btn("add", "导入任务单", "plus", "solid")),
    );
  }
}
async function act(action) {
  const [key, arg] = action.split(":"),
    b = state.batch,
    w = state.wallet;
  if (key === "close") return pop.close();
  if (key === "relay") {
    const rounds = b.group_usage || [];
    const lines = rounds
      .map(
        (r, i) =>
          `<div class="case"><b>${i ? "修复 " + i : "首轮"} · ${r.sent.length} 题</b><span>${r.failed.length ? "未通过 " + r.failed.join("、") + " 号" : "全部通过"}</span><small>${yuan(r.cost)}</small></div>`,
      )
      .join("");
    return modal(
      "Codex 协作",
      `<p>在当前项目的 Codex 对话里描述任务。你可以先做本机验收，或让 Codex 准备 DeepSeek 开发和审查任务。</p><div class="note positive">请用协作台检查预算，按批次汇总结果，只列出需要我接手的问题。</div><p>付费任务会先在本机等待确认。独立规则合并发送，默认一轮，最多追加两轮修复。代码片段只生成修改建议或审查意见。</p>${lines ? "<h3>本批请求记录</h3>" + lines : ""}` +
        right(
          btn("offers", "ChatGPT 派单", "box"),
          btn("close", "完成", "check", "solid"),
        ),
    );
  }
  if (key === "draft-prompt") {
    const prompt = draftPrompt(arg === "paid");
    let copied = true;
    try {
      await navigator.clipboard.writeText(prompt);
    } catch {
      copied = false;
    }
    modal(
      arg === "paid" ? "DeepSeek 开发要求" : "离线验收要求",
      `<p class="note positive">${copied ? "已复制。粘贴到 ChatGPT，在末尾补上虚构需求。" : "请手动复制下方内容，粘贴到 ChatGPT 并补上虚构需求。"}</p>
      <textarea id="prompt" aria-label="派单要求" readonly>${esc(prompt)}</textarea>
      <p>如果粘贴为空，点选文本后按 Ctrl+A、Ctrl+C。只用虚构数据，链接会留在聊天中。</p>` +
        right(btn("offers", "返回"), btn("close", "完成", "check", "solid")),
    );
    $("prompt").select();
    return;
  }
  if (key === "offers") {
    const q = await api("/handoff");
    const choices = Object.entries(q.offers)
      .map(
        ([kind, k]) =>
          `<a class="case offer" href="/offer/${esc(k)}"><span>${kind === "hours" ? "跨日计时与计费复核" : "订单与预约规则"}<small>${kind === "hours" ? "复核 7 个用例" : "查看重试与转交"}</small></span>${icon("arrow")}</a>`,
      )
      .join("");
    return modal(
      "GPT 派单",
      `<h3>自定义开发任务</h3><p>复制要求，在 ChatGPT 末尾补充需求，再点回复中的链接。只用虚构数据，链接会保留在聊天中。</p>${right(btn("draft-prompt:offline", "复制离线要求", "copy", "solid"), btn("draft-prompt:paid", "复制 DeepSeek 开发要求", "copy"))}<p>离线验收由 GPT 给候选答案。DeepSeek 由本机单独确认费用后开发。自定义结果仅保存在本机。</p><h3>固定演练</h3><p>在 ChatGPT 选择 NexusDock，发送下面这句话，或直接选模板。</p><div class="note positive">只调用 agentdock_context，给我跨日计时演练的本机确认链接。</div>${choices}<p>固定演练的回执可由 GPT 查询。</p>` +
        right(btn("demo", "普通本地演练", "refresh")),
    );
  }
  if (key === "filter") {
    view = arg;
    which = -1;
    return draw();
  }
  if (key === "select") {
    selected = +arg;
    which = -1;
    draw();
    if (matchMedia("(max-width:920px)").matches)
      document
        .querySelector(".detail")
        .scrollIntoView({ block: "nearest", behavior: "smooth" });
    return;
  }
  if (key === "history") {
    which = +arg;
    return draw();
  }
  if (key === "gpt") {
    const paid = $("mode").value === "paid";
    const example = (await api("/sample", { live: paid })).tasks[0];
    const prompt =
      "请把下方需求拆成可交给本地协作台的 JSON 任务单。仅输出 JSON，不加代码围栏。格式参照 " +
      JSON.stringify({ title: "示例批次", tasks: [example] }) +
      " 。每项为一个纯 Python 整数或布尔函数的返回表达式，不写 return，不用函数调用或外部文件。支持比较、条件表达式、加减乘、整除和取余。每个 cases 数组末项为预期值，布尔预期用 JSON 的 true/false。file 是不重复的小写英文文件名，以 .py 结尾。依赖前序任务可加 depends:[1]。" +
      (paid
        ? "不含 answers。"
        : "answers 提供 1 至 3 个候选表达式，由本机依次验收。") +
      "只使用虚构资料，最多 12 项。需求如下：";
    await navigator.clipboard.writeText(prompt);
    $("error").textContent = "已复制。粘贴给 ChatGPT 后，在末尾补充需求。";
    return;
  }
  if (key === "copy") {
    await navigator.clipboard.writeText($("url").value);
    return toast("链接已复制");
  }
  if (key === "budget")
    return modal(
      "月度预算 · " + w.month,
      [
        ["调度台估算", w.used],
        ["预留与待核账", w.held],
        ["外部用量", w.external],
        ["可用余额", w.left],
      ]
        .map(([t, x]) => `<div class="case">${t}<b>${yuan(x)}</b></div>`)
        .join("") +
        "<p>每月上限 30 元。按 Flash 高峰无缓存价估算，每次调用先预留 0.05 元。外部工具的支出需要手动登记，实际以账单为准。</p><label>本月其他工具的累计费用（元）" +
        amount(w.external) +
        "</label>" +
        right(btn("external", "更新外部用量", null, "solid")),
    );
  if (key === "settle")
    return modal(
      "核对未结算请求",
      "<p>先查 DeepSeek 账单，填入这一次中断的实际费用。确认后释放预留，将该任务转为待接手。不会重发。</p>" +
        amount() +
        right(btn("reconcile", "确认核账", null, "solid")),
    );
  if (key === "quit")
    return modal(
      "关闭本机服务",
      "<p>任务记录将保留，手机连接会断开。下次运行 python desk.py 即可重新打开。</p>" +
        right(btn("stop", "关闭服务", "off", "solid")),
    );
  if (key === "share") {
    if (state.viewer)
      return modal(
        "手机只读链接",
        `<p>同一 Wi-Fi 下打开。${new Date(state.expires * 1000).toLocaleTimeString()} 失效，分享期间请保管好链接。</p><img class="qr" alt="手机扫码查看匿名进度" src="/view.png"><input readonly id="url" value="${esc(state.viewer)}">` +
          right(
            btn("copy", "复制链接", "copy"),
            btn("unshare", "立即关闭", null, "solid"),
          ),
      );
    return modal(
      "手机查看",
      "<p>在电脑的局域网地址开启 30 分钟只读页面。仅显示最近批次的序号、执行方、状态、次数和费用，隐藏任务名、代码与操作入口。</p><p>链接使用 HTTP，知道链接的人可在同一网络访问。只在可信的私人 Wi-Fi 开启。不会修改防火墙。</p>" +
        right(btn("enable", "开启匿名只读页", "phone", "solid")),
    );
  }
  if (key === "add") {
    const plan = await api("/sample", {});
    return modal(
      "导入任务单",
      `<p>粘贴 ChatGPT 生成的 JSON。每项限定为一个 Python 返回表达式，支持整数和布尔值。导入后先预览。</p>
  <select id="mode" aria-label="任务模式"><option value="offline">离线验收 · 使用 answers，不收费</option><option value="paid">OpenCode + DeepSeek · 需另行确认费用</option></select>
  <textarea id="plan" spellcheck="false" aria-label="任务单 JSON">${esc(JSON.stringify(plan, null, 2))}</textarea>` +
        right(
          btn("gpt", "复制给 ChatGPT", "copy"),
          btn("template", "示例", "refresh"),
          btn("import", "校验并导入", "check", "solid"),
        ),
    );
  }
  if (key === "template") {
    $("plan").value = JSON.stringify(
      await api("/sample", { live: $("mode").value === "paid" }),
      null,
      2,
    );
    return;
  }
  if (key === "start" && b.live) {
    if (b.channel) {
      const q = await api("/quote", { id: b.id });
      quote = { id: b.id, confirm: q.confirm };
      const contents = q.messages.map((m) => m.content).join("\n\n");
      return modal(
        "确认付费派发",
        `<div class="over">批次 ${b.id} · ${esc(q.model)}</div><h3>${esc(b.title)}</h3><p>最多 ${q.max_calls} 次请求，累计预留不超过 ${yuan(q.reserve_micro)}。${b.channel === "flash" && q.max_calls > 1 ? "修复时只重发失败项及其上次候选与反馈。" : "仅请求一次，不自动修改文件。"}${q.local_checks ? `另有 ${q.local_checks} 项用例只在本机验证。` : ""}请核对下方内容是否允许发给 DeepSeek。确认页 5 分钟内有效。</p><pre class="preview">${esc(contents)}</pre>` +
          right(
            btn("close", "取消"),
            btn("relay-paid", "确认发送并计费", "play", "solid"),
          ),
      );
    }
    const send = b.tasks.filter(
      (t) => ["waiting", "retry"].includes(t.state) && t.spec.file,
    );
    const max = send.reduce((sum, t) => sum + 3 - t.tries, 0);
    return modal(
      "确认付费派发",
      `<p>本批次最多还会调用 ${max} 次 DeepSeek Flash，累计按最多 ${yuan(max * 50000)} 预留。由 OpenCode 通过本机转接，仅发送下列内容和本次任务前一轮的表达式、验收反馈。仅提交获准分享的脱敏样例。</p><pre class="preview">${esc(
        JSON.stringify(
          send.map(({ spec: { goal, args, before, cases } }) => ({
            goal,
            args,
            before,
            cases,
          })),
          null,
          2,
        ),
      )}</pre>` + right(btn("paid:" + b.id, "确认发送并计费", "play", "solid")),
    );
  }
  let url = "/" + key,
    body = { id };
  if (key === "draft-save") body = draft;
  if (key === "relay-paid") {
    if (!quote || quote.id !== id) throw Error("当前批次已变更，请重新核对");
    url = "/start";
    body = quote;
    quote = null;
  }
  if (key === "accept") {
    body = { ticket: incoming, confirm: "offline" };
  }
  if (key === "paid") {
    url = "/start";
    body.confirm = "send-" + arg;
  }
  if (key === "external" || key === "reconcile") {
    if (!$("amount").value || !$("amount").checkValidity())
      throw Error("请填写有效金额");
    body.amount = Math.round(1e6 * Number($("amount").value));
  }
  if (key === "enable" || key === "unshare") {
    url = "/view";
    body.on = key === "enable";
    body.confirm = "summary-only";
  }
  if (key === "import") {
    url = "/add";
    body.live = $("mode").value === "paid";
    body.confirm = "preview-paid";
    try {
      body.plan = JSON.parse($("plan").value);
    } catch {
      throw Error("JSON 格式有误，请检查逗号和引号");
    }
  }
  const result = await api(url, body);
  if (key === "accept") history.replaceState(null, "", "/");
  pop.close();
  if (key === "stop") {
    clearInterval(poll);
    $("online").textContent = "已关闭";
    main.innerHTML = "<h2>服务已关闭</h2>";
    $("nav").innerHTML = "";
    return;
  }
  if (result.id && result.id !== id) {
    id = result.id;
    if (location.pathname === "/")
      history.replaceState(null, "", "/#batch-" + id);
    view = "all";
    selected = 0;
    which = -1;
  }
  await update(true);
  if (key === "enable") return act("share");
  if (key === "import" || key === "draft-save") toast("已导入，核对后再启动");
}
document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-act]");
  if (!el || busy || mobile) return;
  busy = true;
  try {
    await act(el.dataset.act);
  } catch (err) {
    if (pop.open) $("error").textContent = err.message;
    else toast(err.message);
  } finally {
    busy = false;
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "batch") {
    id = Number(e.target.value);
    if (location.pathname === "/")
      history.replaceState(null, "", "/#batch-" + id);
    selected = 0;
    which = -1;
    view = "all";
    update(true);
  }
});
const incoming =
  !mobile &&
  location.pathname.match(/^\/offer\/((rules|hours)-[a-f0-9]{20})$/)?.[1];
async function init() {
  if (!mobile && /^batch-[1-9]\d{0,12}$/.test(token))
    id = Number(token.slice(6));
  if (!mobile && location.pathname === "/draft") return openDraft();
  if (!incoming) return update();
  let info;
  try {
    info = await api("/offer-info/" + incoming);
    if (info.id) id = info.id;
  } catch (e) {
    await update();
    history.replaceState(null, "", "/");
    return modal(
      "无法打开任务",
      `<p>${esc(e.message)}</p>` +
        right(btn("offers", "查看可用演练", "box", "solid")),
    );
  }
  await update();
  if (info.id) {
    history.replaceState(null, "", "/");
    return toast("已打开原批次，没有重复创建");
  }
  const rows = info.items
    .map(
      (x) =>
        `<div class="case"><b>${esc(x.title)}</b><small>${x.cases ? x.cases + " 个用例" : "本地汇总"}</small></div>`,
    )
    .join("");
  modal(
    "确认离线演练",
    `<div class="over">本机模板 · 回执 ${esc(incoming.slice(-6))}</div><h3>${esc(info.title)}</h3>${rows}
    <p>仅使用预设候选，费用 ¥0。不访问真实项目，不调用模型。</p>
    <p>确认后 30 分钟内，NexusDock 查询可看到最新演练的类型、回执号和汇总数字。链接有效至 ${new Date(info.expires * 1000).toLocaleTimeString()}。</p>` +
      right(btn("close", "取消"), btn("accept", "确认并启动", "play", "solid")),
  );
}
init();
const poll = setInterval(
  () => {
    if (!busy) update();
  },
  mobile ? 2000 : 1300,
);
