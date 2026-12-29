import { useEffect, useMemo, useState } from "react";
import { createReview, getReview, uploadReview } from "./api";
import type { FindingRow, JobState, Verdict } from "./types";

const VERDICT_CLASS: Record<string, string> = {
  真: "v-true",
  假: "v-false",
  不确定: "v-unknown",
  未判定: "v-pending",
};

const SOURCE_LABEL: Record<string, string> = {
  llm: "LLM 判断",
  prefilter: "规则预过滤",
  cache: "缓存命中",
  fallback: "未判定降级",
};

const EXAMPLES = [
  "https://github.com/psf/requests",
  "https://github.com/pallets/flask",
  "https://github.com/encode/httpx",
];

type Filter = Verdict | "全部";
type Mode = "repo" | "upload";

function verdictOf(row: FindingRow): Verdict {
  if (row.verdict === "真" || row.verdict === "假" || row.verdict === "不确定") {
    return row.verdict;
  }
  return "未判定";
}

export default function App() {
  const [mode, setMode] = useState<Mode>("repo");
  const [repoUrl, setRepoUrl] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [inputKey, setInputKey] = useState(0);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [filter, setFilter] = useState<Filter>("全部");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const running = job?.status === "queued" || job?.status === "running";

  useEffect(() => {
    if (!job || !running) return;
    const timer = window.setInterval(() => {
      void getReview(job.id)
        .then((next) => setJob(next))
        .catch((err: unknown) =>
          setError(err instanceof Error ? err.message : String(err))
        );
    }, 1000);
    return () => window.clearInterval(timer);
  }, [job, running]);

  async function submit(event?: React.FormEvent) {
    event?.preventDefault();
    if (submitting) return;
    if (mode === "repo" && !repoUrl.trim()) return;
    if (mode === "upload" && files.length === 0) return;
    setError(null);
    setJob(null);
    setExpanded(new Set());
    setFilter("全部");
    setSubmitting(true);
    try {
      const created =
        mode === "repo"
          ? await createReview(repoUrl.trim())
          : await uploadReview(files);
      const state = await getReview(created.job_id);
      setJob(state);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  function switchMode(next: Mode) {
    if (submitting || running) return;
    setMode(next);
    setError(null);
  }

  function pickFiles(list: FileList | null) {
    setFiles(Array.from(list ?? []));
  }

  function clearFiles() {
    setFiles([]);
    setInputKey((k) => k + 1);
  }

  const result = job?.status === "done" ? job.result : null;
  const findings = useMemo(() => result?.findings ?? [], [result]);

  const counts = useMemo(() => {
    const c: Record<Filter, number> = {
      全部: findings.length,
      真: 0,
      假: 0,
      不确定: 0,
      未判定: 0,
    };
    for (const row of findings) c[verdictOf(row)] += 1;
    return c;
  }, [findings]);

  const shown = useMemo(
    () =>
      filter === "全部" ? findings : findings.filter((r) => verdictOf(r) === filter),
    [findings, filter]
  );

  function toggle(id: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function downloadJson() {
    if (!result) return;
    const blob = new Blob([JSON.stringify(result, null, 2)], {
      type: "application/json",
    });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `review-${job?.id ?? "result"}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  const summary = result?.summary;

  return (
    <div className="page">
      <header className="hero">
        <h1>Code Review Agent</h1>
        <p>
          输入 GitHub 仓库地址，或上传 .py 文件：静态分析器找出候选告警，LLM
          逐条判断「该不该看」，输出带理由、修复建议与源码上下文的审查报告。
        </p>
      </header>

      <div className="tabs">
        <button
          type="button"
          className={`tab ${mode === "repo" ? "active" : ""}`}
          onClick={() => switchMode("repo")}
          disabled={submitting || running}
        >
          GitHub 仓库
        </button>
        <button
          type="button"
          className={`tab ${mode === "upload" ? "active" : ""}`}
          onClick={() => switchMode("upload")}
          disabled={submitting || running}
        >
          上传 .py 文件
        </button>
      </div>

      {mode === "repo" ? (
        <>
          <form className="search" onSubmit={submit}>
            <input
              value={repoUrl}
              onChange={(e) => setRepoUrl(e.target.value)}
              placeholder="https://github.com/owner/repo"
              spellCheck={false}
              autoComplete="off"
              disabled={submitting || running}
            />
            <button type="submit" disabled={submitting || running || !repoUrl.trim()}>
              {submitting ? "提交中…" : running ? "审查中…" : "开始审查"}
            </button>
          </form>

          <div className="examples">
            <span>试试：</span>
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                className="example"
                disabled={submitting || running}
                onClick={() => setRepoUrl(ex)}
              >
                {ex.replace("https://github.com/", "")}
              </button>
            ))}
          </div>
        </>
      ) : (
        <form className="search upload" onSubmit={submit}>
          <label className="file-pick">
            <input
              key={inputKey}
              type="file"
              accept=".py"
              multiple
              disabled={submitting || running}
              onChange={(e) => pickFiles(e.target.files)}
            />
            <span>
              {files.length
                ? `已选 ${files.length} 个文件`
                : "选择 .py 文件（可多选，最多 40 个 / 2 MB）"}
            </span>
          </label>
          {files.length > 0 && (
            <div className="file-list">
              {files.map((f) => (
                <span key={f.name} className="file-chip">
                  {f.name}
                </span>
              ))}
              <button
                type="button"
                className="file-clear"
                onClick={clearFiles}
                disabled={submitting || running}
              >
                清空
              </button>
            </div>
          )}
          <button type="submit" disabled={submitting || running || files.length === 0}>
            {submitting ? "提交中…" : running ? "审查中…" : "开始审查"}
          </button>
        </form>
      )}

      {error && <div className="banner error">{error}</div>}

      {job && running && (
        <div className="progress-card">
          <div className="progress-head">
            <span>{job.stage || "处理中"}</span>
            <span>{job.progress}%</span>
          </div>
          <div className="progress-track">
            <div
              className="progress-bar"
              style={{ width: `${Math.max(2, job.progress)}%` }}
            />
          </div>
          <div className="progress-hint">
            克隆 + 静态分析 + LLM 判断通常需要 30–90 秒，请稍候。
          </div>
        </div>
      )}

      {job?.status === "error" && (
        <div className="banner error">{job.error || "审查失败"}</div>
      )}

      {summary && result && (
        <>
          <section className="stats">
            <Stat label="有效告警（真）" value={summary.verdicts["真"] ?? 0} accent="true" />
            <Stat label="原始告警（去重后）" value={summary.after} />
            <Stat
              label="保留率"
              value={
                summary.after > 0
                  ? `${(((summary.verdicts["真"] ?? 0) / summary.after) * 100).toFixed(1)}%`
                  : "0%"
              }
            />
            <Stat label="LLM 调用" value={summary.llm_calls} />
            <Stat label="预过滤" value={summary.prefiltered} />
            <Stat label="缓存命中" value={summary.cache_hits} />
            <Stat label="耗时" value={`${summary.elapsed_s.toFixed(1)}s`} />
            <Stat
              label="Tokens（入 / 出）"
              value={`${summary.prompt_tokens} / ${summary.completion_tokens}`}
            />
          </section>

          <section className="meta-line">
            <span>
              仓库：{result.repo.url}
              {result.repo.commit ? ` @ ${result.repo.commit.slice(0, 8)}` : ""}
            </span>
            <span>扫描文件：{result.repo.files_scanned}</span>
            <span>分析器：{summary.analyzers.join(" / ") || "无"}</span>
            {result.repo.truncated_files && <span className="warn">文件数已截断</span>}
            {result.repo.truncated_findings && <span className="warn">告警数已截断</span>}
            {summary.failures > 0 && (
              <span className="warn">{summary.failures} 条判断失败</span>
            )}
          </section>

          {Object.keys(summary.analyzer_errors).length > 0 && (
            <div className="banner warn">
              分析器异常：
              {Object.entries(summary.analyzer_errors)
                .map(([tool, msg]) => `${tool}: ${msg}`)
                .join("；")}
            </div>
          )}

          <section className="toolbar">
            <div className="filters">
              {(["全部", "真", "假", "不确定", "未判定"] as Filter[]).map((f) => (
                <button
                  key={f}
                  type="button"
                  className={`chip ${filter === f ? "active" : ""}`}
                  onClick={() => setFilter(f)}
                >
                  {f} <b>{counts[f]}</b>
                </button>
              ))}
            </div>
            <button type="button" className="download" onClick={downloadJson}>
              下载 JSON
            </button>
          </section>

          <section className="findings">
            {shown.length === 0 && (
              <div className="empty">
                {findings.length === 0
                  ? "没有发现告警——这个仓库可能很干净，或者文件被跳过了。"
                  : "这个筛选下没有记录。"}
              </div>
            )}
            {shown.map((row) => {
              const open = expanded.has(row.id);
              const verdict = verdictOf(row);
              return (
                <article key={row.id} className={`finding ${VERDICT_CLASS[verdict]}`}>
                  <button
                    type="button"
                    className="finding-head"
                    onClick={() => toggle(row.id)}
                  >
                    <span className="verdict">{verdict}</span>
                    <span className="loc">
                      {row.file}:{row.line}
                      {row.end_line > row.line ? `-${row.end_line}` : ""}
                    </span>
                    <span className="rule">
                      {row.tool}/{row.rule}
                    </span>
                    <span className="source">{SOURCE_LABEL[row.source] ?? row.source}</span>
                    <span className="chevron">{open ? "▾" : "▸"}</span>
                  </button>
                  <div className="finding-msg">{row.message}</div>
                  {open && (
                    <div className="finding-body">
                      {row.snippet && row.snippet.lines.length > 0 && (
                        <div className="snippet">
                          <div className="snippet-head">
                            <span>源码上下文</span>
                            <span className="snippet-range">
                              第 {row.snippet.start}–{row.snippet.end} 行 / 共{" "}
                              {row.snippet.total} 行
                            </span>
                          </div>
                          <pre className="code">
                            {row.snippet.lines.map((ln) => (
                              <span
                                key={ln.n}
                                className={`code-line ${ln.alert ? "alert" : ""}`}
                              >
                                <span className="code-no">{ln.n}</span>
                                <span className="code-text">{ln.text || " "}</span>
                              </span>
                            ))}
                          </pre>
                        </div>
                      )}
                      <p>
                        <b>判断理由</b>
                        {row.reason || "（无）"}
                      </p>
                      {row.fix && (
                        <p>
                          <b>修复建议</b>
                          {row.fix}
                        </p>
                      )}
                      <p className="extra">
                        <span>原始严重级：{row.severity || "-"}</span>
                        {row.kind && <span>类型：{row.kind}</span>}
                        {row.url && (
                          <a href={row.url} target="_blank" rel="noreferrer">
                            规则文档
                          </a>
                        )}
                      </p>
                    </div>
                  )}
                </article>
              );
            })}
          </section>
        </>
      )}

      {!job && (
        <section className="how">
          <h2>它做了什么</h2>
          <ol>
            <li>浅克隆仓库或接收上传的 .py 文件，只保留 Python 文件，并限制文件数、体积与超时。</li>
            <li>ruff / bandit / pylint / semgrep 四个静态分析器并行跑出候选告警。</li>
            <li>跨工具去重，再把同一文件的告警合并成一次 LLM 请求。</li>
            <li>模型输出「真 / 假 / 不确定」以及理由和修复建议，结果可导出 JSON。</li>
          </ol>
        </section>
      )}

      <footer className="foot">
        评测基线（120 条人工标注）：精确率 82.6% → 100%，F1 0.884 → 0.974，请求数 -61%。
        代码与说明见仓库 README。
      </footer>
    </div>
  );
}

function Stat({
  label,
  value,
  accent,
}: {
  label: string;
  value: string | number;
  accent?: string;
}) {
  return (
    <div className={`stat ${accent ? "stat-accent" : ""}`}>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}
