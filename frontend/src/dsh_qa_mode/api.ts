import { createApi } from "../common/http";

const api = createApi("/api/dsh-qa-mode");

export type SourceStatus = "listed" | "outdated" | "absent" | "unknown_version" | "unreachable";

export interface QaSourceSnapshot {
  source_id: number;
  name: string;
  url: string;
  kind: string;
  optional: number;
  note: string;
  status: SourceStatus;
  version: string | null;
  downloads: number | null;
  downloads_label: string;
  stars: number | null;
  stale: boolean;
  last_ok_at: string | null;
  error: string;
}

export interface QaRound {
  id: number;
  checked_at: string;
  status: "ok" | "failed";
  npm_latest: string;
  npm_published_at: string;
  npm_versions_count: number;
  npm_downloads_week: number | null;
  npm_downloads_month: number | null;
  npm_downloads_start: string;
  npm_downloads_end: string;
  listed_count: number;
  outdated_count: number;
  absent_count: number;
  unreachable_count: number;
  elapsed_ms: number;
  error: string;
  source: string;
}

export interface QaScheduler {
  alive: boolean;
  watchdog_alive: boolean;
  last_round: string | null;
  round_age_seconds: number | null;
  restarts: number;
  interval_seconds: number;
  started_at: string | null;
  last_result: Record<string, unknown>;
}

export interface QaOverview {
  package: string;
  last_round: QaRound | null;
  sources: QaSourceSnapshot[];
  rounds: QaRound[];
  scheduler: QaScheduler;
  catalog: Array<{
    id: number;
    name: string;
    url: string;
    kind: string;
    optional: boolean;
    note: string;
  }>;
  links: {
    npm: string;
    downloads: string;
    guide: string;
    interval_seconds: number;
  };
}

export interface QaCheckResult {
  ok: boolean;
  checked_at: string;
  npm_latest: string;
  previous_version: string;
  is_new: boolean;
  listed_count: number;
  outdated_count: number;
  absent_count: number;
  unreachable_count: number;
  elapsed_ms: number;
  error: string;
  source: string;
  skipped?: boolean;
  reason?: string;
}

export const qaModeApi = {
  overview: () => api.get<QaOverview>("/overview"),
  check: () => api.post<QaCheckResult>("/check"),
};
