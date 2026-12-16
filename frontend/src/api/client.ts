import { useSessionStore } from "../store/session";
import type {
  ApiEnvelope,
  Application,
  ApplicationCounts,
  ApplicationStatus,
  ChatMessage,
  ChatResponse,
  DemoJob,
  EmailDraft,
  EmailReply,
  ExtractResult,
  CompanySite,
  OfficialJob,
  Reminder,
  AgentDevice,
  AgentTask,
  ResumeAnalysis,
  ResumeGap,
  ResumeTemplate,
  Health,
  JobSearchForm,
  MatchResponse,
  ResumeData,
} from "../types";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function authHeaders(token?: string): HeadersInit {
  const headers: Record<string, string> = {};
  const { accessCode, sessionId, qqEmail, qqAuthCode, deepseekKey } = useSessionStore.getState();
  if (accessCode) headers["x-access-code"] = accessCode;
  if (sessionId) headers["x-session-id"] = sessionId;
  if (token) headers["x-user-token"] = token;
  if (qqEmail) headers["x-qq-email"] = qqEmail;
  if (qqAuthCode) headers["x-qq-auth-code"] = qqAuthCode;
  if (deepseekKey) headers["x-deepseek-key"] = deepseekKey;
  return headers;
}

async function parseError(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (typeof data?.detail === "string") return data.detail;
    if (Array.isArray(data?.detail)) return data.detail.map((item: { msg?: string }) => item.msg).join("；");
    if (typeof data?.message === "string") return data.message;
  } catch {
    // fall through
  }
  return `请求失败（HTTP ${response.status}）`;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string,
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  const auth = authHeaders(token) as Record<string, string>;
  Object.entries(auth).forEach(([key, value]) => headers.set(key, value));

  let body = options.body;
  if (body && !(body instanceof FormData) && typeof body !== "string") {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(body);
  }

  const response = await fetch(`${API_BASE}${path}`, { ...options, headers, body });
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function getHealth(): Promise<Health> {
  return request<Health>("/api/health");
}

export async function verifyDeepseekKey(key: string): Promise<{ ok: boolean; model: string; message: string }> {
  const headers = new Headers({ "Content-Type": "application/json" });
  const auth = authHeaders() as Record<string, string>;
  Object.entries(auth).forEach(([name, value]) => headers.set(name, value));
  headers.set("x-deepseek-key", key.trim());
  const response = await fetch(`${API_BASE}/api/llm/verify`, { method: "POST", headers });
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  return (await response.json()) as { ok: boolean; model: string; message: string };
}

export function getDemoResume(): Promise<ApiEnvelope<ResumeData>> {
  return request<ApiEnvelope<ResumeData>>("/api/demo/resume");
}

export function getDemoJobs(): Promise<ApiEnvelope<DemoJob[]>> {
  return request<ApiEnvelope<DemoJob[]>>("/api/demo/jobs");
}

export function getLiepinResume(token: string): Promise<ApiEnvelope<ResumeData>> {
  return request<ApiEnvelope<ResumeData>>("/api/liepin/resume", {}, token);
}

export function searchLiepinJobs(
  token: string,
  form: JobSearchForm,
): Promise<ApiEnvelope<unknown>> {
  return request<ApiEnvelope<unknown>>(
    "/api/liepin/jobs/search",
    { method: "POST", body: form as unknown as BodyInit },
    token,
  );
}

export function applyLiepinJob(
  token: string,
  jobId: number,
  jobKind: "1" | "2",
): Promise<ApiEnvelope<unknown>> {
  return request<ApiEnvelope<unknown>>(
    "/api/liepin/apply",
    { method: "POST", body: { job_id: jobId, job_kind: jobKind } as unknown as BodyInit },
    token,
  );
}

export function demoApply(jobId: number, jobKind: "1" | "2"): Promise<ApiEnvelope<unknown>> {
  return request<ApiEnvelope<unknown>>("/api/demo/apply", {
    method: "POST",
    body: { job_id: jobId, job_kind: jobKind } as unknown as BodyInit,
  });
}

export function chat(messages: ChatMessage[]): Promise<ChatResponse> {
  return request<ChatResponse>("/api/llm/chat", {
    method: "POST",
    body: { messages } as unknown as BodyInit,
  });
}

export type StreamInfo = {
  model: string;
  demo: boolean;
  resume?: ResumeData;
  missing?: string[];
  gaps?: ResumeGap[];
};

export type StreamHandlers = {
  onDelta: (delta: string) => void;
  onDone?: (info: StreamInfo) => void;
  signal?: AbortSignal;
};

/** SSE 流式对话：逐字回调 onDelta，出错时抛 ApiError。 */
export async function chatStream(messages: ChatMessage[], handlers: StreamHandlers): Promise<void> {
  const headers = new Headers({
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  });
  const auth = authHeaders() as Record<string, string>;
  Object.entries(auth).forEach(([key, value]) => headers.set(key, value));

  const response = await fetch(`${API_BASE}/api/llm/chat/stream`, {
    method: "POST",
    headers,
    body: JSON.stringify({ messages }),
    signal: handlers.signal,
  });
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  if (!response.body) {
    throw new ApiError(500, "当前浏览器不支持流式响应");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const consume = (block: string) => {
    const line = block.split("\n").find((item) => item.startsWith("data:"));
    if (!line) return;
    const payload = line.slice(5).trim();
    if (!payload) return;
    let event: {
      delta?: string;
      done?: boolean;
      error?: string;
      model?: string;
      demo?: boolean;
      resume?: ResumeData;
      missing?: string[];
      gaps?: ResumeGap[];
    };
    try {
      event = JSON.parse(payload);
    } catch {
      return;
    }
    if (event.error) {
      throw new ApiError(502, event.error);
    }
    if (event.delta) handlers.onDelta(event.delta);
    if (event.done) {
      handlers.onDone?.({
        model: event.model ?? "",
        demo: Boolean(event.demo),
        resume: event.resume,
        missing: event.missing,
        gaps: event.gaps,
      });
    }
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    blocks.forEach(consume);
  }
}

export function extractResume(messages: ChatMessage[]): Promise<ExtractResult> {
  return request<ExtractResult>("/api/resume/extract", {
    method: "POST",
    body: { messages } as unknown as BodyInit,
  });
}

export type SavedResume = {
  ok: boolean;
  data: ResumeData | null;
  updated_at: string | null;
  template_id?: string;
};

export function getSavedResume(): Promise<SavedResume> {
  return request<SavedResume>("/api/resume");
}

export function saveResume(resume: ResumeData): Promise<{ ok: boolean; updated_at: string; missing: string[] }> {
  return request<{ ok: boolean; updated_at: string; missing: string[] }>("/api/resume", {
    method: "PUT",
    body: { resume } as unknown as BodyInit,
  });
}

export type SavedHistory = {
  ok: boolean;
  data: ChatMessage[] | null;
  updated_at: string | null;
};

export function getHistory(): Promise<SavedHistory> {
  return request<SavedHistory>("/api/llm/history");
}

export function saveHistory(messages: ChatMessage[]): Promise<{ ok: boolean; updated_at: string }> {
  return request<{ ok: boolean; updated_at: string }>("/api/llm/history", {
    method: "PUT",
    body: { messages } as unknown as BodyInit,
  });
}

export type MatchJobPayload = {
  job_id?: number;
  title: string;
  company: string;
  city: string;
  salary: string;
  experience: string;
  education: string;
  tags: string[];
};

export function scoreJobs(resume: ResumeData, jobs: MatchJobPayload[]): Promise<MatchResponse> {
  return request<MatchResponse>("/api/match/score", {
    method: "POST",
    body: { resume, jobs } as unknown as BodyInit,
  });
}

export type ApplicationList = {
  ok: boolean;
  data: Application[];
  counts: ApplicationCounts;
};

export type NewApplication = {
  job_id: number;
  job_kind: string;
  title: string;
  company: string;
  city: string;
  salary: string;
  note?: string;
  source?: string;
  contact_email?: string;
  jd_url?: string;
  status_source?: string;
};

export function listApplications(): Promise<ApplicationList> {
  return request<ApplicationList>("/api/applications");
}

export function addApplication(
  payload: NewApplication,
): Promise<{ ok: boolean; data: Application; counts: ApplicationCounts }> {
  return request<{ ok: boolean; data: Application; counts: ApplicationCounts }>(
    "/api/applications",
    { method: "POST", body: payload as unknown as BodyInit },
  );
}

export function updateApplication(
  id: number,
  patch: { status?: ApplicationStatus; note?: string; status_source?: string },
): Promise<{ ok: boolean; data: Application; counts: ApplicationCounts }> {
  return request<{ ok: boolean; data: Application; counts: ApplicationCounts }>(
    `/api/applications/${id}`,
    { method: "PATCH", body: patch as unknown as BodyInit },
  );
}

export async function downloadDocx(resume: ResumeData, filename: string, templateId = "classic"): Promise<Blob> {
  const headers = new Headers({ "Content-Type": "application/json", ...authHeaders() });
  const response = await fetch(`${API_BASE}/api/resume/export/docx`, {
    method: "POST",
    headers,
    body: JSON.stringify({ resume, filename, template_id: templateId }),
  });
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  return response.blob();
}

export async function downloadPdf(resume: ResumeData, filename: string, templateId = "classic"): Promise<Blob> {
  const headers = new Headers({ "Content-Type": "application/json", ...authHeaders() });
  const response = await fetch(`${API_BASE}/api/resume/export/pdf`, {
    method: "POST",
    headers,
    body: JSON.stringify({ resume, filename, template_id: templateId }),
  });
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  return response.blob();
}

export function getResumeTemplates(): Promise<ApiEnvelope<ResumeTemplate[]>> {
  return request<ApiEnvelope<ResumeTemplate[]>>("/api/resume/templates");
}

export function analyzeResume(resume: ResumeData, target = ""): Promise<ApiEnvelope<ResumeAnalysis>> {
  return request<ApiEnvelope<ResumeAnalysis>>("/api/resume/analyze", {
    method: "POST",
    body: { resume, target } as unknown as BodyInit,
  });
}

export function saveResumeWithTemplate(
  resume: ResumeData,
  templateId: string,
): Promise<{ ok: boolean; updated_at: string; template_id: string; missing: string[] }> {
  return request<{ ok: boolean; updated_at: string; template_id: string; missing: string[] }>("/api/resume", {
    method: "PUT",
    body: { resume, template_id: templateId } as unknown as BodyInit,
  });
}

export function draftEmail(
  resume: ResumeData,
  job: Record<string, unknown>,
  match?: Record<string, unknown>,
): Promise<ApiEnvelope<EmailDraft>> {
  return request<ApiEnvelope<EmailDraft>>("/api/email/draft", {
    method: "POST",
    body: { resume, job, match } as unknown as BodyInit,
  });
}

export function sendEmail(payload: {
  to: string;
  subject: string;
  body: string;
  resume: ResumeData;
  job: Record<string, unknown>;
  template_id?: string;
}): Promise<ApiEnvelope<{ to: string; subject: string; attachments: string[] }>> {
  return request<ApiEnvelope<{ to: string; subject: string; attachments: string[] }>>("/api/email/send", {
    method: "POST",
    body: payload as unknown as BodyInit,
  });
}

export type EmailSyncResult = {
  fetched: number;
  inserted: number;
  updated: number;
  replies: EmailReply[];
};

export function syncEmailReplies(): Promise<{ ok: boolean; data: EmailSyncResult; applications: Application[] }> {
  return request<{ ok: boolean; data: EmailSyncResult; applications: Application[] }>("/api/email/sync", {
    method: "POST",
  });
}

export function listEmailReplies(): Promise<ApiEnvelope<EmailReply[]>> {
  return request<ApiEnvelope<EmailReply[]>>("/api/email/replies");
}

export function markRepliesRead(ids?: number[]): Promise<{ ok: boolean; updated: number }> {
  return request<{ ok: boolean; updated: number }>("/api/email/replies/read", {
    method: "POST",
    body: { ids } as unknown as BodyInit,
  });
}

export function discoverCompanySites(payload: {
  keyword?: string;
  city?: string;
  companies?: string[];
  limit?: number;
}): Promise<{ ok: boolean; data: CompanySite[]; total: number }> {
  return request<{ ok: boolean; data: CompanySite[]; total: number }>("/api/official/discover", {
    method: "POST",
    body: payload as unknown as BodyInit,
  });
}

export function crawlOfficialJobs(payload: {
  url: string;
  company?: string;
  keyword?: string;
  max_jobs?: number;
}): Promise<{ ok: boolean; data: OfficialJob[]; total: number }> {
  return request<{ ok: boolean; data: OfficialJob[]; total: number }>("/api/official/crawl", {
    method: "POST",
    body: payload as unknown as BodyInit,
  });
}

export function listOfficialJobs(): Promise<{ ok: boolean; data: OfficialJob[]; total: number }> {
  return request<{ ok: boolean; data: OfficialJob[]; total: number }>("/api/official/jobs");
}

export type CrawlErrorItem = { url: string; source?: string; error: string };

export function crawlBatchOfficial(payload: {
  urls: string[];
  keyword?: string;
  company?: string;
  max_jobs?: number;
}): Promise<{ ok: boolean; data: OfficialJob[]; total: number; sources: string[]; errors: CrawlErrorItem[] }> {
  return request<{ ok: boolean; data: OfficialJob[]; total: number; sources: string[]; errors: CrawlErrorItem[] }>(
    "/api/official/crawl-batch",
    { method: "POST", body: payload as unknown as BodyInit },
  );
}

export function importOfficialText(payload: {
  text: string;
  title?: string;
  company?: string;
  url?: string;
  source?: string;
}): Promise<{ ok: boolean; data: OfficialJob; total: number }> {
  return request<{ ok: boolean; data: OfficialJob; total: number }>("/api/official/import-text", {
    method: "POST",
    body: payload as unknown as BodyInit,
  });
}

export function startAgentPairing(): Promise<{ ok: boolean; data: { code: string; expires_at: string; expires_in: number } }> {
  return request<{ ok: boolean; data: { code: string; expires_at: string; expires_in: number } }>(
    "/api/agent/pair/start",
    { method: "POST", body: {} as unknown as BodyInit },
  );
}

export function listAgentDevices(): Promise<{ ok: boolean; data: AgentDevice[]; total: number }> {
  return request<{ ok: boolean; data: AgentDevice[]; total: number }>("/api/agent/devices");
}

export function revokeAgentDevice(deviceId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/agent/devices/${encodeURIComponent(deviceId)}`, { method: "DELETE" });
}

export function createAgentTasks(payload: {
  platform: string;
  action: "apply" | "search";
  keyword?: string;
  city?: string;
  jobs?: { url?: string; title?: string; company?: string }[];
  idempotency_key?: string;
}): Promise<{ ok: boolean; data: AgentTask[]; skipped: AgentTask[]; stats: Record<string, number> }> {
  return request<{ ok: boolean; data: AgentTask[]; skipped: AgentTask[]; stats: Record<string, number> }>(
    "/api/agent/tasks",
    { method: "POST", body: payload as unknown as BodyInit },
  );
}

export function listAgentTasks(): Promise<{ ok: boolean; data: AgentTask[]; total: number; stats: Record<string, number> }> {
  return request<{ ok: boolean; data: AgentTask[]; total: number; stats: Record<string, number> }>("/api/agent/tasks");
}

export function cancelAgentTask(taskId: number): Promise<{ ok: boolean; data: AgentTask; stats: Record<string, number> }> {
  return request<{ ok: boolean; data: AgentTask; stats: Record<string, number> }>(
    `/api/agent/tasks/${taskId}/cancel`,
    { method: "POST", body: {} as unknown as BodyInit },
  );
}

export function agentScreenshotUrl(taskId: number): string {
  const sessionId = useSessionStore.getState().sessionId;
  const query = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "";
  return `${API_BASE}/api/agent/tasks/${taskId}/screenshot${query}`;
}

export function getReminders(): Promise<{ ok: boolean; data: Reminder[]; total: number }> {
  return request<{ ok: boolean; data: Reminder[]; total: number }>("/api/reminders");
}
