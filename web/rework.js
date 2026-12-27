"use strict";
const $ = (id) => document.getElementById(id);
function node(tag, text, cls) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function init(data) {
  const { faults, rows, direct, anchor } = data;
  if (faults.length !== 4 || rows.length !== 15) throw Error("实验数据不完整");
  const boxes = faults.map(({ name, title }, i) => {
    const field = node("label");
    const box = node("input");
    box.type = "checkbox";
    box.checked = true;
    box.value = String(1 << i);
    field.append(box, node("span", title), node("code", name));
    $("modules").append(field);
    return box;
  });
  const impact = (n) => (100 * (direct - n)) / direct;
  const difference = (n) =>
    Math.abs(impact(n)) < 0.005
      ? "持平"
      : (n > direct ? "多用 " : "节省 ") + Math.abs(impact(n)).toFixed(2) + "%";
  function show() {
    const mask = boxes.reduce(
      (a, b) => a + (b.checked ? Number(b.value) : 0),
      0,
    );
    const set = rows.find((s) => s.mask === mask);
    const overhead = Number($("extra").value);
    $("tokens").textContent = overhead.toLocaleString("zh-CN") + " token";
    const full = (set?.full.credits ?? anchor) + overhead * 0.0002;
    const line = (set?.line.credits ?? anchor) + overhead * 0.0002;
    const choices = [["Codex 独立开发", direct, "direct"]];
    if (set)
      choices.push(
        ["重写受影响的函数", full, "full"],
        ["只改错误行", line, "linefix"],
      );
    else choices.push(["初稿无误，直接保留", line, "linefix"]);
    const scale = Math.max(...choices.map((entry) => entry[1]));
    const h = Math.round((direct - line) / 0.0002);
    $("outcome").className = line > direct ? "negative" : "";
    $("outcome").replaceChildren(
      node(
        "strong",
        (set ? "逐行修复" : "直接保留") + " · " + difference(line),
      ),
      node(
        "span",
        set
          ? "同样的错误，重写函数预计" + difference(full) + "。"
          : "使用批次 009 原始测量作为起点。",
      ),
    );
    $("chart").replaceChildren();
    for (const [name, val, kind] of choices) {
      const label = node("div", null, "line");
      const num = node("strong", val.toFixed(5));
      if (kind !== "direct")
        num.append(node("small", difference(val), val > direct ? "loss" : ""));
      label.append(node("span", name), num);
      const bar = node("progress", null, kind);
      bar.setAttribute("aria-label", name + " " + val.toFixed(5) + " 分");
      bar.max = scale;
      bar.value = val;
      $("chart").append(label, bar);
    }
    const mode = set ? "逐行修复" : "保留初稿";
    $("threshold").textContent =
      h > 0
        ? mode +
          "还可多读约 " +
          h.toLocaleString("zh-CN") +
          " 个未缓存 token，再多就会抵消预计节省。"
        : h < 0
          ? mode +
            "比独立开发多用的积分，约相当于 " +
            (-h).toLocaleString("zh-CN") +
            " 个未缓存输入 token。"
          : mode + "与独立开发的折算积分持平。";
    $("tested").textContent = set
      ? "人为放入 " +
        set.files.length +
        " 处错误，9 个公开测试仍全部通过。独立检查出现 " +
        set.detected.toLocaleString("zh-CN") +
        " 次失败。两种修法均通过 9 个公开测试和 8,167 项独立检查。"
      : "未放入错误。批次 009 的初稿通过 9 个公开测试和 8,167 项独立检查。";
    $("explain").replaceChildren(
      ...faults
        .filter((_, i) => boxes[i].checked)
        .map((f) => node("li", f.detail)),
    );
  }
  $("modules").addEventListener("change", show);
  $("extra").addEventListener("input", show);
  $("reset").addEventListener("click", () => {
    boxes.forEach((b) => (b.checked = true));
    $("extra").value = 0;
    show();
  });
  $("layout").hidden = false;
  $("report").hidden = false;
  show();
}
async function main() {
  if (window.REWORK_DATA) {
    $("back").replaceWith(node("span", "返工成本对照 · 本机副本"));
    init(window.REWORK_DATA);
    return;
  }
  const r = await fetch("/rework-data");
  if (!r.ok) throw Error("读取实验记录失败");
  init(await r.json());
}
main().catch(() => {
  $("error").textContent =
    "实验记录暂时无法加载。请检查协作台服务和 010 的数据文件。";
});
