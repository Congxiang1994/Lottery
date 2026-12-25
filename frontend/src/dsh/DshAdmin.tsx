/**
 * DeepSeek Harness 版本通知设置 · /dsh-admin（私有）
 *
 * 全站操作密码门（AdminGate）→ 配置 SMTP 发件人 + 收件邮箱 + 手动/自动发信 + 查看投递日志。
 * 新版本巡检时由后端自动发信；本页只管配置，不直连外网 SMTP。
 */
import { useCallback, useEffect, useState } from "react";
import { Bell, Check, LogOut, Mail, Plus, Send, Trash2 } from "lucide-react";
import { AdminGate } from "../common/AdminGate";
import { PageHeader, PrivateBadge } from "../common/PageHeader";
import { Empty, ErrorBlock, Loading, errText } from "../common/State";
import { BTN_ICON, BTN_PRIMARY, BTN_SECONDARY, CARD, INPUT, INPUT_SM } from "../common/ui";
import { isUnauthorized } from "../common/http";
import { dshAdminApi, type DshAdminConfig, type DshRecipient } from "./api";

interface DraftRecipient {
  email: string;
  enabled: boolean;
}

function fmtTime(s: string): string {
  if (!s) return "—";
  const d = new Date(s.length === 19 ? `${s.replace(" ", "T")}+08:00` : s);
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
}

function Panel({
  onUnauthorized, logout,
}: {
  onUnauthorized: () => void;
  logout: () => void;
}) {
  const [cfg, setCfg] = useState<DshAdminConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState("");

  // 发件人表单
  const [host, setHost] = useState("smtp.qq.com");
  const [port, setPort] = useState("465");
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [useSsl, setUseSsl] = useState(true);
  const [senderEnabled, setSenderEnabled] = useState(true);
  const [testTo, setTestTo] = useState("");
  const [notifyTo, setNotifyTo] = useState("");

  // 收件人草稿
  const [draft, setDraft] = useState<DraftRecipient[]>([]);
  const [newEmail, setNewEmail] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      const data = await dshAdminApi.config();
      setCfg(data);
      setHost(data.sender.host || data.defaults.host);
      setPort(String(data.sender.port || data.defaults.port));
      setUser(data.sender.user);
      setUseSsl(data.sender.use_ssl);
      setSenderEnabled(data.sender.enabled);
      setDraft(data.recipients.map((r: DshRecipient) => ({ email: r.email, enabled: !!r.enabled })));
    } catch (e) {
      if (isUnauthorized(e)) {
        onUnauthorized();
        return;
      }
      setErr(errText(e));
    } finally {
      setLoading(false);
    }
  }, [onUnauthorized]);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setMsg(null);
    try {
      await fn();
    } catch (e) {
      if (isUnauthorized(e)) {
        onUnauthorized();
        return;
      }
      setMsg({ ok: false, text: errText(e) });
    } finally {
      setBusy("");
    }
  };

  const saveSender = () =>
    run("sender", async () => {
      await dshAdminApi.setSender({
        host: host.trim(),
        port: Number(port),
        user: user.trim(),
        password: password.trim(),
        use_ssl: useSsl,
        enabled: senderEnabled,
      });
      setPassword("");
      setMsg({ ok: true, text: "发件人配置已保存（授权码不会回显）" });
      await load();
    });

  const saveRecipients = () =>
    run("recipients", async () => {
      await dshAdminApi.setRecipients(draft);
      setMsg({ ok: true, text: "收件人列表已保存" });
      await load();
    });

  const sendTest = () =>
    run("test", async () => {
      const res = await dshAdminApi.test(testTo.trim() || undefined);
      setMsg({
        ok: res.ok,
        text: res.ok
          ? `测试邮件已发送：${res.results.map((r) => r.recipient).join("、")}`
          : `发送失败：${res.results.map((r) => r.error || r.recipient).join("；")}`,
      });
      await load();
    });

  const notifyLatest = (to?: string) =>
    run(to ? "notify-one" : "notify-all", async () => {
      const res = await dshAdminApi.notify(to);
      setMsg({
        ok: res.ok,
        text: res.ok
          ? `最新版本 v${res.version} 已发送：${res.results.map((r) => r.recipient).join("、")}`
          : `发送失败：${res.results.map((r) => r.error || r.recipient).join("；")}`,
      });
      await load();
    });

  if (loading && !cfg) return <Loading />;
  if (err && !cfg) return <ErrorBlock message={err} onRetry={load} />;
  if (!cfg) return <Empty text="配置加载失败" />;

  return (
    <div className="pt-8">
      <PageHeader
        title="版本通知设置"
        subtitle="私有功能 · 新版本发布时自动邮件通知"
        icon={Mail}
        iconClass="text-brand-gold"
        size="compact"
        badge={<PrivateBadge />}
        actions={
          <button
            onClick={async () => {
              await logout();
              onUnauthorized();
            }}
            className={`${BTN_SECONDARY} px-3 py-1.5 text-xs`}
          >
            <LogOut size={14} /> 退出
          </button>
        }
      />

      <div
        className={`mt-5 rounded-2xl border px-4 py-3 text-xs font-medium ${
          cfg.mail_enabled
            ? "border-emerald-600/25 bg-emerald-500/10 text-emerald-700"
            : "border-amber-600/25 bg-amber-100 text-amber-800"
        }`}
      >
        {cfg.mail_enabled
          ? "✓ 邮件通知已开启：巡检发现新版本时会自动发信给所有启用的收件人。"
          : "尚未启用：需配置发件人 SMTP、至少一个启用收件人，并开启发件人开关。"}
      </div>

      {msg && (
        <p
          className={`mt-3 rounded-2xl border px-4 py-3 text-xs ${
            msg.ok
              ? "border-emerald-600/25 bg-emerald-500/10 text-emerald-700"
              : "border-rose-400/30 bg-rose-400/10 text-rose-700"
          }`}
        >
          {msg.text}
        </p>
      )}

      {/* 发件人 */}
      <section className={`${CARD} mt-5 p-6`}>
        <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
          <Send size={15} className="text-brand-gold" /> 发件人（QQ 邮箱）
        </h3>
        <p className="mt-1 text-[11px] leading-relaxed text-paper-500">
          QQ 邮箱需先在「设置 → 账户 → POP3/SMTP 服务」开启服务并生成 <b>授权码</b>（不是登录密码）；
          授权码只存服务器 0600 数据库，页面永不回显。
        </p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-paper-700">SMTP 服务器</span>
            <input value={host} onChange={(e) => setHost(e.target.value)} className={INPUT} placeholder="smtp.qq.com" />
          </label>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-paper-700">端口</span>
            <input value={port} onChange={(e) => setPort(e.target.value)} className={INPUT} placeholder="465（SSL）" />
          </label>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-paper-700">发件人邮箱</span>
            <input value={user} onChange={(e) => setUser(e.target.value)} className={INPUT} placeholder="yourname@qq.com" />
          </label>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-paper-700">
              SMTP 授权码{cfg.sender.password_set ? "（已保存，留空则不改）" : ""}
            </span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={INPUT}
              placeholder={cfg.sender.password_set ? "••••••••" : "粘贴 QQ 邮箱授权码"}
              autoComplete="new-password"
            />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-4 text-xs text-paper-700">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={useSsl} onChange={(e) => setUseSsl(e.target.checked)} />
            使用 SSL（465 端口；587 请取消并走 STARTTLS）
          </label>
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={senderEnabled} onChange={(e) => setSenderEnabled(e.target.checked)} />
            启用发件人
          </label>
          <span className="text-paper-500">上次保存：{fmtTime(cfg.sender.updated_at)}</span>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            onClick={saveSender}
            disabled={busy !== ""}
            className={`${BTN_PRIMARY} px-4 py-2 text-xs`}
          >
            <Check size={14} /> {busy === "sender" ? "保存中…" : "保存发件人"}
          </button>
          <input
            value={testTo}
            onChange={(e) => setTestTo(e.target.value)}
            className={`${INPUT_SM} w-56`}
            placeholder="测试收件人（留空发给全部）"
          />
          <button
            onClick={sendTest}
            disabled={busy !== "" || !cfg.sender.password_set}
            className={`${BTN_SECONDARY} px-3 py-1.5 text-xs`}
          >
            <Send size={14} /> {busy === "test" ? "发送中…" : "发送测试邮件"}
          </button>
        </div>
      </section>

      {/* 收件人 */}
      <section className={`${CARD} mt-5 p-6`}>
        <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
          <Mail size={15} className="text-brand-gold" /> 收件邮箱（{draft.length} / 20）
        </h3>
        <div className="mt-4 flex flex-wrap gap-2">
          <input
            value={newEmail}
            onChange={(e) => setNewEmail(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && newEmail.trim()) {
                setDraft((d) => [...d, { email: newEmail.trim(), enabled: true }]);
                setNewEmail("");
              }
            }}
            className={`${INPUT} flex-1 min-w-[220px]`}
            placeholder="输入邮箱后回车或点添加"
          />
          <button
            onClick={() => {
              if (!newEmail.trim()) return;
              setDraft((d) => [...d, { email: newEmail.trim(), enabled: true }]);
              setNewEmail("");
            }}
            className={`${BTN_SECONDARY} px-3 py-2 text-xs`}
          >
            <Plus size={14} /> 添加
          </button>
          <button
            onClick={saveRecipients}
            disabled={busy !== ""}
            className={`${BTN_PRIMARY} px-4 py-2 text-xs`}
          >
            <Check size={14} /> {busy === "recipients" ? "保存中…" : "保存收件人"}
          </button>
        </div>
        <div className="mt-4 space-y-2">
          {draft.length === 0 ? (
            <Empty text="还没有收件人" hint="添加邮箱并保存后，发现新版本会自动发信" />
          ) : (
            draft.map((r, idx) => (
              <div
                key={`${r.email}-${idx}`}
                className="flex items-center gap-3 rounded-2xl border border-paper-100 bg-paper-50 px-4 py-2.5 text-xs"
              >
                <input
                  type="checkbox"
                  checked={r.enabled}
                  onChange={(e) =>
                    setDraft((d) => d.map((x, i) => (i === idx ? { ...x, enabled: e.target.checked } : x)))
                  }
                />
                <span className="flex-1 break-all font-mono text-paper-900">{r.email}</span>
                <button
                  onClick={() => notifyLatest(r.email)}
                  disabled={busy !== "" || !cfg.sender.password_set}
                  title={`单独发送最新版本 v${cfg.latest_version || ""} 给 ${r.email}`}
                  className={`${BTN_SECONDARY} px-2.5 py-1 text-[11px]`}
                >
                  <Send size={12} /> {busy === "notify-one" ? "发送中…" : "单独发送"}
                </button>
                <button
                  title="移除"
                  onClick={() => setDraft((d) => d.filter((_, i) => i !== idx))}
                  className={BTN_ICON}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))
          )}
        </div>
      </section>

      {/* 手动发送最新版本 */}
      <section className={`${CARD} mt-5 p-6`}>
        <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
          <Bell size={15} className="text-brand-gold" /> 手动发送最新版本
        </h3>
        <p className="mt-1 text-[11px] leading-relaxed text-paper-500">
          当前最新版本：<span className="font-mono font-semibold text-paper-800">v{cfg.latest_version || "—"}</span>
          （以巡检缓存为准）。手动发送会立即发信，不受自动通知的去重限制；自动巡检仍按版本去重。
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            onClick={() => notifyLatest()}
            disabled={busy !== "" || !cfg.sender.password_set || !cfg.mail_enabled}
            className={`${BTN_PRIMARY} px-4 py-2 text-xs`}
          >
            <Bell size={14} /> {busy === "notify-all" ? "发送中…" : "发送给全部启用收件人"}
          </button>
          <input
            value={notifyTo}
            onChange={(e) => setNotifyTo(e.target.value)}
            className={`${INPUT_SM} w-56`}
            placeholder="或指定单个邮箱"
          />
          <button
            onClick={() => notifyLatest(notifyTo.trim())}
            disabled={busy !== "" || !cfg.sender.password_set || !notifyTo.trim()}
            className={`${BTN_SECONDARY} px-3 py-1.5 text-xs`}
          >
            <Send size={14} /> {busy === "notify-one" ? "发送中…" : "发给该邮箱"}
          </button>
        </div>
      </section>

      {/* 投递日志 */}
      <section className={`${CARD} mt-5 p-6`}>
        <h3 className="text-sm font-bold text-paper-900">最近发送记录</h3>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-paper-200 text-paper-500">
              <tr>
                <th className="py-2 pr-3 font-medium">时间</th>
                <th className="py-2 pr-3 font-medium">类型</th>
                <th className="py-2 pr-3 font-medium">收件人</th>
                <th className="py-2 pr-3 font-medium">版本</th>
                <th className="py-2 font-medium">结果</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-paper-100 text-paper-800">
              {cfg.logs.map((l) => (
                <tr key={l.id}>
                  <td className="py-2 pr-3 tabular-nums">{fmtTime(l.sent_at)}</td>
                  <td className="py-2 pr-3">
                    {l.kind === "test" ? "测试" : l.kind === "manual" ? "手动发送" : "新版通知"}
                  </td>
                  <td className="py-2 pr-3 font-mono">{l.recipient}</td>
                  <td className="py-2 pr-3 font-mono">{l.version}</td>
                  <td className={`py-2 ${l.status === "ok" ? "text-emerald-700" : "text-rose-600"}`}>
                    {l.status === "ok" ? "成功" : `失败：${l.error || "未知错误"}`}
                  </td>
                </tr>
              ))}
              {cfg.logs.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-4 text-center text-paper-500">暂无发送记录</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

export default function DshAdmin() {
  return (
    <AdminGate
      title="版本通知设置"
      subtitle="私有功能 · 配置发件人与收件邮箱"
      desc="DeepSeek Harness 发现新版本时，自动给配置的邮箱发送通知。"
      probe={dshAdminApi.session}
      login={dshAdminApi.auth}
      logout={dshAdminApi.logout}
      accent="gold"
    >
      {({ onUnauthorized, logout }) => (
        <Panel onUnauthorized={onUnauthorized} logout={logout} />
      )}
    </AdminGate>
  );
}
