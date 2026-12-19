// Typed client for the Naksha API (contracts/openapi.yaml, CONTRACT.md v1.0).
//
// Two implementations share one interface:
// - HttpApi: calls the real API at NEXT_PUBLIC_API_URL.
// - SampleApi: reads the repo fixtures copied to /sample by scripts/sync-contracts.mjs. It is
//   used when NEXT_PUBLIC_API_URL is not set, and every screen shows a SAMPLE DATA banner then.
//   Sample data is never presented as a real result.

import type { components } from "./types";
import { readQuoteResult, type QuoteResult } from "../ui/quotes";
import { readValuation, type Valuation } from "../ui/valuation";
import type { Plan } from "../plan/types";

type S = components["schemas"];
export type Finding = S["Finding"];
export type Deviation = S["Deviation"];
export type BoqItem = S["BoqItem"];
export type StagePlan = S["StagePlan"];
export type CareTask = S["CareTask"];
export type JobStatus = S["JobStatus"];
export type ErrorBody = S["ErrorBody"];

export interface Design {
  plan_json: Plan;
  glb_url: string | null;
  findings: Finding[];
}

export interface CarePlan {
  stages: StagePlan[];
  care_tasks: CareTask[];
}

export const FACINGS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"] as const;
export type Facing = (typeof FACINGS)[number];

export interface PlotInput {
  /** Plot boundary in metres, local x/y (GeoJSON Polygon, first point repeated at the end). */
  polygon_geojson: { type: "Polygon"; coordinates: number[][][] };
  facing: Facing;
  road_sides: Facing[];
}

/** An error in the contract shape {error: {code, message, retryable}}. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly retryable: boolean,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface NakshaApi {
  readonly isSample: boolean;
  createProject(): Promise<{ project_id: string }>;
  submitBrief(projectId: string, text: string): Promise<{ job_id: string }>;
  getDesign(projectId: string, version: number): Promise<Design>;
  editDesign(projectId: string, version: number, text: string): Promise<{ job_id: string }>;
  listFindings(projectId: string, version: number): Promise<Finding[]>;
  savePlot(projectId: string, plot: PlotInput): Promise<void>;
  getCare(projectId: string): Promise<CarePlan>;
  listDeviations(projectId: string): Promise<Deviation[]>;
  createPhotoUpload(projectId: string): Promise<PhotoUpload>;
  getBoq(projectId: string): Promise<BoqItem[]>;
  /** The owner approves a counter-offer; only then is it sent. */
  approveNegotiation(negotiationId: string): Promise<{ sent: boolean }>;
  getJob(jobId: string): Promise<JobStatus>;
}

/** `POST /projects/{id}/photos`: a presigned S3 URL (expires in 15 minutes) and the new photo id. */
export interface PhotoUpload {
  upload_url: string;
  photo_id: string;
}

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

const enc = encodeURIComponent;

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error?: Partial<ErrorBody> };
    const e = body?.error;
    if (e && typeof e.code === "string" && typeof e.message === "string") {
      return new ApiError(res.status, e.code, e.message, Boolean(e.retryable));
    }
  } catch {
    // body was not JSON; fall through
  }
  // 408 timeout and 429 throttling (e.g. an API Gateway page) are worth a retry, like 5xx
  const retryable = res.status >= 500 || res.status === 408 || res.status === 429;
  return new ApiError(res.status, `http_${res.status}`, res.statusText || "request failed", retryable);
}

export class HttpApi implements NakshaApi {
  readonly isSample = false;
  private readonly base: string;

  constructor(
    baseUrl: string,
    private readonly fetchImpl: FetchLike = (i, init) => fetch(i, init),
    private readonly getToken?: () => Promise<string | null>,
  ) {
    this.base = baseUrl.replace(/\/+$/, "");
  }

  private async call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { accept: "application/json" };
    if (body !== undefined) headers["content-type"] = "application/json";
    const token = this.getToken ? await this.getToken() : null;
    if (token) headers.authorization = `Bearer ${token}`;
    let res: Response;
    try {
      res = await this.fetchImpl(this.base + path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (err) {
      throw new ApiError(0, "network_error", `could not reach the API: ${String(err)}`, true);
    }
    if (!res.ok) throw await toApiError(res);
    if (res.status === 204) return undefined as T;
    try {
      return (await res.json()) as T;
    } catch {
      throw new ApiError(res.status, "bad_response", "the API sent a response that is not JSON", true);
    }
  }

  createProject() {
    return this.call<{ project_id: string }>("POST", "/projects");
  }
  submitBrief(projectId: string, text: string) {
    return this.call<{ job_id: string }>("POST", `/projects/${enc(projectId)}/brief`, { text });
  }
  getDesign(projectId: string, version: number) {
    return this.call<Design>("GET", `/projects/${enc(projectId)}/designs/${version}`);
  }
  editDesign(projectId: string, version: number, text: string) {
    return this.call<{ job_id: string }>("POST", `/projects/${enc(projectId)}/designs/${version}/edit`, { text });
  }
  listFindings(projectId: string, version: number) {
    return this.call<Finding[]>("GET", `/projects/${enc(projectId)}/designs/${version}/findings`);
  }
  savePlot(projectId: string, plot: PlotInput) {
    return this.call<void>("POST", `/projects/${enc(projectId)}/plot`, plot);
  }
  getCare(projectId: string) {
    return this.call<CarePlan>("GET", `/projects/${enc(projectId)}/care`);
  }
  listDeviations(projectId: string) {
    return this.call<Deviation[]>("GET", `/projects/${enc(projectId)}/deviations`);
  }
  createPhotoUpload(projectId: string) {
    return this.call<PhotoUpload>("POST", `/projects/${enc(projectId)}/photos`);
  }
  getBoq(projectId: string) {
    return this.call<BoqItem[]>("GET", `/projects/${enc(projectId)}/boq`);
  }
  approveNegotiation(negotiationId: string) {
    return this.call<{ sent: boolean }>("POST", `/negotiations/${enc(negotiationId)}/approve`);
  }
  getJob(jobId: string) {
    return this.call<JobStatus>("GET", `/jobs/${enc(jobId)}`);
  }
}

/**
 * PUTs a file to a presigned upload URL from the API. The URL goes straight to S3, so the
 * API's bearer token is never sent with it, and only https URLs are accepted.
 */
export async function uploadToPresignedUrl(
  uploadUrl: string,
  file: Blob,
  fetchImpl: FetchLike = (i, init) => fetch(i, init),
): Promise<void> {
  let url: URL;
  try {
    url = new URL(uploadUrl);
  } catch {
    throw new ApiError(0, "bad_upload_url", "the API sent an upload address that is not a URL", false);
  }
  if (url.protocol !== "https:") {
    throw new ApiError(0, "bad_upload_url", "the API sent an upload address that is not https", false);
  }
  let res: Response;
  try {
    res = await fetchImpl(url.toString(), {
      method: "PUT",
      headers: file.type ? { "content-type": file.type } : {},
      body: file,
    });
  } catch (err) {
    throw new ApiError(0, "network_error", `could not upload the file: ${String(err)}`, true);
  }
  if (!res.ok) {
    // S3 answers 403 when the 15-minute URL has expired; a new URL fixes that.
    const retryable = res.status === 403 || res.status >= 500 || res.status === 408 || res.status === 429;
    throw new ApiError(res.status, `upload_${res.status}`, `the upload failed (${res.status} ${res.statusText})`.trim(), retryable);
  }
}

/** Sample projects and the fixture each one reads. */
export const SAMPLE_PROJECTS = {
  "sample-2bhk": { title: "2BHK, 9 x 11 m (ground floor)", plan: "plan_2bhk.json" },
  "sample-villa": { title: "G+1 villa, 10 x 12 m", plan: "plan_g1_villa.json" },
} as const;
export type SampleProjectId = keyof typeof SAMPLE_PROJECTS;

export function isSampleProject(id: string): id is SampleProjectId {
  return Object.prototype.hasOwnProperty.call(SAMPLE_PROJECTS, id);
}

const NOT_AVAILABLE = (what: string) =>
  new ApiError(501, "sample_mode", `${what} needs the live API; this is sample mode.`, false);

/**
 * Reads fixtures. Lists whose sample file does not exist yet come back empty, and the
 * screens say "no sample data" rather than inventing any.
 */
export class SampleApi implements NakshaApi {
  readonly isSample = true;

  constructor(
    private readonly fetchImpl: FetchLike = (i, init) => fetch(i, init),
    private readonly base = "/sample",
  ) {}

  private async file<T>(name: string, missing: T): Promise<T> {
    const res = await this.fetchImpl(`${this.base}/${name}`);
    if (res.status === 404) return missing;
    if (!res.ok) throw new ApiError(res.status, "sample_unavailable", `could not load sample ${name}`, true);
    return (await res.json()) as T;
  }

  /**
   * A sample list file is either keyed by project id ({"sample-2bhk": [...]}) or the plain GET
   * response ([...]), which then serves every sample project. The shape is to be agreed with the
   * shared /fixtures PR; both are read so neither one silently shows an empty screen.
   */
  private async forProject<T>(name: string, projectId: string, isPlain: (v: unknown) => boolean, empty: T): Promise<T> {
    const all = await this.file<unknown>(name, null);
    if (all === null || typeof all !== "object") return empty;
    if (isPlain(all)) return all as T;
    return (all as Record<string, T>)[projectId] ?? empty;
  }

  private project(projectId: string) {
    if (!isSampleProject(projectId)) {
      throw new ApiError(404, "not_found", `no sample project '${projectId}'`, false);
    }
    return SAMPLE_PROJECTS[projectId];
  }

  async createProject(): Promise<{ project_id: string }> {
    throw NOT_AVAILABLE("Creating a project");
  }
  async submitBrief(): Promise<{ job_id: string }> {
    throw NOT_AVAILABLE("Generating a design from a brief");
  }
  async editDesign(): Promise<{ job_id: string }> {
    throw NOT_AVAILABLE("Editing a design with AI");
  }
  async savePlot(): Promise<void> {
    throw NOT_AVAILABLE("Saving a plot");
  }
  async createPhotoUpload(): Promise<PhotoUpload> {
    throw NOT_AVAILABLE("Uploading a site photo");
  }
  async getJob(): Promise<JobStatus> {
    throw NOT_AVAILABLE("Job status");
  }
  async approveNegotiation(): Promise<{ sent: boolean }> {
    throw NOT_AVAILABLE("Approving a counter-offer");
  }

  /**
   * The sample quote check (fixtures/quote_check_sample.json), or null for a project without one.
   * Sample mode only: the contract has no GET for a quote check; live results come from the quote
   * job (CR-21).
   */
  async quoteCheck(projectId: string): Promise<QuoteResult | null> {
    this.project(projectId);
    const all = await this.file<Record<string, unknown> | null>("quote_check_sample.json", null);
    if (!all || !(projectId in all)) return null;
    const result = readQuoteResult(all[projectId]);
    if (!result) throw new ApiError(500, "bad_sample", "the sample quote check is not in the expected shape", false);
    return result;
  }

  /**
   * The sample rent and resale ranges (fixtures/valuation_sample.json, built from made-up
   * listings), or null for a project without one. Sample mode only: the contract has no
   * valuation endpoint yet (CR-23).
   */
  async valuation(projectId: string): Promise<Valuation | null> {
    this.project(projectId);
    const all = await this.file<Record<string, unknown> | null>("valuation_sample.json", null);
    if (!all || !(projectId in all)) return null;
    const result = readValuation(all[projectId]);
    if (!result) throw new ApiError(500, "bad_sample", "the sample valuation is not in the expected shape", false);
    return result;
  }

  async getDesign(projectId: string, version: number): Promise<Design> {
    const p = this.project(projectId);
    if (version !== 1) throw new ApiError(404, "not_found", `sample designs only have version 1`, false);
    const plan = await this.file<Plan | null>(p.plan, null);
    if (!plan) throw new ApiError(404, "not_found", `sample plan ${p.plan} is missing`, false);
    const findings = await this.listFindings(projectId, version);
    return { plan_json: plan, glb_url: null, findings };
  }

  async listFindings(projectId: string, version: number): Promise<Finding[]> {
    this.project(projectId);
    if (version !== 1) return [];
    return this.forProject<Finding[]>("findings_sample.json", projectId, Array.isArray, []);
  }

  async getCare(projectId: string): Promise<CarePlan> {
    this.project(projectId);
    const isPlan = (v: unknown) => Array.isArray((v as Partial<CarePlan>).stages);
    return this.forProject<CarePlan>("care_sample.json", projectId, isPlan, { stages: [], care_tasks: [] });
  }

  async listDeviations(projectId: string): Promise<Deviation[]> {
    this.project(projectId);
    return this.forProject<Deviation[]>("deviation_sample.json", projectId, Array.isArray, []);
  }

  async getBoq(projectId: string): Promise<BoqItem[]> {
    this.project(projectId);
    return this.forProject<BoqItem[]>("boq_sample.json", projectId, Array.isArray, []);
  }
}

export interface WaitOptions {
  intervalMs?: number;
  timeoutMs?: number;
  signal?: AbortSignal;
  onStatus?: (s: JobStatus) => void;
  sleep?: (ms: number) => Promise<void>;
}

/** Polls GET /jobs/{id} until done or error (the WebSocket push can replace this later). */
export async function waitForJob(api: NakshaApi, jobId: string, opts: WaitOptions = {}): Promise<unknown> {
  const { intervalMs = 1500, timeoutMs = 180_000, signal, onStatus } = opts;
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  let waited = 0;
  for (;;) {
    if (signal?.aborted) throw new ApiError(0, "aborted", "stopped waiting for the job", false);
    const s = await api.getJob(jobId);
    onStatus?.(s);
    if (s.status === "done") return s.result;
    if (s.status === "error") {
      const e = s.error;
      throw new ApiError(200, e?.code ?? "job_error", e?.message ?? "the job failed", e?.retryable ?? false);
    }
    if (waited >= timeoutMs) throw new ApiError(0, "job_timeout", "the job is taking too long", true);
    await sleep(intervalMs);
    waited += intervalMs;
  }
}

let cached: NakshaApi | null = null;

/** The API for this build: live when NEXT_PUBLIC_API_URL is set, otherwise sample mode. */
export function getApi(): NakshaApi {
  if (!cached) {
    const url = process.env.NEXT_PUBLIC_API_URL?.trim();
    cached = url ? new HttpApi(url) : new SampleApi();
  }
  return cached;
}
