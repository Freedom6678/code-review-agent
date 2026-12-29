import type { JobCreated, JobState } from "./types";

async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `请求失败（${res.status}）`;
    try {
      const data: unknown = await res.json();
      if (data && typeof data === "object" && "detail" in data) {
        const d = (data as { detail: unknown }).detail;
        detail = typeof d === "string" ? d : JSON.stringify(d);
      }
    } catch {
      /* 响应不是 JSON，用默认文案 */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export async function createReview(repoUrl: string): Promise<JobCreated> {
  const res = await fetch("/api/review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo_url: repoUrl }),
  });
  return parse<JobCreated>(res);
}

export async function uploadReview(files: File[]): Promise<JobCreated> {
  const form = new FormData();
  for (const file of files) form.append("files", file);
  const res = await fetch("/api/review/upload", {
    method: "POST",
    body: form,
  });
  return parse<JobCreated>(res);
}

export async function getReview(jobId: string): Promise<JobState> {
  const res = await fetch(`/api/review/${jobId}`);
  return parse<JobState>(res);
}
