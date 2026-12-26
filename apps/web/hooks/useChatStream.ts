"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api-client";
import { streamChatMessage } from "@/lib/sse-client";
import type { ChatStreamEvent } from "@/lib/sse-types";

export interface UseChatStreamOptions {
  sessionId: string;
  onEvent: (event: ChatStreamEvent) => void;
  onUnauthorized?: () => void;
  onStreamError?: (message: string, code?: string) => void;
  onStreamComplete?: () => void;
}

export function useChatStream({
  sessionId,
  onEvent,
  onUnauthorized,
  onStreamError,
  onStreamComplete,
}: UseChatStreamOptions) {
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const inFlightRef = useRef(false);
  const abortControllerRef = useRef<AbortController | null>(null);

  const abort = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    inFlightRef.current = false;
    setIsStreaming(false);
  }, []);

  // Abort active streams cleanly when navigating to another session or unmounting.
  useEffect(() => {
    return () => {
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
        abortControllerRef.current = null;
      }
      inFlightRef.current = false;
    };
  }, [sessionId]);

  const sendMessage = useCallback(
    async (message: string): Promise<boolean> => {
      const cleaned = message.trim();
      if (!cleaned || !sessionId || inFlightRef.current) {
        return false;
      }

      inFlightRef.current = true;
      setIsStreaming(true);
      setStreamError(null);

      const controller = new AbortController();
      abortControllerRef.current = controller;
      let sawErrorEvent = false;

      try {
        await streamChatMessage({
          sessionId,
          message: cleaned,
          signal: controller.signal,
          onUnauthorized,
          onEvent: (evt) => {
            if (evt.type === "error") {
              sawErrorEvent = true;
              const safeMsg =
                typeof evt.data.message === "string" && evt.data.message.trim()
                  ? evt.data.message
                  : "Something went wrong while generating the response.";
              setStreamError(safeMsg);
            }
            onEvent(evt);
          },
        });
        if (!controller.signal.aborted && !sawErrorEvent) {
          onStreamComplete?.();
        }
        return !sawErrorEvent;
      } catch (err: unknown) {
        if (controller.signal.aborted) {
          return false;
        }
        const safeMessage =
          err instanceof ApiError
            ? err.message
            : "The response stream was interrupted. Please review the latest state before sending your message again.";
        const code = err instanceof ApiError ? err.code : "STREAM_INTERRUPTED";
        setStreamError(safeMessage);
        onStreamError?.(safeMessage, code);
        return false;
      } finally {
        if (abortControllerRef.current === controller) {
          abortControllerRef.current = null;
        }
        inFlightRef.current = false;
        setIsStreaming(false);
      }
    },
    [sessionId, onEvent, onUnauthorized, onStreamError, onStreamComplete],
  );

  const clearError = useCallback(() => setStreamError(null), []);

  return {
    isStreaming,
    streamError,
    sendMessage,
    abort,
    clearError,
  };
}
