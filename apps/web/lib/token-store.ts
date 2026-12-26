/**
 * Bearer token storage strictly limited to memory + sessionStorage.
 * Never uses localStorage, URLs, cookies, or console logging.
 */

const TOKEN_STORAGE_KEY = "twiggy_genie_auth_token";
const TOKEN_EXPIRY_STORAGE_KEY = "twiggy_genie_auth_expires_at";

let inMemoryToken: string | null = null;
let inMemoryExpiresAt: string | null = null;

function isSessionStorageAvailable(): boolean {
  return typeof window !== "undefined" && typeof window.sessionStorage !== "undefined";
}

function isExpired(expiresAt: string | null): boolean {
  if (!expiresAt) return false;
  const parsed = Date.parse(expiresAt);
  if (Number.isNaN(parsed)) return false;
  return parsed <= Date.now();
}

export function getStoredToken(): string | null {
  if (inMemoryToken) {
    if (isExpired(inMemoryExpiresAt)) {
      clearStoredToken();
      return null;
    }
    return inMemoryToken;
  }
  if (!isSessionStorageAvailable()) return null;

  try {
    const token = window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
    const expiresAt = window.sessionStorage.getItem(TOKEN_EXPIRY_STORAGE_KEY);
    if (!token) return null;
    if (isExpired(expiresAt)) {
      clearStoredToken();
      return null;
    }
    inMemoryToken = token;
    inMemoryExpiresAt = expiresAt;
    return token;
  } catch {
    return null;
  }
}

export function setStoredToken(token: string, expiresAt?: string | null): void {
  inMemoryToken = token;
  inMemoryExpiresAt = expiresAt ?? null;
  if (!isSessionStorageAvailable()) return;

  try {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    if (expiresAt) {
      window.sessionStorage.setItem(TOKEN_EXPIRY_STORAGE_KEY, expiresAt);
    } else {
      window.sessionStorage.removeItem(TOKEN_EXPIRY_STORAGE_KEY);
    }
  } catch {
    // Keep memory token usable even if sessionStorage is restricted.
  }
}

export function clearStoredToken(): void {
  inMemoryToken = null;
  inMemoryExpiresAt = null;
  if (!isSessionStorageAvailable()) return;

  try {
    window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    window.sessionStorage.removeItem(TOKEN_EXPIRY_STORAGE_KEY);
  } catch {
    // Ignore storage cleanup errors.
  }
}
