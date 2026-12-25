import { createApi } from "../common/http";

const api = createApi("/api/dsh");

export interface DshRelease {
  tag: string;
  version: string;
  title: string;
  published_at: string;
  html_url: string;
  prerelease: number;
  notes: string;
  fetched_at: string;
}

export interface DshCheck {
  id: number;
  checked_at: string;
  status: "ok" | "failed";
  latest_version: string | null;
  previous_version: string;
  is_new: number;
  releases_count: number;
  elapsed_ms: number;
  error: string;
  source: string;
}

export interface DshScheduler {
  alive: boolean;
  watchdog_alive: boolean;
  last_round: string | null;
  round_age_seconds: number | null;
  restarts: number;
  interval_seconds: number;
  started_at: string | null;
  last_result: Record<string, unknown>;
}

export interface DshOverview {
  latest: DshRelease | null;
  releases: DshRelease[];
  checks: DshCheck[];
  last_check: DshCheck | null;
  new_detected: boolean;
  new_check: DshCheck | null;
  mail_enabled: boolean;
  scheduler: DshScheduler;
  sources: {
    official_site: string;
    releases_page: string;
    interval_seconds: number;
  };
}

export interface DshCheckResult {
  ok: boolean;
  checked_at: string;
  latest_version: string;
  previous_version: string;
  is_new: boolean;
  releases_count: number;
  elapsed_ms: number;
  error: string;
  source: string;
}

export const dshApi = {
  overview: () => api.get<DshOverview>("/releases"),
  check: () => api.post<DshCheckResult>("/check"),
};

/* ---------------------------------------------------------------- 私有管理 */

export interface DshSender {
  configured: boolean;
  host: string;
  port: number;
  user: string;
  password_set: boolean;
  use_ssl: boolean;
  enabled: boolean;
  updated_at: string;
}

export interface DshRecipient {
  email: string;
  enabled: number;
  created_at: string;
}

export interface DshMailLog {
  id: number;
  sent_at: string;
  recipient: string;
  version: string;
  kind: "release" | "manual" | "test";
  status: "ok" | "failed";
  error: string;
}

export interface DshAdminConfig {
  sender: DshSender;
  recipients: DshRecipient[];
  logs: DshMailLog[];
  mail_enabled: boolean;
  latest_version: string;
  defaults: { host: string; port: number; use_ssl: boolean };
}

const adminApi = createApi("/api/dsh/admin");

export const dshAdminApi = {
  session: () => adminApi.get<{ valid: boolean }>("/session").then((d) => d.valid),
  auth: (password: string) => adminApi.post<{ ok: boolean }>("/auth", { password }),
  logout: () => adminApi.post<{ ok: boolean }>("/logout"),
  config: () => adminApi.get<DshAdminConfig>("/config"),
  setRecipients: (items: { email: string; enabled: boolean }[]) =>
    adminApi.put<{ ok: boolean; recipients: DshRecipient[] }>("/recipients", { items }),
  setSender: (data: {
    host: string; port: number; user: string; password: string;
    use_ssl: boolean; enabled: boolean;
  }) => adminApi.put<{ ok: boolean; sender: DshSender }>("/sender", data),
  test: (to?: string) =>
    adminApi.post<{ ok: boolean; results: { recipient: string; ok: boolean; error: string }[] }>(
      "/test", to ? { to } : {},
    ),
  notify: (to?: string) =>
    adminApi.post<{
      ok: boolean;
      version: string;
      results: { recipient: string; ok: boolean; error: string }[];
    }>("/notify", to ? { to } : {}),
};
