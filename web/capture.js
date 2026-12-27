"use strict";
const $ = (id) => document.getElementById(id);
let pending = false,
  list = [];
function resetResult() {
  $("copy").textContent = "复制接手指令";
  $("confirmed").checked = false;
  $("result").hidden = true;
  $("error").textContent = "";
}
function notice(message) {
  $("status").textContent = message;
}
function help() {
  const s = list.find((x) => x.batch + "-" + x.task === $("target").value);
  $("help").textContent = s
    ? s.goal +
      "。每行依次填写 " +
      s.args.join("、") +
      " 和预期结果，空格分隔，最多 20 行。仅核验整数和布尔值。"
    : "保存后由你在 Codex 对话里指定批次。不会自动发给 DeepSeek。";
  $("submit").textContent = s ? "本机核验并保存" : "保存图文任务";
}
async function read(path, options) {
  const r = await fetch(path, options);
  const data = await r.json();
  if (!r.ok) throw Error(data.error || "本机服务未能完成操作");
  return data;
}
const ready = read("/capture-options")
  .then((rows) => {
    list = rows;
    for (const x of list) {
      const op = document.createElement("option");
      op.textContent = "核验 #" + x.batch + " · " + x.title;
      op.value = x.batch + "-" + x.task;
      $("target").append(op);
    }
  })
  .catch(() => notice("候选列表暂时不可用，仍可提交文字。"));
function lock(on) {
  pending = on;
  for (const id of [
    "upload",
    "demo",
    "submit",
    "material",
    "confirmed",
    "goal",
    "target",
  ])
    $(id).disabled = on;
}
async function recognize(file) {
  if (pending) return;
  if (
    ($("material").value.trim() || (!file && $("goal").value.trim())) &&
    !confirm("替换现有材料" + (file ? "" : "和示例任务设置") + "？")
  )
    return;
  lock(true);
  resetResult();
  let img;
  try {
    const c = $("preview");
    if (file) {
      if (
        !["image/jpeg", "image/png", "image/webp"].includes(file.type) ||
        file.size > 12 * 1024 * 1024
      )
        throw Error("请选择 12 MB 内的 PNG、JPG 或 WebP 图片。");
      img = await createImageBitmap(file);
      if (
        img.width * img.height > 32000000 ||
        Math.min(img.width, img.height) < 16
      )
        throw Error("请裁剪到需要识别的区域。");
      const scale = Math.min(2, 2400 / Math.max(img.width, img.height));
      c.width = Math.round(img.width * scale);
      c.height = Math.round(img.height * scale);
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
    } else {
      await ready;
      const sample = list.find(
        (x) => x.batch === 7 && x.task === 1 && x.title === "计费时段",
      );
      $("target").value = sample ? "7-1" : "";
      $("goal").value =
        "前 15 分钟免费，超出后每开始 20 分钟计一段。请复核截图中各边界的段数。";
      help();
      c.width = 480;
      c.height = 280;
      const ctx = c.getContext("2d");
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, 480, 280);
      ctx.font = '32px "Microsoft YaHei", sans-serif';
      ctx.fillStyle = "#122e28";
      [
        "输入 15 预期 0",
        "输入 16 预期 1",
        "输入 35 预期 1",
        "输入 36 预期 2",
      ].forEach((x, i) => ctx.fillText(x, 110, 56 + 60 * i));
    }
    $("material").value = "";
    c.hidden = false;
    $("pick").textContent = "更换截图";
    notice("正在用 Windows 识别…");
    const rgba = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const pixels = new Uint8Array(c.width * c.height);
    for (let i = 0; i < pixels.length; i++)
      pixels[i] =
        (rgba[i * 4] * 77 + rgba[i * 4 + 1] * 150 + rgba[i * 4 + 2] * 29) >> 8;
    const r = await read("/capture-ocr", {
      method: "POST",
      headers: {
        "X-Relay": "desk",
        "Content-Type": "application/octet-stream",
        "X-Width": String(c.width),
        "X-Height": String(c.height),
      },
      body: pixels,
    });
    $("material").value = r.text
      .split("\n")
      .map((line) => {
        const match = line
          .normalize("NFKC")
          .replace(/\s/g, "")
          .match(/^输入(-?\d{1,10})预期(-?\d{1,10}|true|false)$/i);
        return match ? match[1] + " => " + match[2] : line;
      })
      .join("\n");
    const count = r.text.split("\n").length;
    notice(
      (!file && count !== 4 ? "示例应有 4 行，请人工核对。" : "") +
        "识别到 " +
        count +
        " 行。请检查漏行、数字和符号。",
    );
  } catch (err) {
    notice(err.message || "识别失败，仍可直接输入文字。");
  } finally {
    img?.close();
    lock(false);
    $("upload").value = "";
  }
}
$("form").oninput = resetResult;
$("confirmed").oninput = (e) => {
  e.stopPropagation();
  $("error").textContent = "";
};
$("target").onchange = help;
$("upload").onchange = (e) => {
  if (e.target.files.length) recognize(e.target.files[0]);
};
$("demo").onclick = () => recognize(null);
document.addEventListener("paste", (e) => {
  const f = e.clipboardData?.files[0];
  if (f) {
    e.preventDefault();
    recognize(f);
  }
});
$("form").onsubmit = async (e) => {
  e.preventDefault();
  if (pending) return;
  const t = $("target").value;
  const data = {
    text: $("material").value,
    goal: $("goal").value,
    confirmed: $("confirmed").checked,
    target: t ? t.split("-").map(Number) : null,
  };
  lock(true);
  $("error").textContent = "";
  try {
    const r = await read("/capture-save", {
      method: "POST",
      headers: { "X-Relay": "desk", "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    $("outcome").textContent =
      (r.duplicate ? "已存在" : "已保存") +
      " · 批次 " +
      r.id +
      (r.verification ? " · " + r.verification.note : "");
    $("open").href = "/#batch-" + r.id;
    $("prompt").textContent =
      "请用 relaydesk 接手图文批次 " + r.id + "，复核后回填结论。";
    $("result").hidden = false;
    $("result").scrollIntoView({ block: "nearest" });
  } catch (err) {
    $("error").textContent = err.message;
  } finally {
    lock(false);
  }
};
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("prompt").textContent);
    $("copy").textContent = "已复制";
  } catch {
    $("error").textContent = "请选中上方文字复制。";
  }
};
help();
