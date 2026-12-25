/**
 * Public frontend runtime configuration.
 * Contains no secrets and no business rules.
 */
export const publicConfig = {
  apiUrl: process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000",
} as const;
