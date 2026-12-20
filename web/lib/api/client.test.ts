import { describe, expect, it, vi } from "vitest";
import {
  ApiError,
  HttpApi,
  MAX_MODEL_BYTES,
  SampleApi,
  quoteResultFromJob,
  saveDesignModel,
  uploadToPresignedPost,
  uploadToPresignedUrl,
  valuationFromJob,
  waitForJob,
  type FetchLike,
  type JobStatus,
  type NakshaApi,
} from "./client";
import { loadFixture } from "../plan/fixtures.test-helper";

function json(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("HttpApi", () => {
  it("sends JSON with the bearer token and encodes path ids", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => json(202, { job_id: "j1" }));
    const api = new HttpApi("https://api.example.test/", fetchImpl, async () => "tok");
    await expect(api.submitBrief("p/1", "3BHK east facing")).resolves.toEqual({ job_id: "j1" });
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("https://api.example.test/projects/p%2F1/brief");
    expect(init?.method).toBe("POST");
    expect((init?.headers as Record<string, string>).authorization).toBe("Bearer tok");
    expect(JSON.parse(String(init?.body))).toEqual({ text: "3BHK east facing" });
  });

  it("turns the contract error shape into ApiError", async () => {
    const api = new HttpApi("http://x", async () =>
      json(429, { error: { code: "rate_limited", message: "slow down", retryable: true } }),
    );
    await expect(api.getBoq("p1")).rejects.toMatchObject({ status: 429, code: "rate_limited", retryable: true });
  });

  it("a 200 with a body that is not JSON becomes ApiError, not a SyntaxError", async () => {
    const api = new HttpApi("http://x", async () => new Response("oops", { status: 200 }));
    await expect(api.getBoq("p1")).rejects.toMatchObject({ code: "bad_response" });
  });

  it("handles non-JSON errors, network failures and 204", async () => {
    const html = new HttpApi("http://x", async () => new Response("<h1>bad gateway</h1>", { status: 502, statusText: "Bad Gateway" }));
    await expect(html.getCare("p1")).rejects.toMatchObject({ code: "http_502", retryable: true });
    const down = new HttpApi("http://x", async () => {
      throw new TypeError("fetch failed");
    });
    await expect(down.getCare("p1")).rejects.toMatchObject({ code: "network_error", retryable: true });
    for (const [status, retryable] of [[429, true], [408, true], [404, false]] as const) {
      const plain = new HttpApi("http://x", async () => new Response("Too Many Requests", { status }));
      await expect(plain.getBoq("p1")).rejects.toMatchObject({ status, retryable });
    }
    const noBody = new HttpApi("http://x", async () => new Response(null, { status: 204 }));
    await expect(
      noBody.savePlot("p1", {
        polygon_geojson: { type: "Polygon", coordinates: [[[0, 0], [9, 0], [9, 11], [0, 11], [0, 0]]] },
        facing: "E",
        road_sides: ["E"],
      }),
    ).resolves.toBeUndefined();
  });

  it("asks for a site photo upload URL and sends the design edit text", async () => {
    const fetchImpl = vi.fn<FetchLike>(async (url) =>
      url.endsWith("/photos")
        ? json(200, { upload_url: "https://bucket.s3.example.test/p?sig=1", photo_id: "ph1" })
        : json(202, { job_id: "j2" }),
    );
    const api = new HttpApi("https://api.example.test", fetchImpl, async () => "tok");
    await expect(api.createPhotoUpload("p 1")).resolves.toEqual({ upload_url: "https://bucket.s3.example.test/p?sig=1", photo_id: "ph1" });
    expect(fetchImpl.mock.calls[0][0]).toBe("https://api.example.test/projects/p%201/photos");
    expect(fetchImpl.mock.calls[0][1]?.method).toBe("POST");
    await expect(api.editDesign("p1", 2, "wider kitchen")).resolves.toEqual({ job_id: "j2" });
    expect(fetchImpl.mock.calls[1][0]).toBe("https://api.example.test/projects/p1/designs/2/edit");
    expect(JSON.parse(String(fetchImpl.mock.calls[1][1]?.body))).toEqual({ text: "wider kitchen" });
  });

  it("approves a negotiation with a POST and no body", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => json(200, { sent: true }));
    const api = new HttpApi("https://api.example.test", fetchImpl, async () => "tok");
    await expect(api.approveNegotiation("n/1")).resolves.toEqual({ sent: true });
    expect(fetchImpl.mock.calls[0][0]).toBe("https://api.example.test/negotiations/n%2F1/approve");
    expect(fetchImpl.mock.calls[0][1]?.method).toBe("POST");
    expect(fetchImpl.mock.calls[0][1]?.body).toBeUndefined();
  });
});

describe("uploadToPresignedUrl", () => {
  const photo = new Blob(["jpeg bytes"], { type: "image/jpeg" });

  it("PUTs the file with its type and never sends the API token", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => new Response(null, { status: 200 }));
    await uploadToPresignedUrl("https://bucket.s3.example.test/p/ph1.jpg?X-Amz-Signature=abc", photo, fetchImpl);
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("https://bucket.s3.example.test/p/ph1.jpg?X-Amz-Signature=abc");
    expect(init?.method).toBe("PUT");
    expect(init?.body).toBe(photo);
    expect(init?.headers).toEqual({ "content-type": "image/jpeg" });
  });

  it("refuses addresses that are not https URLs, without sending anything", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => new Response(null, { status: 200 }));
    for (const bad of ["http://bucket.s3.example.test/x", "not a url", "javascript:alert(1)", "file:///etc/passwd"]) {
      await expect(uploadToPresignedUrl(bad, photo, fetchImpl)).rejects.toMatchObject({ code: "bad_upload_url", retryable: false });
    }
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("an expired URL (403) or a server error can be retried with a new URL; a network failure too", async () => {
    for (const [status, retryable] of [[403, true], [500, true], [400, false]] as const) {
      const err = uploadToPresignedUrl("https://b.example.test/x", photo, async () => new Response("<Error/>", { status }));
      await expect(err).rejects.toMatchObject({ status, code: `upload_${status}`, retryable });
    }
    const down = uploadToPresignedUrl("https://b.example.test/x", photo, async () => {
      throw new TypeError("fetch failed");
    });
    await expect(down).rejects.toMatchObject({ code: "network_error", retryable: true });
    await expect(down).rejects.toBeInstanceOf(ApiError);
  });
});

describe("SampleApi", () => {
  const files: Record<string, unknown> = {
    "plan_2bhk.json": loadFixture("plan_2bhk.json"),
    "findings_sample.json": { "sample-2bhk": [{ rule_source: "s", clause: "c", severity: "info", message: "m", element_ids: [] }] },
  };
  const fetchImpl: FetchLike = async (url) => {
    const name = url.split("/").pop()!;
    return name in files ? json(200, files[name]) : new Response("", { status: 404 });
  };
  const api = new SampleApi(fetchImpl);

  it("serves the fixture plan with its sample findings", async () => {
    const d = await api.getDesign("sample-2bhk", 1);
    expect(d.plan_json.floors[0].rooms).toHaveLength(7);
    expect(d.findings).toHaveLength(1);
    expect(d.glb_url).toBeNull();
  });

  it("sample list files may also be the plain GET response shape", async () => {
    const boq = [{ item: "Brick masonry, 230 mm walls", unit: "m3", quantity: 22.13, stage: "masonry" }];
    const plain = new SampleApi(async (url) => (url.endsWith("boq_sample.json") ? json(200, boq) : new Response("", { status: 404 })));
    await expect(plain.getBoq("sample-2bhk")).resolves.toEqual(boq);
  });

  it("missing sample files give empty lists, never invented data", async () => {
    await expect(api.getBoq("sample-2bhk")).resolves.toEqual([]);
    await expect(api.listDeviations("sample-villa")).resolves.toEqual([]);
    await expect(api.getCare("sample-2bhk")).resolves.toEqual({ stages: [], care_tasks: [] });
  });

  it("unknown project and write calls fail clearly", async () => {
    await expect(api.getDesign("nope", 1)).rejects.toMatchObject({ status: 404 });
    await expect(api.getDesign("sample-2bhk", 2)).rejects.toMatchObject({ status: 404 });
    await expect(api.submitBrief()).rejects.toMatchObject({ code: "sample_mode" });
    await expect(api.editDesign()).rejects.toMatchObject({ code: "sample_mode" });
    await expect(api.createPhotoUpload()).rejects.toMatchObject({ code: "sample_mode" });
    await expect(api.approveNegotiation()).rejects.toMatchObject({ code: "sample_mode" });
    expect(api.isSample).toBe(true);
  });

  it("reads the sample quote check, and null for a project without one", async () => {
    const sample = new SampleApi(async (url) =>
      url.endsWith("quote_check_sample.json") ? json(200, loadFixture("quote_check_sample.json")) : new Response("", { status: 404 }),
    );
    const result = await sample.quoteCheck("sample-2bhk");
    expect(result?.check.totals.above_range).toBe(3);
    expect(result?.negotiation?.status).toBe("awaiting_approval");
    await expect(sample.quoteCheck("sample-villa")).resolves.toBeNull();
    await expect(api.quoteCheck("sample-2bhk")).resolves.toBeNull(); // file missing
    await expect(sample.quoteCheck("nope")).rejects.toMatchObject({ status: 404 });
  });

  it("reads the sample valuation, and null when the file is missing", async () => {
    const sample = new SampleApi(async (url) =>
      url.endsWith("valuation_sample.json") ? json(200, loadFixture("valuation_sample.json")) : new Response("", { status: 404 }),
    );
    const v = await sample.valuation("sample-villa");
    expect(v?.design.floors).toBe(2);
    expect(v?.rent.available).toBe(true);
    await expect(api.valuation("sample-2bhk")).resolves.toBeNull(); // file missing
    await expect(sample.valuation("nope")).rejects.toMatchObject({ status: 404 });
    const bad = new SampleApi(async () => json(200, { "sample-2bhk": { design: {} } }));
    await expect(bad.valuation("sample-2bhk")).rejects.toMatchObject({ code: "bad_sample" });
  });

  it("refuses a sample quote check in the wrong shape", async () => {
    const bad = new SampleApi(async () => json(200, { "sample-2bhk": { check: { lines: "x" } } }));
    await expect(bad.quoteCheck("sample-2bhk")).rejects.toMatchObject({ code: "bad_sample" });
  });
});

describe("waitForJob", () => {
  const apiWith = (statuses: JobStatus[]) => {
    let i = 0;
    return { getJob: async () => statuses[Math.min(i++, statuses.length - 1)] } as unknown as NakshaApi;
  };
  const sleep = async () => {};

  it("polls until done and returns the result", async () => {
    const seen: string[] = [];
    const api = apiWith([{ status: "queued" }, { status: "running" }, { status: "done", result: { v: 2 } }]);
    await expect(waitForJob(api, "j", { sleep, onStatus: (s) => seen.push(s.status) })).resolves.toEqual({ v: 2 });
    expect(seen).toEqual(["queued", "running", "done"]);
  });

  it("raises the job error and times out", async () => {
    const failed = apiWith([{ status: "error", error: { code: "bad_brief", message: "no rooms", retryable: false } }]);
    await expect(waitForJob(failed, "j", { sleep })).rejects.toMatchObject({ code: "bad_brief" });
    const stuck = apiWith([{ status: "running" }]);
    await expect(waitForJob(stuck, "j", { sleep, intervalMs: 10, timeoutMs: 30 })).rejects.toMatchObject({ code: "job_timeout" });
    const ac = new AbortController();
    ac.abort();
    await expect(waitForJob(stuck, "j", { sleep, signal: ac.signal })).rejects.toBeInstanceOf(ApiError);
  });
});

describe("upload and job calls proposed in CR-15, CR-21, CR-22 and CR-23", () => {
  it("calls the proposed endpoints with the documented bodies", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => json(200, { job_id: "j1", glb_url: "https://cdn.example.test/m.glb" }));
    const api = new HttpApi("https://api.example.test", fetchImpl, async () => "tok");
    await api.createUpload("p 1", { purpose: "design_model", content_type: "model/gltf-binary", size_bytes: 10 });
    await api.attachDesignModel("p1", 2, "u1");
    await api.submitQuote("p1", "u2");
    await api.startValuation("p1", { version: 1, listings: [] });
    const calls = fetchImpl.mock.calls.map(([url, init]) => [url, init?.method, JSON.parse(String(init?.body))]);
    expect(calls).toEqual([
      ["https://api.example.test/projects/p%201/uploads", "POST", { purpose: "design_model", content_type: "model/gltf-binary", size_bytes: 10 }],
      ["https://api.example.test/projects/p1/designs/2/model", "POST", { upload_id: "u1" }],
      ["https://api.example.test/projects/p1/quotes", "POST", { upload_id: "u2" }],
      ["https://api.example.test/projects/p1/valuation", "POST", { version: 1, listings: [] }],
    ]);
  });
});

describe("uploadToPresignedPost", () => {
  const ticket = { url: "https://bucket.s3.example.test/", fields: { key: "p1/m.glb", policy: "abc" }, max_bytes: 100 };
  const model = new Blob(["glb bytes"], { type: "model/gltf-binary" });

  it("POSTs the form fields first and the file last, without the API token", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => new Response(null, { status: 204 }));
    await uploadToPresignedPost(ticket, model, fetchImpl);
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("https://bucket.s3.example.test/");
    expect(init?.method).toBe("POST");
    expect(init?.headers).toBeUndefined();
    const form = init?.body as FormData;
    expect([...form.keys()]).toEqual(["key", "policy", "file"]);
    expect(form.get("key")).toBe("p1/m.glb");
  });

  it("refuses a non-https address and an empty or too large file, without sending anything", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => new Response(null, { status: 204 }));
    for (const url of ["http://bucket.s3.example.test/", "not a url"]) {
      await expect(uploadToPresignedPost({ ...ticket, url }, model, fetchImpl)).rejects.toMatchObject({ code: "bad_upload_url" });
    }
    await expect(uploadToPresignedPost(ticket, new Blob([]), fetchImpl)).rejects.toMatchObject({ code: "too_large", retryable: false });
    await expect(uploadToPresignedPost({ ...ticket, max_bytes: 3 }, model, fetchImpl)).rejects.toMatchObject({ code: "too_large" });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("an expired form (403), a server error or a network failure can be retried; a bad request cannot", async () => {
    for (const [status, retryable] of [[403, true], [503, true], [429, true], [400, false]] as const) {
      const err = uploadToPresignedPost(ticket, model, async () => new Response("<Error/>", { status }));
      await expect(err).rejects.toMatchObject({ status, code: `upload_${status}`, retryable });
    }
    const down = uploadToPresignedPost(ticket, model, async () => {
      throw new TypeError("fetch failed");
    });
    await expect(down).rejects.toMatchObject({ code: "network_error", retryable: true });
  });
});

describe("saveDesignModel", () => {
  function fakeApi(glbUrl: unknown = "https://cdn.example.test/p1/2.glb") {
    return {
      createUpload: vi.fn(async () => ({ upload_id: "u1", url: "https://bucket.s3.example.test/", fields: { key: "k" }, expires_in: 300, max_bytes: MAX_MODEL_BYTES })),
      attachDesignModel: vi.fn(async () => ({ glb_url: glbUrl })),
    };
  }
  const model = new Blob(["glb"], { type: "model/gltf-binary" });

  it("asks for an upload ticket, sends the model, then attaches it to the design", async () => {
    const api = fakeApi();
    const fetchImpl = vi.fn<FetchLike>(async () => new Response(null, { status: 204 }));
    await expect(saveDesignModel(api as unknown as NakshaApi, "p1", 2, model, fetchImpl)).resolves.toBe("https://cdn.example.test/p1/2.glb");
    expect(api.createUpload).toHaveBeenCalledWith("p1", { purpose: "design_model", content_type: "model/gltf-binary", size_bytes: 3 });
    expect(fetchImpl).toHaveBeenCalledOnce();
    expect(api.attachDesignModel).toHaveBeenCalledWith("p1", 2, "u1");
  });

  it("refuses an empty or too large model before calling the API", async () => {
    const api = fakeApi();
    await expect(saveDesignModel(api as unknown as NakshaApi, "p1", 2, new Blob([]))).rejects.toMatchObject({ code: "bad_file" });
    const big = { size: MAX_MODEL_BYTES + 1 } as Blob;
    await expect(saveDesignModel(api as unknown as NakshaApi, "p1", 2, big)).rejects.toMatchObject({ code: "too_large" });
    expect(api.createUpload).not.toHaveBeenCalled();
  });

  it("does not attach when the upload fails, and rejects a reply without the model address", async () => {
    const api = fakeApi();
    const failed = saveDesignModel(api as unknown as NakshaApi, "p1", 2, model, async () => new Response(null, { status: 500 }));
    await expect(failed).rejects.toMatchObject({ code: "upload_500" });
    expect(api.attachDesignModel).not.toHaveBeenCalled();
    const blank = saveDesignModel(fakeApi("") as unknown as NakshaApi, "p1", 2, model, async () => new Response(null, { status: 204 }));
    await expect(blank).rejects.toMatchObject({ code: "bad_response" });
  });
});

describe("job results", () => {
  it("accepts results in the CR-21 and CR-23 shapes", () => {
    const quotes = loadFixture<Record<string, unknown>>("quote_check_sample.json");
    const values = loadFixture<Record<string, unknown>>("valuation_sample.json");
    expect(quoteResultFromJob(quotes["sample-2bhk"])).toBeTruthy();
    expect(valuationFromJob(values["sample-2bhk"])).toBeTruthy();
  });

  it("a result in the wrong shape is an error, not a blank page", () => {
    for (const bad of [null, {}, "text", { check: 1 }]) {
      expect(() => quoteResultFromJob(bad)).toThrow(ApiError);
      expect(() => valuationFromJob(bad)).toThrow(ApiError);
    }
  });
});

describe("SampleApi live-only calls", () => {
  it("say they need the live API instead of pretending to work", async () => {
    const api = new SampleApi(async () => new Response("", { status: 404 }));
    await expect(api.createUpload()).rejects.toBeInstanceOf(ApiError);
    await expect(api.attachDesignModel()).rejects.toBeInstanceOf(ApiError);
    await expect(api.submitQuote()).rejects.toBeInstanceOf(ApiError);
    await expect(api.startValuation()).rejects.toBeInstanceOf(ApiError);
  });
});
