/**
 * dsh-qa-mode 插件索引源监控看板（公开）。
 *
 * 数据来自后端每小时一次的巡检缓存（npm 真源 + 17 个 DSH 插件索引源），
 * 页面本身不直连外网；「立即刷新」走带冷却的后端接口。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Clock,
  Download,
  ExternalLink,
  History,
  PackageSearch,
  Radar,
  RefreshCw,
} from "lucide-react";
import { PageHeader } from "../common/PageHeader";
import { Empty, ErrorBlock, Loading, errText } from "../common/State";
import { BTN_PRIMARY, BTN_SECONDARY, CARD, CARD_COMPACT, SEGMENTED } from "../common/ui";
import { qaModeApi, type QaOverview, type QaSourceSnapshot, type SourceStatus } from "./api";

const TIME_FMT: Intl.DateTimeFormatOptions = {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
};

function fmtTime(s?: string | null): string {
  if (!s) return "—";
  const d = new Date(s.length === 19 ? `${s.replace(" ", "T")}+08:00` : s);
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString("zh-CN", TIME_FMT);
}

function fmtNum(n?: number | null): string {
  return typeof n === "number" ? n.toLocaleString("zh-CN") : "—";
}

const STATUS_META: Record<SourceStatus, { label: string; cls: string }> = {
  listed: { label: "已是最新", cls: "border-emerald-600/25 bg-emerald-500/10 text-emerald-700" },
  outdated: { label: "版本落后", cls: "border-amber-600/25 bg-amber-100 text-amber-800" },
  absent: { label: "未收录", cls: "border-paper-200 bg-paper-100 text-paper-600" },
  unknown_version: { label: "版本未知", cls: "border-amber-600/25 bg-amber-100 text-amber-800" },
  unreachable: { label: "不可达", cls: "border-rose-400/30 bg-rose-400/10 text-rose-700" },
};

const FILTERS = [
  { id: "all", label: "全部" },
  { id: "listed", label: "已是最新" },
  { id: "outdated", label: "版本落后" },
  { id: "absent", label: "未收录" },
  { id: "unreachable", label: "不可达" },
] as const;

type FilterId = (typeof FILTERS)[number]["id"];

function matchFilter(s: QaSourceSnapshot, f: FilterId): boolean {
  if (f === "all") return true;
  if (f === "absent") return s.status === "absent" || s.status === "unknown_version";
  return s.status === f;
}

export default function QaModeIndexes() {
  const [data, setData] = useState<QaOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionErr, setActionErr] = useState("");
  const [filter, setFilter] = useState<FilterId>("all");

  const load = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      setData(await qaModeApi.overview());
    } catch (e) {
      setErr(errText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const refreshNow = async () => {
    setBusy(true);
    setActionErr("");
    try {
      const res = await qaModeApi.check();
      if (!res.ok) setActionErr(res.error || res.reason || "本次刷新失败，请稍后再试");
      await load();
    } catch (e) {
      setActionErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const visibleSources = useMemo(
    () => (data?.sources || []).filter((s) => matchFilter(s, filter)),
    [data, filter],
  );

  if (loading && !data) return <Loading />;
  if (err && !data) return <ErrorBlock message={err} onRetry={load} />;
  if (!data) return <Empty text="还没有巡检数据" hint="等待首次巡检完成后会自动展示" />;

  const { last_round: lastRound, sources, rounds, scheduler, links } = data;
  const intervalMin = Math.round((links?.interval_seconds || 3600) / 60);
  const latest = lastRound?.npm_latest || "—";
  const counts = {
    all: sources.length,
    listed: sources.filter((s) => s.status === "listed").length,
    outdated: sources.filter((s) => s.status === "outdated" || s.status === "unknown_version").length,
    absent: sources.filter((s) => s.status === "absent").length,
    unreachable: sources.filter((s) => s.status === "unreachable").length,
  };

  return (
    <div className="pt-8">
      <PageHeader
        title="dsh-qa-mode 索引源监控"
        subtitle="每小时自动巡检 npm 真源与 17 个 DSH 插件索引源，展示收录版本、下载量与滞后情况"
        icon={PackageSearch}
        iconClass="text-brand-gold"
        size="compact"
        actions={
          <>
            <a
              href={links?.guide || "https://github.com/Congxiang1994/dsh-qa-mode/blob/main/docs/index-sources.md"}
              target="_blank"
              rel="noopener noreferrer"
              className={`${BTN_SECONDARY} px-3 py-2 text-xs`}
            >
              <ExternalLink size={14} /> 索引源清单
            </a>
            <button
              onClick={refreshNow}
              disabled={busy}
              className={`${BTN_PRIMARY} px-4 py-2 text-xs`}
            >
              <RefreshCw size={14} className={busy ? "animate-spin" : ""} />
              {busy ? "刷新中…" : "立即刷新"}
            </button>
          </>
        }
      />
      {actionErr && <ErrorBlock className="mt-4" message={actionErr} onRetry={refreshNow} />}

      {/* 核心指标 */}
      <div className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <section className={`${CARD} p-5`}>
          <div className="flex items-center gap-2 text-xs font-semibold text-paper-600">
            <Radar size={14} className="text-brand-gold" /> npm 最新版本
          </div>
          <div className="mt-2 font-mono text-3xl font-extrabold tracking-tight text-paper-900">
            v{latest}
          </div>
          <div className="mt-2 text-[11px] text-paper-500">
            发布于 {fmtTime(lastRound?.npm_published_at)}
            {lastRound?.npm_versions_count ? ` · 共 ${lastRound.npm_versions_count} 个版本` : ""}
          </div>
        </section>
        <section className={`${CARD} p-5`}>
          <div className="flex items-center gap-2 text-xs font-semibold text-paper-600">
            <Download size={14} className="text-brand-gold" /> npm 近 30 天下载
          </div>
          <div className="mt-2 text-3xl font-extrabold tracking-tight tabular-nums text-paper-900">
            {fmtNum(lastRound?.npm_downloads_month)}
          </div>
          <div className="mt-2 text-[11px] text-paper-500">
            近 7 天 {fmtNum(lastRound?.npm_downloads_week)}
            {lastRound?.npm_downloads_end ? ` · 截至 ${lastRound.npm_downloads_end}` : ""}
          </div>
        </section>
        <section className={`${CARD} p-5`}>
          <div className="flex items-center gap-2 text-xs font-semibold text-paper-600">
            <CheckCircle2 size={14} className="text-emerald-600" /> 版本同步
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold tabular-nums text-emerald-700">{counts.listed}</span>
            <span className="text-xs text-paper-500">/ {counts.all} 个索引源已跟上</span>
          </div>
          <div className="mt-2 text-[11px] text-paper-500">
            落后 {counts.outdated} · 未收录 {counts.absent}
          </div>
        </section>
        <section className={`${CARD} p-5`}>
          <div className="flex items-center gap-2 text-xs font-semibold text-paper-600">
            <Activity size={14} className="text-brand-gold" /> 调度状态
          </div>
          <div className="mt-2 text-xl font-extrabold text-paper-900">
            {scheduler?.alive ? "正常运行" : "未运行"}
            <span className="ml-2 text-xs font-medium text-paper-500">
              每 {intervalMin} 分钟
            </span>
          </div>
          <div className="mt-2 text-[11px] text-paper-500">
            上次巡检 {fmtTime(lastRound?.checked_at)}
            {lastRound?.elapsed_ms ? ` · ${(lastRound.elapsed_ms / 1000).toFixed(1)}s` : ""}
          </div>
        </section>
      </div>

      {lastRound?.status === "failed" && lastRound.error && (
        <ErrorBlock className="mt-5" message={`本轮巡检失败：${lastRound.error}`} onRetry={refreshNow} />
      )}

      {/* 索引源明细 */}
      <section className={`${CARD} mt-5 p-6`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
            <Radar size={15} className="text-brand-gold" /> 各索引源收录情况（{counts.all}）
          </h3>
          <div className={`${SEGMENTED} flex-wrap`}>
            {FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setFilter(f.id)}
                className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
                  filter === f.id
                    ? "bg-white/80 text-paper-900 shadow-sm"
                    : "text-paper-600 hover:text-paper-900"
                }`}
              >
                {f.label}
                <span className="ml-1 tabular-nums opacity-70">
                  {f.id === "outdated" ? counts.outdated : counts[f.id]}
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* 手机端用卡片列表，避免 7 列横向滚动；桌面端保持原表格 */}
        <div className="mt-4 space-y-2.5 md:hidden">
          {visibleSources.map((s) => {
            const meta = STATUS_META[s.status] || STATUS_META.absent;
            return (
              <div key={s.source_id} className={`${CARD_COMPACT} p-3.5`}>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <a
                      href={s.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="block break-words text-xs font-semibold text-paper-900 underline decoration-paper-300 underline-offset-2"
                    >
                      {s.source_id}. {s.name}
                    </a>
                    <div className="mt-1 flex items-center gap-1.5 text-[10px] text-paper-500">
                      <span className="font-mono">{s.kind}</span>
                      {s.optional === 1 && (
                        <span className="rounded-full border border-paper-200 px-1.5 py-0.5">optional</span>
                      )}
                    </div>
                  </div>
                  <span className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${meta.cls}`}>
                    {s.status === "unreachable" && <AlertCircle size={10} />}
                    {meta.label}
                  </span>
                </div>
                <dl className="mt-2.5 grid grid-cols-3 gap-2 rounded-xl border border-paper-100 bg-paper-50 p-2.5 text-center">
                  <div>
                    <dt className="text-[10px] text-paper-500">收录版本</dt>
                    <dd className="mt-0.5 font-mono text-xs font-semibold text-paper-900">
                      {s.version ? `v${s.version}` : "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] text-paper-500">索引下载</dt>
                    <dd className="mt-0.5 text-xs font-semibold tabular-nums text-paper-900">
                      {s.downloads != null ? fmtNum(s.downloads) : (s.downloads_label || "—")}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] text-paper-500">Stars</dt>
                    <dd className="mt-0.5 text-xs font-semibold tabular-nums text-paper-900">
                      {fmtNum(s.stars)}
                    </dd>
                  </div>
                </dl>
                {(s.error || s.note) && (
                  <p className={`mt-2 break-words text-[11px] leading-relaxed ${s.error ? "text-rose-600" : "text-paper-500"}`}>
                    {s.error ? (
                      <>
                        {s.stale && s.last_ok_at ? `本轮不可达，沿用 ${fmtTime(s.last_ok_at)} 数据 · ` : ""}
                        {s.error}
                      </>
                    ) : (
                      <>
                        {s.status === "outdated" && lastRound?.npm_latest && (
                          <span className="mr-1 font-medium text-amber-700">落后 v{lastRound.npm_latest}</span>
                        )}
                        {s.note}
                      </>
                    )}
                  </p>
                )}
              </div>
            );
          })}
          {visibleSources.length === 0 && <Empty text="该状态下暂无索引源" />}
        </div>

        <div className="mt-4 hidden overflow-x-auto md:block">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-paper-200 text-paper-500">
              <tr>
                <th className="py-2 pr-3 font-medium">索引源</th>
                <th className="py-2 pr-3 font-medium">机制</th>
                <th className="py-2 pr-3 font-medium">收录版本</th>
                <th className="py-2 pr-3 font-medium">索引下载量</th>
                <th className="py-2 pr-3 font-medium">Stars</th>
                <th className="py-2 pr-3 font-medium">状态</th>
                <th className="py-2 font-medium">说明</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-paper-100 text-paper-800">
              {visibleSources.map((s) => {
                const meta = STATUS_META[s.status] || STATUS_META.absent;
                return (
                  <tr key={s.source_id}>
                    <td className="py-2.5 pr-3">
                      <a
                        href={s.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-semibold text-paper-900 underline decoration-paper-300 underline-offset-2 hover:text-brand-red"
                      >
                        {s.source_id}. {s.name}
                      </a>
                      {s.optional === 1 && (
                        <span className="ml-1.5 rounded-full border border-paper-200 px-1.5 py-0.5 text-[10px] text-paper-500">
                          optional
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 font-mono text-[11px] text-paper-500">{s.kind}</td>
                    <td className="py-2.5 pr-3 font-mono font-semibold">
                      {s.version ? `v${s.version}` : "—"}
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {s.downloads != null ? fmtNum(s.downloads) : (s.downloads_label || "—")}
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">{fmtNum(s.stars)}</td>
                    <td className="py-2.5 pr-3">
                      <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${meta.cls}`}>
                        {s.status === "unreachable" && <AlertCircle size={10} />}
                        {meta.label}
                      </span>
                    </td>
                    <td className="max-w-[360px] break-words py-2.5 text-[11px] text-paper-500">
                      {s.error ? (
                        <span className="text-rose-600">
                          {s.stale && s.last_ok_at
                            ? `本轮不可达，沿用 ${fmtTime(s.last_ok_at)} 数据 · `
                            : ""}
                          {s.error}
                        </span>
                      ) : (
                        <>
                          {s.status === "outdated" && lastRound?.npm_latest && (
                            <span className="mr-1 font-medium text-amber-700">
                              落后 v{lastRound.npm_latest}
                            </span>
                          )}
                          {s.note}
                        </>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {visibleSources.length === 0 && <Empty text="该状态下暂无索引源" />}
        </div>
        <p className="mt-4 text-[11px] leading-relaxed text-paper-500">
          版本真源为 npm <span className="font-mono">dist-tags.latest</span>，下载量真源为 npm Downloads API；
          表中「索引下载量」来自各索引自带的 30 天下载 / 热度字段，不同源统计口径可能不同，仅作分布参考。
          「说明」列标注各源未收录 / 滞后的根因（对齐 2026-12-28 上游全量核查）：区分待重建、待人工审核、
          按设计过滤与无投稿入口，索引滞后不代表插件发布失败。抓取侧采用限并发、超时重试与 ETag/304 条件请求，
          单轮偶发不可达时沿用上次成功快照兜底并标明时间。
        </p>
      </section>

      {/* 巡检记录 */}
      <section className={`${CARD} mt-5 p-6`}>
        <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
          <History size={15} className="text-brand-gold" /> 最近巡检记录
        </h3>
        {/* 手机端巡检记录卡片 */}
        <div className="mt-4 space-y-2.5 md:hidden">
          {rounds.map((r) => (
            <div key={r.id} className={`${CARD_COMPACT} p-3.5`}>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="text-xs font-semibold tabular-nums text-paper-900">{fmtTime(r.checked_at)}</span>
                <span className={`text-[11px] font-semibold ${r.status === "failed" ? "text-rose-600" : "text-emerald-700"}`}>
                  {r.status === "ok" ? "成功" : "失败"}
                </span>
                <span className="ml-auto text-[10px] text-paper-500">{r.source === "manual" ? "手动" : "定时"}</span>
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2 text-center">
                <div className="rounded-xl bg-paper-50 p-2">
                  <div className="text-[10px] text-paper-500">npm 版本</div>
                  <div className="mt-0.5 font-mono text-xs font-semibold text-paper-900">{r.npm_latest || "—"}</div>
                </div>
                <div className="rounded-xl bg-paper-50 p-2">
                  <div className="text-[10px] text-paper-500">30 天下载</div>
                  <div className="mt-0.5 text-xs font-semibold tabular-nums text-paper-900">{fmtNum(r.npm_downloads_month)}</div>
                </div>
                <div className="rounded-xl bg-paper-50 p-2">
                  <div className="text-[10px] text-paper-500">耗时</div>
                  <div className="mt-0.5 text-xs font-semibold tabular-nums text-paper-900">{r.elapsed_ms} ms</div>
                </div>
              </div>
              <div className="mt-2 grid grid-cols-4 gap-1 rounded-xl border border-paper-100 px-2 py-1.5 text-center text-[10px] text-paper-600">
                <div>同步 <b className="ml-0.5 tabular-nums text-paper-900">{r.listed_count}</b></div>
                <div>落后 <b className="ml-0.5 tabular-nums text-paper-900">{r.outdated_count}</b></div>
                <div>未收录 <b className="ml-0.5 tabular-nums text-paper-900">{r.absent_count}</b></div>
                <div className={r.unreachable_count ? "font-semibold text-rose-600" : ""}>
                  不可达 <b className="ml-0.5 tabular-nums">{r.unreachable_count}</b>
                </div>
              </div>
              {r.error && <p className="mt-2 break-all text-[11px] text-rose-600">{r.error}</p>}
            </div>
          ))}
          {rounds.length === 0 && <Empty text="暂无巡检记录" hint="每小时自动执行，也可点击右上角「立即刷新」" />}
        </div>

        <div className="mt-4 hidden overflow-x-auto md:block">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-paper-200 text-paper-500">
              <tr>
                <th className="py-2 pr-3 font-medium">时间</th>
                <th className="py-2 pr-3 font-medium">结果</th>
                <th className="py-2 pr-3 font-medium">npm 版本</th>
                <th className="py-2 pr-3 font-medium">30 天下载</th>
                <th className="py-2 pr-3 text-right font-medium">同步</th>
                <th className="py-2 pr-3 text-right font-medium">落后</th>
                <th className="py-2 pr-3 text-right font-medium">未收录</th>
                <th className="py-2 pr-3 text-right font-medium">不可达</th>
                <th className="py-2 pr-3 font-medium">触发方式</th>
                <th className="py-2 font-medium">说明</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-paper-100 text-paper-800">
              {rounds.map((r) => (
                <tr key={r.id}>
                  <td className="py-2 pr-3 tabular-nums">{fmtTime(r.checked_at)}</td>
                  <td className={`py-2 pr-3 font-semibold ${r.status === "failed" ? "text-rose-600" : "text-emerald-700"}`}>
                    {r.status === "ok" ? "成功" : "失败"}
                  </td>
                  <td className="py-2 pr-3 font-mono">{r.npm_latest || "—"}</td>
                  <td className="py-2 pr-3 tabular-nums">{fmtNum(r.npm_downloads_month)}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{r.listed_count}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{r.outdated_count}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{r.absent_count}</td>
                  <td className={`py-2 pr-3 text-right tabular-nums ${r.unreachable_count ? "font-semibold text-rose-600" : ""}`}>
                    {r.unreachable_count}
                  </td>
                  <td className="py-2 pr-3">{r.source === "manual" ? "手动" : "定时"}</td>
                  <td className="py-2 text-paper-500">{r.error || `${r.elapsed_ms} ms`}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rounds.length === 0 && <Empty text="暂无巡检记录" hint="每小时自动执行，也可点击右上角「立即刷新」" />}
        </div>
      </section>

      <div className={`${CARD_COMPACT} mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 p-4 text-[11px] text-paper-600`}>
        <span className="inline-flex items-center gap-1.5 font-semibold text-paper-800">
          <Clock size={13} className="text-brand-gold" /> 定时刷新：每小时一轮
        </span>
        <a
          href={links?.npm || "https://www.npmjs.com/package/dsh-qa-mode"}
          target="_blank"
          rel="noopener noreferrer"
          className="underline hover:text-paper-900"
        >
          npm 包主页
        </a>
        <a
          href={links?.downloads}
          target="_blank"
          rel="noopener noreferrer"
          className="underline hover:text-paper-900"
        >
          npm 下载统计
        </a>
        <a href={links?.guide} target="_blank" rel="noopener noreferrer" className="underline hover:text-paper-900">
          索引源清单说明
        </a>
      </div>
    </div>
  );
}
