import { randomUUID } from "node:crypto";
import { NextResponse } from "next/server";
import { createProxyApiErrorEnvelope } from "@/lib/proxyError";

export const dynamic = "force-dynamic";

const MODEL_BASE_URL =
  process.env.MODEL_BASE_URL || "http://127.0.0.1:8001";
const LOCATION_ID = process.env.ECOCAICLE_LOCATION_ID || "ICT-001";
// Leave room for FastAPI's own 180-second upstream deadline to return its 504.
const PROXY_TIMEOUT_MS = 185_000;
const MAX_MULTIPART_BYTES = 11 * 1024 * 1024;

function tracePrediction(event: string, cycleId: string, details: object = {}) {
  if (process.env.NODE_ENV !== "development") return;
  console.info(`[ScanTrace] ${event}`, {
    cycleId,
    timestamp: new Date().toISOString(),
    ...details,
  });
}

export async function POST(req: Request) {
  const routed = new URL(req.url).pathname.match(/^\/api\/kiosk\/([A-Za-z0-9_-]{32})\/classify$/);
  const kioskPath = new URL(req.url).pathname.startsWith('/api/kiosk/');
  if (kioskPath && !routed) return NextResponse.json({error:'kiosk_not_found'}, {status:404});
  let locationId = routed ? '' : LOCATION_ID;
  function proxyApiError(requestId: string, detail: object, status = 502) {
    return NextResponse.json(createProxyApiErrorEnvelope({requestId, locationId, detail}), {status});
  }
  const requestId = randomUUID();
  const cycleId = req.headers.get("x-scan-cycle-id") || "unknown";
  const resetCycleId = req.headers.get("x-reset-cycle-id") || cycleId;
  const upstreamUrl = routed ? `${MODEL_BASE_URL}/kiosks/${routed[1]}/predict` : `${MODEL_BASE_URL}/predict`;
  const startedAt = Date.now();
  let upstreamTimedOut = false;
  let upstreamTimeout: ReturnType<typeof setTimeout> | undefined;
  const upstreamController = new AbortController();
  tracePrediction("prediction request URL", cycleId, {
    url: upstreamUrl,
    requestId,
    resetCycleId,
    timeoutMs: PROXY_TIMEOUT_MS,
  });

  try {
    if (routed) {
      const metadata = await fetch(`${MODEL_BASE_URL}/kiosks/${routed[1]}`, {cache:'no-store', redirect:'error', signal:AbortSignal.timeout(15000)});
      if (!metadata.ok) return NextResponse.json(await metadata.json(), {status:metadata.status});
      locationId = (await metadata.json()).location_id;
    }
    const contentLength = Number(req.headers.get("content-length"));
    if (Number.isFinite(contentLength) && contentLength > MAX_MULTIPART_BYTES) {
      return NextResponse.json(
        { error: "upload_too_large", detail: "Image upload exceeds the 10 MiB limit." },
        { status: 413 },
      );
    }

    // Bound the streamed body before multipart parsing (Content-Length may be absent).
    const reader = req.body?.getReader();
    if (!reader) {
      return NextResponse.json({ error: "missing_file", detail: "Multipart request body is required." }, { status: 400 });
    }
    const chunks: Uint8Array[] = [];
    let totalBytes = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      totalBytes += value.byteLength;
      if (totalBytes > MAX_MULTIPART_BYTES) {
        await reader.cancel();
        return NextResponse.json(
          { error: "upload_too_large", detail: "Image upload exceeds the 10 MiB limit." },
          { status: 413 },
        );
      }
      chunks.push(value);
    }
    const body = new Uint8Array(totalBytes);
    let offset = 0;
    for (const chunk of chunks) {
      body.set(chunk, offset);
      offset += chunk.byteLength;
    }
    const boundedRequest = new Request(req.url, {
      method: req.method,
      headers: req.headers,
      body,
    });
    const formData = await boundedRequest.formData();
    const file = formData.get("file");

    if (!file || typeof file === "string" || typeof file.arrayBuffer !== "function") {
      tracePrediction("prediction request failed", cycleId, {
        requestId,
        resetCycleId,
        reason: "missing_file",
        elapsedMs: Date.now() - startedAt,
      });
      return NextResponse.json(
        { error: "missing_file", detail: "Multipart field 'file' is required." },
        { status: 400 }
      );
    }

    if (file.size > 10 * 1024 * 1024) {
      return NextResponse.json(
        { error: "upload_too_large", detail: "Image upload exceeds the 10 MiB limit." },
        { status: 413 },
      );
    }

    const upstreamFormData = new FormData();
    upstreamFormData.append("file", file, file.name || "capture.jpg");

    tracePrediction("image payload created", cycleId, {
      requestId,
      mimeType: file.type || "unknown",
      byteLength: file.size,
    });
    // The browser may hit its 30-second UI deadline first. Let this upstream
    // request finish or reach its own bounded deadline so an automatic reset
    // cannot overlap an inference that is still running.
    upstreamTimeout = setTimeout(() => {
      upstreamTimedOut = true;
      upstreamController.abort();
    }, PROXY_TIMEOUT_MS);
    const res = await fetch(upstreamUrl, {
      method: "POST",
      body: upstreamFormData,
      headers: {
        "x-scan-cycle-id": cycleId,
        "x-reset-cycle-id": resetCycleId,
      },
      signal: upstreamController.signal,
    });

    const raw = await res.text();

    try {
      const payload = JSON.parse(raw);
      tracePrediction("prediction request completed", cycleId, {
        requestId,
        status: res.status,
        elapsedMs: Date.now() - startedAt,
      });
      return NextResponse.json(payload, { status: res.status });
    } catch {
      tracePrediction("prediction request failed", cycleId, {
        requestId,
        reason: "invalid_backend_response",
        status: res.status,
        elapsedMs: Date.now() - startedAt,
      });
      return proxyApiError(
        requestId,
        {
          error: "invalid_backend_response",
          type: "InvalidBackendResponse",
          message: "Backend returned a non-JSON response.",
        },
        res.ok ? 502 : (res.status || 502),
      );
    }
  } catch (err: any) {
    if (upstreamTimedOut) {
      const elapsedMs = Date.now() - startedAt;
      tracePrediction("prediction request failed", cycleId, {
        requestId,
        reason: "upstream_timeout",
        timeoutMs: PROXY_TIMEOUT_MS,
        elapsedMs,
      });
      return proxyApiError(
        requestId,
        {
          error: "prediction_timeout",
          type: "TimeoutError",
          message: `Prediction service exceeded the ${PROXY_TIMEOUT_MS / 1000}-second upstream timeout.`,
        },
        504,
      );
    }
    tracePrediction("prediction request failed", cycleId, {
      requestId,
      name: err?.name || "Error",
      message: err?.message || "Prediction request failed.",
      elapsedMs: Date.now() - startedAt,
    });
    console.error("classify proxy error:", {
      name: err?.name || "Error",
      message: err?.message || "Prediction request failed.",
    });

    return proxyApiError(
      requestId,
      {
        error: "model_unavailable",
        type: err?.name || "ProxyError",
        message: "Prediction service is unavailable.",
      },
      502,
    );
  } finally {
    if (upstreamTimeout !== undefined) clearTimeout(upstreamTimeout);
  }
}
