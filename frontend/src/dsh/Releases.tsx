/**
 * DeepSeek Harness 版本发布看板（公开）。
 *
 * 数据来自后端每小时一次的巡检缓存（官网入口 + 官方 Releases 清单），
 * 页面本身不直连外网；「立即检查」走带冷却的后端接口。
 */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ExternalLink,
  History,
  Mail,
  Newspaper,
  RefreshCw,
  Rocket,
  Sparkles,
} from "lucide-react";
import { PageHeader } from "../common/PageHeader";
import { Empty, ErrorBlock, Loading, errText } from "../common/State";
import { BTN_PRIMARY, BTN_SECONDARY, CARD } from "../common/ui";
import { dshApi, type DshOverview } from "./api";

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

function versionColor(version: string): string {
  if (version.includes("alpha")) return "border-rose-400/30 bg-rose-400/10 text-rose-700";
  if (version.includes("rc") || version.includes("beta")) return "border-amber-600/25 bg-amber-100 text-amber-800";
  return "border-emerald-600/25 bg-emerald-500/10 text-emerald-700";
}

export default function Releases() {
  const [data, setData] = useState<DshOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionErr, setActionErr] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      setData(await dshApi.overview());
    } catch (e) {
      setErr(errText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const checkNow = async () => {
    setBusy(true);
    setActionErr("");
    try {
      const res = await dshApi.check();
      if (!res.ok) setActionErr(res.error || "本次巡检失败，请稍后再试");
      await load();
    } catch (e) {
      setActionErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  if (loading && !data) return <Loading />;
  if (err && !data) return <ErrorBlock message={err} onRetry={load} />;
  if (!data) return <Empty text="还没有版本数据" hint="等待首次巡检完成后会自动展示" />;

  const { latest, releases, checks, last_check: lastCheck, new_check: newCheck, mail_enabled, scheduler, sources } = data;
  const intervalMin = Math.round((sources?.interval_seconds || 3600) / 60);

  return (
    <div className="pt-8">
      <PageHeader
        title="DeepSeek Harness 版本发布"
        subtitle="每小时自动巡检 DeepSeek 官网与官方发布页，第一时间掌握最新版本"
        icon={Rocket}
        iconClass="text-brand-gold"
        actions={
          <>
            <Link to="/dsh-admin" className={`${BTN_SECONDARY} px-3 py-2 text-xs`}>
              <Mail size={14} /> 通知设置
            </Link>
            <a
              href={sources?.official_site || "https://www.deepseek.com/harness/"}
              target="_blank"
              rel="noopener noreferrer"
              className={`${BTN_SECONDARY} px-3 py-2 text-xs`}
            >
              <ExternalLink size={14} /> 官网
            </a>
            <button
              onClick={checkNow}
              disabled={busy}
              className={`${BTN_PRIMARY} px-4 py-2 text-xs`}
            >
              <RefreshCw size={14} className={busy ? "animate-spin" : ""} />
              {busy ? "检查中…" : "立即检查"}
            </button>
          </>
        }
      />

      <div className="mt-6 grid gap-5 lg:grid-cols-[1.15fr_1fr]">
        {/* 最新版本主卡 */}
        <section className={`${CARD} p-6`}>
          <div className="flex flex-wrap items-center gap-2 text-xs font-semibold text-paper-600">
            <Sparkles size={14} className="text-brand-gold" />
            最新版本
            {data.new_detected && (
              <span className="rounded-full border border-emerald-600/25 bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-700">
                🆕 发现新版本
              </span>
            )}
          </div>
          {latest ? (
            <>
              <div className="mt-3 flex flex-wrap items-baseline gap-3">
                <span className="font-mono text-4xl font-extrabold tracking-tight text-paper-900">
                  v{latest.version}
                </span>
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${versionColor(latest.version)}`}
                >
                  {latest.prerelease ? "预发布" : "正式版"}
                </span>
              </div>
              {data.new_detected && newCheck?.previous_version && (
                <p className="mt-2 text-xs text-paper-700">
                  相较 <span className="font-mono">{newCheck.previous_version}</span> 有更新（{fmtTime(newCheck.checked_at)} 检出）
                </p>
              )}
              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-paper-600">
                <span>发布时间：{fmtTime(latest.published_at)}</span>
                <span>采集时间：{fmtTime(latest.fetched_at)}</span>
              </div>
              {latest.notes && (
                <pre className="mt-4 max-h-60 overflow-auto whitespace-pre-wrap rounded-2xl border border-paper-100 bg-paper-50 p-4 font-sans text-xs leading-relaxed text-paper-800">
                  {latest.notes}
                </pre>
              )}
              <a
                href={latest.html_url}
                target="_blank"
                rel="noopener noreferrer"
                className={`${BTN_SECONDARY} mt-4 px-3 py-1.5 text-xs`}
              >
                <ExternalLink size={14} /> 查看完整发布说明
              </a>
            </>
          ) : (
            <Empty text="暂无版本数据" hint="首次巡检完成后会显示最新版本" />
          )}
          {actionErr && <p className="mt-3 text-xs text-rose-600">{actionErr}</p>}
        </section>

        {/* 巡检状态 */}
        <section className={`${CARD} p-6`}>
          <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
            <Activity size={15} className="text-brand-gold" /> 巡检状态
          </h3>
          <dl className="mt-4 grid grid-cols-2 gap-3 text-xs">
            <div className="rounded-2xl border border-paper-100 bg-paper-50 p-3">
              <dt className="text-paper-500">巡检周期</dt>
              <dd className="mt-1 font-semibold text-paper-900">每 {intervalMin} 分钟</dd>
            </div>
            <div className="rounded-2xl border border-paper-100 bg-paper-50 p-3">
              <dt className="text-paper-500">调度存活</dt>
              <dd className="mt-1 font-semibold text-paper-900">
                {scheduler?.alive ? "正常" : "未运行"}
                {scheduler?.watchdog_alive ? " · 看门狗在" : ""}
              </dd>
            </div>
            <div className="rounded-2xl border border-paper-100 bg-paper-50 p-3">
              <dt className="text-paper-500">上次巡检</dt>
              <dd className="mt-1 font-semibold text-paper-900">{fmtTime(lastCheck?.checked_at)}</dd>
            </div>
            <div className="rounded-2xl border border-paper-100 bg-paper-50 p-3">
              <dt className="text-paper-500">上次结果</dt>
              <dd className={`mt-1 font-semibold ${lastCheck?.status === "failed" ? "text-rose-600" : "text-paper-900"}`}>
                {lastCheck ? (lastCheck.status === "ok" ? "成功" : "失败") : "—"}
                {lastCheck?.releases_count ? ` · ${lastCheck.releases_count} 个版本` : ""}
              </dd>
            </div>
            <div className="rounded-2xl border border-paper-100 bg-paper-50 p-3">
              <dt className="text-paper-500">邮件通知</dt>
              <dd className="mt-1 font-semibold text-paper-900">
                {mail_enabled ? "已开启" : "未配置"}
              </dd>
            </div>
          </dl>
          {lastCheck?.status === "failed" && lastCheck.error && (
            <p className="mt-3 break-all rounded-xl border border-rose-400/30 bg-rose-400/10 p-3 text-[11px] text-rose-700">
              {lastCheck.error}
            </p>
          )}
          <p className="mt-4 text-[11px] leading-relaxed text-paper-500">
            数据来源：<a className="underline" href={sources?.official_site} target="_blank" rel="noopener noreferrer">DeepSeek 官网 Harness 页</a>
            {" → "}
            <a className="underline" href={sources?.releases_page} target="_blank" rel="noopener noreferrer">官方 GitHub Releases</a>
            。官网产品页不列版本号，版本清单以官方 Releases 为准。
          </p>
        </section>
      </div>

      {/* 发布清单 */}
      <section className={`${CARD} mt-5 p-6`}>
        <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
          <Newspaper size={15} className="text-brand-gold" /> 历史发布（{releases.length}）
        </h3>
        <div className="mt-4 space-y-3">
          {releases.map((r) => (
            <div key={r.tag} className="rounded-2xl border border-paper-100 bg-paper-50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm font-bold text-paper-900">v{r.version}</span>
                  <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${versionColor(r.version)}`}>
                    {r.prerelease ? "预发布" : "正式版"}
                  </span>
                  <span className="text-[11px] text-paper-500">{fmtTime(r.published_at)}</span>
                </div>
                <a
                  href={r.html_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-[11px] font-medium text-paper-700 underline hover:text-paper-900"
                >
                  发布说明
                </a>
              </div>
              {r.notes && (
                <pre className="mt-2 whitespace-pre-wrap font-sans text-xs leading-relaxed text-paper-700">
                  {r.notes}
                </pre>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* 巡检记录 */}
      <section className={`${CARD} mt-5 p-6`}>
        <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
          <History size={15} className="text-brand-gold" /> 最近巡检记录
        </h3>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-paper-200 text-paper-500">
              <tr>
                <th className="py-2 pr-3 font-medium">时间</th>
                <th className="py-2 pr-3 font-medium">结果</th>
                <th className="py-2 pr-3 font-medium">最新版本</th>
                <th className="py-2 pr-3 font-medium">触发方式</th>
                <th className="py-2 font-medium">说明</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-paper-100 text-paper-800">
              {checks.map((c) => (
                <tr key={c.id}>
                  <td className="py-2 pr-3 tabular-nums">{fmtTime(c.checked_at)}</td>
                  <td className={`py-2 pr-3 font-semibold ${c.status === "failed" ? "text-rose-600" : "text-emerald-700"}`}>
                    {c.status === "ok" ? (c.is_new ? "发现新版" : "成功") : "失败"}
                  </td>
                  <td className="py-2 pr-3 font-mono">{c.latest_version || "—"}</td>
                  <td className="py-2 pr-3">{c.source === "manual" ? "手动" : "定时"}</td>
                  <td className="py-2 text-paper-500">{c.error || `${c.elapsed_ms} ms`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
