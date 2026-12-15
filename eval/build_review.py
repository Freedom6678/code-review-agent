"""生成一个网页版标注/复核工具：eval/review.html

为什么不用 Excel：
Excel 里只有一行代码，判断"这到底是不是真问题"需要看上下文。
这个页面把每条告警前后各 8 行都带出来，目标行高亮，
按 1/2/3 就能标，标完导出 CSV。

如果 labels.csv 里已有 AI 预标注（label/note），页面会把它显示出来，
按 Enter 表示同意、1/2/3 表示改判；只有人工点过的才算「已复核」。
复核记录存在浏览器 localStorage 里，导出会带上未复核条的 AI 标注。

用法：
    python -m eval.build_review
然后双击 eval/review.html（纯静态页面，不需要起服务）。
"""

from __future__ import annotations

import argparse
import csv
import html
import json
from pathlib import Path

CONTEXT = 8

_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>告警标注</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 24px;
    font: 15px/1.6 -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
    background: #f6f7f9; color: #1a1a1a;
  }
  @media (prefers-color-scheme: dark) {
    body { background: #16181d; color: #e6e8eb; }
    .card { background: #1e2128; box-shadow: none; border: 1px solid #2c303a; }
    pre { background: #14161a; }
  }
  .wrap { max-width: 900px; margin: 0 auto; }
  .head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
  .bar { height: 6px; background: #d8dbe1; border-radius: 3px; overflow: hidden; margin-bottom: 20px; }
  .bar i { display: block; height: 100%; width: 0; background: #2f7cf6; transition: width .2s; }
  .card { background: #fff; border-radius: 12px; padding: 20px 22px; box-shadow: 0 1px 3px rgba(0,0,0,.08); }
  .meta { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 10px; }
  .tag { font-size: 12px; padding: 2px 8px; border-radius: 999px; background: #e8eefc; color: #2f5db8; }
  .tag.tool { background: #eef7ee; color: #2e7d32; }
  .loc { font-family: ui-monospace, Consolas, monospace; font-size: 13px; opacity: .7; }
  .msg { font-size: 15px; margin: 6px 0 14px; }
  .ai { font-size: 13px; background: #eef2ff; color: #3b4a8c; border-radius: 8px;
        padding: 6px 10px; margin-bottom: 10px; }
  @media (prefers-color-scheme: dark) { .ai { background: #232a42; color: #b9c6ff; } }
  pre { margin: 0; padding: 14px 16px; background: #f2f4f7; border-radius: 8px; overflow-x: auto;
        font: 13px/1.55 ui-monospace, Consolas, monospace; }
  .ln { color: #98a0ad; user-select: none; display: inline-block; width: 3em; text-align: right; margin-right: 12px; }
  .hit { background: #fff3cd; display: block; }
  @media (prefers-color-scheme: dark) { .hit { background: #4a3c15; } }
  .actions { display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap; }
  button { font: inherit; padding: 9px 18px; border-radius: 8px; border: 1px solid #cfd4dc;
           background: #fff; cursor: pointer; }
  button:hover { border-color: #2f7cf6; }
  button.true { border-color: #2e7d32; color: #2e7d32; }
  button.false { border-color: #c62828; color: #c62828; }
  button.unc { border-color: #8d6e00; color: #8d6e00; }
  button:disabled { opacity: .35; cursor: default; }
  input[type=text] { flex: 1; min-width: 200px; padding: 9px 12px; border-radius: 8px;
                     border: 1px solid #cfd4dc; font: inherit; }
  .done { text-align: center; padding: 40px 0; }
  .hint { font-size: 13px; opacity: .7; margin-top: 14px; }
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <strong id="counter">0 / 0</strong>
    <span>
      <button id="export">导出 labels.csv</button>
      <button id="reset">清空重标</button>
    </span>
  </div>
  <div class="bar"><i id="prog"></i></div>
  <div id="card"></div>
  <p class="hint">
    快捷键：<b>1</b> 真 · <b>2</b> 假 · <b>3</b> 不确定 · <b>Enter</b> 同意 AI 标注 ·
    <b>←</b> 上一条 · <b>→</b> 下一条。填完点右上角导出。
  </p>
</div>
<script>
const DATA = __DATA__;
const KEY = "cr_labels_v1";
let state = JSON.parse(localStorage.getItem(KEY) || "{}");
let idx = 0;

function esc(s) {
  return String(s).replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
}

function save() { localStorage.setItem(KEY, JSON.stringify(state)); }

function effLabel(d) { return state[d.id] || d.label || ""; }
function effNote(d) {
  const k = d.id + "_note";
  return (k in state) ? state[k] : (d.note || "");
}
function reviewedCount() { return DATA.filter(d => state[d.id]).length; }

function firstUnlabeled() {
  const i = DATA.findIndex(d => !state[d.id]);
  return i < 0 ? DATA.length - 1 : i;
}

function render() {
  const card = document.getElementById("card");
  const labeled = reviewedCount();
  document.getElementById("counter").textContent = "已复核 " + labeled + " / " + DATA.length;
  document.getElementById("prog").style.width = (labeled / DATA.length * 100) + "%";

  if (labeled === DATA.length) {
    card.innerHTML = '<div class="card done"><h2>全部复核完了</h2>' +
      '<p>点右上角「导出 labels.csv」，覆盖 eval/labels.csv，' +
      '然后运行 <code>python -m eval.metrics</code>。</p></div>';
    return;
  }

  const d = DATA[idx];
  const cur = effLabel(d);
  const ai = d.label ? (d.label + (d.note ? "（" + d.note + "）" : "")) : "无";
  const body = d.lines.map(l =>
    l.hit ? `<span class="hit"><span class="ln">${l.n}</span>${esc(l.t)}</span>`
          : `<span class="ln">${l.n}</span>${esc(l.t)}`
  ).join("\\n");

  card.innerHTML = `
    <div class="card">
      <div class="meta">
        <span class="tag tool">${esc(d.tool)}</span>
        <span class="tag">${esc(d.rule)}</span>
        <span class="loc">${esc(d.file)}:${d.line}</span>
        <span class="loc">第 ${idx + 1} 条 / 共 ${DATA.length} 条</span>
      </div>
      <div class="ai">AI 预标注：<b>${esc(ai)}</b>${d.reason ? " · " + esc(d.reason) : ""}</div>
      <div class="msg">${esc(d.message)}</div>
      <pre>${body}</pre>
      <div class="actions">
        <button class="true"  data-v="真"   ${cur === "真" ? "disabled" : ""}>1  真问题</button>
        <button class="false" data-v="假"   ${cur === "假" ? "disabled" : ""}>2  误报</button>
        <button class="unc"   data-v="不确定" ${cur === "不确定" ? "disabled" : ""}>3  判断不了</button>
        <button id="agree" ${state[d.id] ? "disabled" : ""}>Enter  同意 AI 标注</button>
        <input type="text" id="note" placeholder="备注（可选）" value="${esc(effNote(d))}">
      </div>
    </div>`;

  card.querySelectorAll("button[data-v]").forEach(b => {
    b.onclick = () => label(b.dataset.v);
  });
  document.getElementById("agree").onclick = agree;
  document.getElementById("note").oninput = e => {
    state[d.id + "_note"] = e.target.value;
    save();
  };
}

function advance() {
  const next = DATA.findIndex((x, i) => i > idx && !state[x.id]);
  idx = next >= 0 ? next : firstUnlabeled();
}

function label(v) {
  const d = DATA[idx];
  state[d.id] = v;
  const note = document.getElementById("note");
  if (v === "真" || v === "不确定") {
    state[d.id + "_note"] = "";
  } else if (note) {
    state[d.id + "_note"] = note.value;
  }
  save();
  advance();
  render();
}

function agree() {
  const d = DATA[idx];
  if (!d.label) return;
  state[d.id] = d.label;
  state[d.id + "_note"] = d.note || "";
  save();
  advance();
  render();
}

function move(delta) {
  idx = Math.max(0, Math.min(DATA.length - 1, idx + delta));
  render();
}

document.addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT") return;
  if (e.key === "1") label("真");
  else if (e.key === "2") label("假");
  else if (e.key === "3") label("不确定");
  else if (e.key === "Enter") { e.preventDefault(); agree(); }
  else if (e.key === "ArrowRight") move(1);
  else if (e.key === "ArrowLeft") move(-1);
});

document.getElementById("export").onclick = () => {
  const head = ["id","tool","category","rule","file","line","message","code","label","note"];
  const rows = [head];
  for (const d of DATA) {
    rows.push([d.id, d.tool, d.category, d.rule, d.file, d.line,
               d.message, d.code, effLabel(d), effNote(d)].map(v => {
      const s = String(v == null ? "" : v);
      return /[",\\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }).join(","));
  }
  const blob = new Blob(["\\ufeff" + rows.join("\\r\\n")], {type: "text/csv;charset=utf-8"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "labels.csv";
  a.click();
};

document.getElementById("reset").onclick = () => {
  if (!confirm("清空所有复核记录（AI 预标注仍保留）？此操作不可撤销。")) return;
  state = {};
  save();
  idx = 0;
  render();
};

idx = firstUnlabeled();
render();
</script>
</body>
</html>
"""


def read_source(path: Path, lineno: int) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines = text.splitlines()
    start = max(1, lineno - CONTEXT)
    end = min(len(lines), lineno + CONTEXT)
    out = []
    for n in range(start, end + 1):
        out.append({"n": n, "t": lines[n - 1].rstrip(), "hit": n == lineno})
    return out


def load_reasons(path: Path) -> dict[int, str]:
    """从 ai_labels.md 的表格里读出每条的理由（按序号）。"""
    out: dict[int, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 7:
            continue
        try:
            idx = int(parts[1])
        except ValueError:
            continue
        out[idx] = parts[6]
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成网页标注工具")
    parser.add_argument("--labels", default="eval/labels.csv")
    parser.add_argument("--ai-labels", default="eval/ai_labels.md")
    parser.add_argument("--corpus", default="eval/corpus/src")
    parser.add_argument("--out", default="eval/review.html")
    args = parser.parse_args(argv)

    labels_path = Path(args.labels)
    corpus = Path(args.corpus)
    reasons = load_reasons(Path(args.ai_labels))
    with labels_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))

    data = []
    for i, r in enumerate(rows):
        rel = r["file"].replace("/", "\\")
        src = corpus / rel
        data.append({
            "id": r["id"],
            "tool": r["tool"],
            "category": r["category"],
            "rule": r["rule"],
            "file": r["file"],
            "line": int(r["line"]),
            "message": r["message"],
            "code": r["code"],
            "label": r.get("label", ""),
            "note": r.get("note", ""),
            "reason": reasons.get(i, ""),
            "lines": read_source(src, int(r["line"])),
        })

    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out = Path(args.out)
    out.write_text(_TEMPLATE.replace("__DATA__", payload), encoding="utf-8")
    print(f"生成 {out}（{len(data)} 条，{out.stat().st_size / 1024:.0f} KB）")
    print("双击打开这个 html 文件即可开始标注。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
