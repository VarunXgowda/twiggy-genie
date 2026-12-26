/**
 * Dedicated typed SSE client using `fetch()` + `ReadableStream` so Bearer tokens
 * can be attached to POST `/api/chat/sessions/{session_id}/messages/stream`.
 *
 * Security invariants:
 * - Never retries a POST request automatically.
 * - Never logs tokens, headers, or raw SSE payloads.
 * - Releases stream reader cleanly on completion, error, or abort.
 */

import { ApiError } from "./api-client";
import { publicConfig } from "./config";
import { getStoredToken } from "./token-store";
import type { ChatStreamEvent } from "./sse-types";
import type { ApiErrorDetailItem, ApiErrorEnvelope } from "./types";

const KNOWN_SSE_EVENTS = new Set([
  "token",
  "tool_start",
  "tool_end",
  "preview",
  "error",
  "done",
]);

function normalizeBaseUrl(raw: string): string {
  return raw.replace(/\/+$/, "");
}

function isErrorEnvelope(value: unknown): value is ApiErrorEnvelope {
  if (!value || typeof value !== "object") return false;
  const err = (value as Record<string, unknown>).error;
  return (
    typeof err === "object" &&
    err !== null &&
    typeof (err as Record<string, unknown>).code === "string" &&
    typeof (err as Record<string, unknown>).message === "string"
  );
}

export interface SseFrame {
  event: string;
  data: string;
  isComment: boolean;
}

/**
 * Incremental SSE frame parser handling:
 * - Arbitrary chunk boundaries (including mid-line and mid-CRLF splits)
 * - Multiple `data:` lines concatenated with `\n`
 * - Heartbeat / comment lines starting with `:`
 */
export function createSseFrameParser(onFrame: (frame: SseFrame) => void) {
  let buffer = "";
  let eventName = "message";
  let dataLines: string[] = [];

  function flushEvent() {
    if (dataLines.length === 0) {
      eventName = "message";
      return;
    }
    const joined = dataLines.join("\n");
    const emittedEvent = eventName;
    eventName = "message";
    dataLines = [];
    onFrame({ event: emittedEvent, data: joined, isComment: false });
  }

  function processLine(rawLine: string) {
    const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine;
    if (line === "") {
      flushEvent();
      return;
    }
    if (line.startsWith(":")) {
      onFrame({ event: "comment", data: line.slice(1).trim(), isComment: true });
      return;
    }
    const colonIdx = line.indexOf(":");
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    let value = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }

    if (field === "event") {
      eventName = value || "message";
    } else if (field === "data") {
      dataLines.push(value);
    }
  }

  return {
    push(chunk: string) {
      buffer += chunk;
      let newlineIdx = buffer.indexOf("\n");
      while (newlineIdx !== -1) {
        const line = buffer.slice(0, newlineIdx);
        buffer = buffer.slice(newlineIdx + 1);
        processLine(line);
        newlineIdx = buffer.indexOf("\n");
      }
    },
    finish() {
      if (buffer.length > 0) {
        processLine(buffer);
        buffer = "";
      }
      flushEvent();
    },
  };
}

export function parseChatStreamFrame(frame: SseFrame): ChatStreamEvent | null {
  if (frame.isComment) {
    return { type: "heartbeat" };
  }
  if (!KNOWN_SSE_EVENTS.has(frame.event)) {
    return null;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(frame.data);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return null;
  }
  return {
    type: frame.event as Exclude<ChatStreamEvent["type"], "heartbeat">,
    data: parsed as Record<string, unknown>,
  } as ChatStreamEvent;
}

export interface StreamChatMessageParams {
  sessionId: string;
  message: string;
  signal?: AbortSignal;
  baseUrl?: string;
  token?: string | null;
  onEvent: (event: ChatStreamEvent) => void;
  onUnauthorized?: () => void;
}

/**
 * Execute one POST SSE chat turn. Rejects with `ApiError` on non-2xx responses
 * or network errors; silently returns when aborted via `signal`.
 */
export async function streamChatMessage({
  sessionId,
  message,
  signal,
  baseUrl = publicConfig.apiUrl,
  token: explicitToken,
  onEvent,
  onUnauthorized,
}: StreamChatMessageParams): Promise<void> {
  const token = explicitToken !== undefined ? explicitToken : getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const endpoint = `${normalizeBaseUrl(baseUrl)}/api/chat/sessions/${encodeURIComponent(
    sessionId,
  )}/messages/stream`;

  let response: Response;
  try {
    response = await fetch(endpoint, {
      method: "POST",
      headers,
      body: JSON.stringify({ message }),
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      return;
    }
    throw new ApiError({
      status: 0,
      code: "NETWORK_ERROR",
      message:
        "Connection to Twiggy Genie was interrupted before the response began. Please check your connection and send your message again when ready.",
    });
  }

  if (!response.ok) {
    let parsed: unknown = null;
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }

    let code = `HTTP_${response.status}`;
    let errMessage = "Could not start the assistant stream. Please try again.";
    let details: Record<string, unknown> = {};
    let fieldErrors: ApiErrorDetailItem[] = [];

    if (isErrorEnvelope(parsed)) {
      code = parsed.error.code;
      errMessage = parsed.error.message;
      details = parsed.error.details ?? {};
      if (Array.isArray(parsed.error.details?.errors)) {
        fieldErrors = parsed.error.details.errors;
      }
    } else if (response.status === 401) {
      code = "UNAUTHENTICATED";
      errMessage = "Your session has expired. Please sign in again.";
    } else if (response.status === 404) {
      code = "NOT_FOUND";
      errMessage = "This conversation could not be found or belongs to another account.";
    } else if (response.status === 409) {
      code = "TURN_IN_PROGRESS";
      errMessage = "Another request is already running for this conversation.";
    }

    if (response.status === 401 && onUnauthorized) {
      onUnauthorized();
    }

    throw new ApiError({
      status: response.status,
      code,
      message: errMessage,
      details,
      fieldErrors,
    });
  }

  if (!response.body) {
    throw new ApiError({
      status: 0,
      code: "STREAM_UNAVAILABLE",
      message: "The server did not return a streaming response body.",
    });
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = createSseFrameParser((frame) => {
    const evt = parseChatStreamFrame(frame);
    if (evt) {
      onEvent(evt);
    }
  });

  try {
    while (true) {
      if (signal?.aborted) {
        return;
      }
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      if (value) {
        parser.push(decoder.decode(value, { stream: true }));
      }
    }
    const tail = decoder.decode();
    if (tail) {
      parser.push(tail);
    }
    parser.finish();
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      return;
    }
    throw new ApiError({
      status: 0,
      code: "STREAM_INTERRUPTED",
      message:
        "The response stream was interrupted. Completed messages have been kept; please verify your latest state before sending another message.",
    });
  } finally {
    try {
      await reader.cancel();
    } catch {
      // Ignore cancel errors on already-closed streams.
    }
    try {
      reader.releaseLock();
    } catch {
      // Ignore release errors.
    }
  }
}

export interface OrderStatusStreamEvent {
  type: "heartbeat" | "order_status";
  data?: {
    order_id?: string;
    status?: string;
    history?: Array<{ status: string; at: string }>;
  };
}

export interface StreamOrderEventsParams {
  orderId: string;
  signal?: AbortSignal;
  baseUrl?: string;
  token?: string | null;
  onEvent: (event: OrderStatusStreamEvent) => void;
  onUnauthorized?: () => void;
}

/**
 * Subscribe to live order lifecycle SSE updates (`GET /api/orders/{order_id}/events`)
 * using `fetch()` + `ReadableStream` so Bearer tokens remain in headers only.
 */
export async function streamOrderEvents({
  orderId,
  signal,
  baseUrl = publicConfig.apiUrl,
  token: explicitToken,
  onEvent,
  onUnauthorized,
}: StreamOrderEventsParams): Promise<void> {
  const token = explicitToken !== undefined ? explicitToken : getStoredToken();
  const headers: Record<string, string> = {
    Accept: "text/event-stream",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const endpoint = `${normalizeBaseUrl(baseUrl)}/api/orders/${encodeURIComponent(
    orderId,
  )}/events`;

  let response: Response;
  try {
    response = await fetch(endpoint, {
      method: "GET",
      headers,
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      return;
    }
    throw new ApiError({
      status: 0,
      code: "NETWORK_ERROR",
      message: "Lost connection while tracking your order status.",
    });
  }

  if (!response.ok) {
    if (response.status === 401 && onUnauthorized) {
      onUnauthorized();
    }
    throw new ApiError({
      status: response.status,
      code: response.status === 404 ? "NOT_FOUND" : `HTTP_${response.status}`,
      message:
        response.status === 404
          ? "Order not found or does not belong to your account."
          : "Could not connect to live order updates.",
    });
  }

  if (!response.body) return;

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = createSseFrameParser((frame) => {
    if (frame.isComment) {
      onEvent({ type: "heartbeat" });
      return;
    }
    if (frame.event !== "order_status") return;
    try {
      const parsed = JSON.parse(frame.data) as OrderStatusStreamEvent["data"];
      if (parsed && typeof parsed === "object") {
        onEvent({ type: "order_status", data: parsed });
      }
    } catch {
      // Ignore malformed SSE JSON safely.
    }
  });

  try {
    while (true) {
      if (signal?.aborted) return;
      const { value, done } = await reader.read();
      if (done) break;
      if (value) {
        parser.push(decoder.decode(value, { stream: true }));
      }
    }
    const tail = decoder.decode();
    if (tail) parser.push(tail);
    parser.finish();
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      return;
    }
    throw new ApiError({
      status: 0,
      code: "STREAM_INTERRUPTED",
      message: "Live order updates paused. Refresh to check the latest status.",
    });
  } finally {
    try {
      await reader.cancel();
    } catch {
      // Ignore cancel errors.
    }
    try {
      reader.releaseLock();
    } catch {
      // Ignore release errors.
    }
  }
}
