export type Verdict = "真" | "假" | "不确定" | "未判定";

export interface JobCreated {
  job_id: string;
}

export interface ReviewRepoInfo {
  url: string;
  commit: string;
  files_scanned: number;
  truncated_files: boolean;
  truncated_findings: boolean;
}

export interface ReviewSummary {
  before: number;
  exact_removed: number;
  merged_groups: number;
  absorbed: number;
  after: number;
  triaged: number;
  verdicts: Record<string, number>;
  kept: number;
  llm_calls: number;
  prefiltered: number;
  cache_hits: number;
  failures: number;
  prompt_tokens: number;
  completion_tokens: number;
  batched_files: number;
  elapsed_s: number;
  analyzers: string[];
  analyzer_errors: Record<string, string>;
}

export interface SnippetLine {
  n: number;
  text: string;
  alert: boolean;
}

export interface Snippet {
  start: number;
  end: number;
  total: number;
  lines: SnippetLine[];
}

export interface FindingRow {
  id: string;
  file: string;
  line: number;
  end_line: number;
  tool: string;
  rule: string;
  severity: string;
  message: string;
  url: string;
  verdict: Verdict;
  kind: string;
  reason: string;
  fix: string;
  source: string;
  batch_size: number;
  snippet: Snippet;
}

export interface ReviewResult {
  repo: ReviewRepoInfo;
  summary: ReviewSummary;
  findings: FindingRow[];
}

export interface JobState {
  id: string;
  status: "queued" | "running" | "done" | "error";
  stage: string;
  progress: number;
  error: string | null;
  result: ReviewResult | null;
  created_at: number;
  finished_at: number | null;
}
