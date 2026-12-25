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
