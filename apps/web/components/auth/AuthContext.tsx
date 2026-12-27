"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";
import { apiClient, ApiError } from "@/lib/api-client";
import {
  clearStoredToken,
  getStoredEmail,
  getStoredToken,
  setStoredEmail,
  setStoredToken,
} from "@/lib/token-store";
import type {
  LoginRequest,
  ProfileResponse,
  SignupRequest,
  SignupResponse,
  UserResponse,
} from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

export interface AuthContextValue {
  status: AuthStatus;
  user: UserResponse | null;
  email: string | null;
  profile: ProfileResponse | null;
  login: (payload: LoginRequest) => Promise<void>;
  signup: (payload: SignupRequest) => Promise<SignupResponse>;
  logout: () => Promise<void>;
  invalidateSession: (redirectPath?: string) => void;
  refreshProfile: () => Promise<ProfileResponse | null>;
  setProfile: (profile: ProfileResponse) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<UserResponse | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const [profile, setProfileState] = useState<ProfileResponse | null>(null);
  const redirectingRef = useRef(false);

  const clearAuthState = useCallback(() => {
    clearStoredToken();
    setUser(null);
    setEmail(null);
    setProfileState(null);
    setStatus("unauthenticated");
  }, []);

  const handleUnauthorized = useCallback(() => {
    clearAuthState();
    if (!redirectingRef.current && typeof window !== "undefined") {
      const path = window.location.pathname;
      if (path !== "/login" && path !== "/signup" && path !== "/") {
        redirectingRef.current = true;
        const safeNext = encodeURIComponent(path);
        router.replace(`/login?next=${safeNext}`);
        window.setTimeout(() => {
          redirectingRef.current = false;
        }, 500);
      }
    }
  }, [clearAuthState, router]);

  useEffect(() => {
    apiClient.setUnauthorizedHandler(handleUnauthorized);
    return () => {
      apiClient.setUnauthorizedHandler(null);
    };
  }, [handleUnauthorized]);

  useEffect(() => {
    let active = true;
    const token = getStoredToken();
    if (!token) {
      setStatus("unauthenticated");
      return;
    }

    const controller = new AbortController();
    apiClient
      .getProfile({ token, notifyUnauthorized: false, signal: controller.signal })
      .then((loadedProfile) => {
        if (!active) return;
        setEmail(getStoredEmail());
        setProfileState(loadedProfile);
        setStatus("authenticated");
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        if (error instanceof ApiError && error.isUnauthorized) {
          clearAuthState();
          return;
        }
        // On transient network failure, retain token absent proof of revocation?
        // Fail closed to unauthenticated UI so protected screens never render stale state.
        setStatus("unauthenticated");
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [clearAuthState]);

  const login = useCallback(async (payload: LoginRequest) => {
    const response = await apiClient.login(payload);
    setStoredToken(response.token, response.expires_at);
    setStoredEmail(response.user.email ?? payload.email);
    setUser(response.user);
    setEmail(response.user.email ?? payload.email);
    try {
      const loadedProfile = await apiClient.getProfile({
        token: response.token,
        notifyUnauthorized: false,
      });
      setProfileState(loadedProfile);
    } catch {
      // Profile fetch can be retried on the destination screen; token is valid.
      setProfileState(null);
    }
    setStatus("authenticated");
  }, []);

  const signup = useCallback(async (payload: SignupRequest) => {
    return apiClient.signup(payload);
  }, []);

  const logout = useCallback(async () => {
    const token = getStoredToken();
    try {
      if (token) {
        await apiClient.logout(token);
      }
    } catch {
      // Always clear local authentication state even if backend revocation fails.
    } finally {
      clearAuthState();
      router.replace("/login");
    }
  }, [clearAuthState, router]);

  const refreshProfile = useCallback(async () => {
    if (!getStoredToken()) return null;
    const loaded = await apiClient.getProfile();
    setProfileState(loaded);
    return loaded;
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      email: user?.email ?? email,
      profile,
      login,
      signup,
      logout,
      invalidateSession: (redirectPath?: string) => {
        clearAuthState();
        if (redirectPath && redirectPath.startsWith("/") && !redirectPath.startsWith("//")) {
          router.replace(`/login?next=${encodeURIComponent(redirectPath)}`);
        } else {
          router.replace("/login");
        }
      },
      refreshProfile,
      setProfile: setProfileState,
    }),
    [status, user, email, profile, login, signup, logout, clearAuthState, router, refreshProfile],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return ctx;
}
