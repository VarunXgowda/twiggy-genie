"use client";

import { useCallback, useEffect, useState } from "react";
import { apiClient, ApiError } from "@/lib/api-client";
import { notifySessionsChanged } from "@/lib/pending-message";
import type { ChatSessionDetailResponse, ChatSessionSummaryResponse } from "@/lib/types";

export interface UseChatSessionResult {
  detail: ChatSessionDetailResponse | null;
  loading: boolean;
  error: string | null;
  notFound: boolean;
  reload: () => Promise<ChatSessionDetailResponse | null>;
  createSession: (title?: string) => Promise<ChatSessionSummaryResponse>;
  updateSummaryFromDone: (params: {
    consentState?: string;
    awaiting?: string | null;
    incrementTurn?: boolean;
  }) => void;
}

export function useChatSession(sessionId: string): UseChatSessionResult {
  const [detail, setDetail] = useState<ChatSessionDetailResponse | null>(null);
  const [loading, setLoading] = useState(Boolean(sessionId));
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);

  const load = useCallback(
    async (signal?: AbortSignal): Promise<ChatSessionDetailResponse | null> => {
      if (!sessionId) {
        setLoading(false);
        return null;
      }
      setLoading(true);
      setError(null);
      setNotFound(false);
      try {
        const response = await apiClient.getChatSession(sessionId, { signal });
        setDetail(response);
        return response;
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return null;
        }
        if (err instanceof ApiError && err.isNotFound) {
          setNotFound(true);
          setError("This conversation could not be found or belongs to another account.");
        } else if (err instanceof ApiError && err.isValidationError) {
          setError("The session identifier in the URL is not a valid UUID.");
        } else {
          setError(
            err instanceof ApiError ? err.message : "Could not load conversation details.",
          );
        }
        return null;
      } finally {
        setLoading(false);
      }
    },
    [sessionId],
  );

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const createSession = useCallback(async (title = "") => {
    const created = await apiClient.createChatSession({ title });
    notifySessionsChanged();
    return created;
  }, []);

  const updateSummaryFromDone = useCallback(
    (params: {
      consentState?: string;
      awaiting?: string | null;
      incrementTurn?: boolean;
    }) => {
      setDetail((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          session: {
            ...prev.session,
            consent_state: params.consentState ?? prev.session.consent_state,
            awaiting:
              params.awaiting !== undefined ? params.awaiting : prev.session.awaiting,
            turn: params.incrementTurn ? prev.session.turn + 1 : prev.session.turn,
            updated_at: new Date().toISOString(),
          },
        };
      });
    },
    [],
  );

  return {
    detail,
    loading,
    error,
    notFound,
    reload: () => load(),
    createSession,
    updateSummaryFromDone,
  };
}
