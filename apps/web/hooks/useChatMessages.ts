"use client";

import { useCallback, useRef, useState } from "react";
import {
  buildSafeToolResultMeta,
  extractStructuredCards,
  formatToolSummary,
} from "@/lib/tool-formatters";
import type { ChatStreamEvent, ChatUiMessage, LiveToolTraceEntry } from "@/lib/sse-types";
import type { ChatMessageItemResponse } from "@/lib/types";

function makeClientId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function hydratePersistedMessages(rows: ChatMessageItemResponse[]): ChatUiMessage[] {
  const result: ChatUiMessage[] = [];
  for (const row of rows) {
    if (row.role !== "user" && row.role !== "assistant") continue;
    const rawText = row.content?.text;
    const text = typeof rawText === "string" ? rawText : "";
    if (!text) continue;
    result.push({
      id: `persisted-${row.id}`,
      role: row.role,
      text,
      createdAt: row.created_at,
      status: "complete",
      toolTraces: [],
      structuredCards: [],
      stoppedReason:
        typeof row.content?.stopped_reason === "string"
          ? row.content.stopped_reason
          : undefined,
    });
  }
  return result;
}

export function useChatMessages() {
  const [messages, setMessages] = useState<ChatUiMessage[]>([]);
  const activeAssistantIdRef = useRef<string | null>(null);
  const toolNameByIdRef = useRef<Map<string, string>>(new Map());

  const hydrateFromHistory = useCallback((rows: ChatMessageItemResponse[]) => {
    activeAssistantIdRef.current = null;
    toolNameByIdRef.current.clear();
    setMessages(hydratePersistedMessages(rows));
  }, []);

  const beginTurn = useCallback((userText: string): string => {
    const nowIso = new Date().toISOString();
    const userMsg: ChatUiMessage = {
      id: makeClientId("user"),
      role: "user",
      text: userText,
      createdAt: nowIso,
      status: "complete",
      toolTraces: [],
      structuredCards: [],
    };
    const assistantId = makeClientId("assistant");
    const assistantMsg: ChatUiMessage = {
      id: assistantId,
      role: "assistant",
      text: "",
      createdAt: nowIso,
      status: "streaming",
      toolTraces: [],
      structuredCards: [],
    };
    activeAssistantIdRef.current = assistantId;
    toolNameByIdRef.current.clear();
    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    return assistantId;
  }, []);

  const applyStreamEvent = useCallback((event: ChatStreamEvent) => {
    const assistantId = activeAssistantIdRef.current;
    if (!assistantId || event.type === "heartbeat") return;

    if (event.type === "token") {
      const chunk = typeof event.data.text === "string" ? event.data.text : "";
      if (!chunk) return;
      setMessages((prev) =>
        prev.map((msg) =>
          msg.id === assistantId ? { ...msg, text: `${msg.text}${chunk}` } : msg,
        ),
      );
      return;
    }

    if (event.type === "tool_start") {
      const callId =
        typeof event.data.id === "string" && event.data.id
          ? event.data.id
          : makeClientId("tool");
      const name = typeof event.data.name === "string" ? event.data.name : "tool";
      toolNameByIdRef.current.set(callId, name);

      const entry: LiveToolTraceEntry = {
        id: callId,
        name,
        status: "running",
        summary: formatToolSummary(name, "running"),
        safeArgs:
          event.data.args &&
          typeof event.data.args === "object" &&
          !Array.isArray(event.data.args)
            ? event.data.args
            : undefined,
      };
      setMessages((prev) =>
        prev.map((msg) =>
          msg.id === assistantId
            ? { ...msg, toolTraces: [...msg.toolTraces, entry] }
            : msg,
        ),
      );
      return;
    }

    if (event.type === "tool_end") {
      const callId = typeof event.data.id === "string" ? event.data.id : "";
      const ok = Boolean(event.data.ok);
      const ms = typeof event.data.ms === "number" ? event.data.ms : undefined;
      const errorCode =
        typeof event.data.error_code === "string" ? event.data.error_code : undefined;
      const matchedName = toolNameByIdRef.current.get(callId) ?? "";
      const nextStatus: LiveToolTraceEntry["status"] = ok ? "completed" : "failed";
      const safeData =
        event.data.data &&
        typeof event.data.data === "object" &&
        !Array.isArray(event.data.data)
          ? event.data.data
          : undefined;
      const extractedCards = extractStructuredCards(matchedName, safeData, ok);
      const safeMeta = buildSafeToolResultMeta(matchedName, safeData, ok);

      setMessages((prev) =>
        prev.map((msg) => {
          if (msg.id !== assistantId) return msg;
          let updatedExisting = false;
          const nextTraces = msg.toolTraces.map((trace) => {
            if (trace.id !== callId) return trace;
            updatedExisting = true;
            return {
              ...trace,
              status: nextStatus,
              durationMs: ms,
              errorCode,
              summary: formatToolSummary(trace.name, nextStatus, ms),
              safeResultMeta: safeMeta,
            };
          });
          if (!updatedExisting && callId) {
            nextTraces.push({
              id: callId,
              name: matchedName || "tool",
              status: nextStatus,
              durationMs: ms,
              errorCode,
              summary: formatToolSummary(matchedName || "tool", nextStatus, ms),
              safeResultMeta: safeMeta,
            });
          }
          return {
            ...msg,
            toolTraces: nextTraces,
            structuredCards: extractedCards
              ? [...msg.structuredCards, extractedCards]
              : msg.structuredCards,
          };
        }),
      );
      return;
    }

    if (event.type === "error") {
      const code = typeof event.data.code === "string" ? event.data.code : "AGENT_ERROR";
      const safeMessage =
        typeof event.data.message === "string" && event.data.message.trim()
          ? event.data.message
          : "Could not complete this response. Please try again.";
      setMessages((prev) =>
        prev.map((msg) =>
          msg.id === assistantId
            ? {
                ...msg,
                status: "error",
                errorCode: code,
                text: msg.text || safeMessage,
              }
            : msg,
        ),
      );
      return;
    }

    if (event.type === "done") {
      const stoppedReason =
        typeof event.data.stopped_reason === "string"
          ? event.data.stopped_reason
          : undefined;
      setMessages((prev) =>
        prev.map((msg) => {
          if (msg.id !== assistantId) return msg;
          const finalStatus = msg.status === "error" ? "error" : "complete";
          return {
            ...msg,
            status: finalStatus,
            stoppedReason,
            // Mark any still-running trace entries as completed/failed safely.
            toolTraces: msg.toolTraces.map((trace) =>
              trace.status === "running"
                ? {
                    ...trace,
                    status: finalStatus === "error" ? "failed" : "completed",
                    summary: formatToolSummary(
                      trace.name,
                      finalStatus === "error" ? "failed" : "completed",
                      trace.durationMs,
                    ),
                  }
                : trace,
            ),
          };
        }),
      );
      activeAssistantIdRef.current = null;
    }
  }, []);

  const failActiveTurn = useCallback((errorMessage: string, errorCode?: string) => {
    const assistantId = activeAssistantIdRef.current;
    if (!assistantId) return;
    setMessages((prev) =>
      prev.map((msg) => {
        if (msg.id !== assistantId) return msg;
        return {
          ...msg,
          status: "error",
          errorCode,
          text: msg.text || errorMessage,
          toolTraces: msg.toolTraces.map((trace) =>
            trace.status === "running"
              ? {
                  ...trace,
                  status: "failed",
                  summary: formatToolSummary(trace.name, "failed", trace.durationMs),
                }
              : trace,
          ),
        };
      }),
    );
    activeAssistantIdRef.current = null;
  }, []);

  const finalizeIfStillStreaming = useCallback(() => {
    const assistantId = activeAssistantIdRef.current;
    if (!assistantId) return;
    setMessages((prev) =>
      prev.map((msg) =>
        msg.id === assistantId && msg.status === "streaming"
          ? {
              ...msg,
              status: "complete",
              toolTraces: msg.toolTraces.map((trace) =>
                trace.status === "running"
                  ? {
                      ...trace,
                      status: "completed",
                      summary: formatToolSummary(
                        trace.name,
                        "completed",
                        trace.durationMs,
                      ),
                    }
                  : trace,
              ),
            }
          : msg,
      ),
    );
    activeAssistantIdRef.current = null;
  }, []);

  return {
    messages,
    hydrateFromHistory,
    beginTurn,
    applyStreamEvent,
    failActiveTurn,
    finalizeIfStillStreaming,
  };
}
