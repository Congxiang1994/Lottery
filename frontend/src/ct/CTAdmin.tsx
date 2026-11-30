import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  CalendarDays,
  ChevronDown,
  FileText,
  ImagePlus,
  Link2,
  Maximize2,
  Pencil,
  Plus,
  ScanLine,
  Trash2,
  Upload,
  X,
} from "lucide-react";

import { AdminGate } from "../common/AdminGate";
import { AppModal, ConfirmDialog } from "../common/AppModal";
import { ExitPresence } from "../common/Modal";
import { PageHeader, PrivateBadge } from "../common/PageHeader";
import { Empty, ErrorBlock, errText, Loading } from "../common/State";
import { INPUT, BTN_PRIMARY, BTN_SECONDARY, INPUT_SM } from "../common/ui";
import { isUnauthorized } from "../common/http";
import { useModalHistory } from "../common/useModalHistory";
import { ctAdminApi, type CtExam, type CtPhoto } from "./api";
import { Lightbox, type LightboxImage } from "./Lightbox";
import { groupByYear, isTimeOrdered, sortByTime } from "./logic";

/**
 * CT 检查记录管理页 /ct-admin（私有）
 *
 * 密码门用**全站操作密码**（与 /ct 的分享口令分开）——医生拿到分享口令
 * 只能看，改不了记录。管理页负责：
 * - 检查记录增删改查、上移/下移排序、按时间一键重排
 * - 每次检查的照片上传（**支持多选批量**，上传完只更新那一张卡片，不整页重载）/ 删除
 * - 照片点击预览（2026-11-29 加）：复用 /ct 的 ``Lightbox``，双指缩放 / 双击放大 /
 *   点空白关闭 / 返回键只关预览；管理页要看清原图才能判断「这张是不是传错了」。
 *
 * 数据落 ``ct_exam`` / ``ct_photo`` 表，照片文件在服务器
 * ``/data/lottery/ct_photos/``，重部署不丢。
 *
 * 排版（2026-11-29 改）
 * --------------------
 * 报告多了以后「一屏一张大卡片」既长又不直观：改成**按年份分组的折叠列表**，
 * 一行一次检查（第几次 / 日期 / 项目 / 照片数 / 操作），点开才展开详情与照片。
 * 桌面端行内信息横向排列，手机端自动换行；照片缩略图用固定比例的方阵，
 * 不再把 400px 高的原图铺满列表。
 *
 * 新增插位（2026-11-29 改）
 * ------------------------
 * 后端 ``create_exam`` 已按 ``exam_time`` 决定插入位置；前端新增成功后
 * **滚动到这条记录并闪一下**，不再让人自己去列表底部找。
 */

type FormState = {
  exam_time: string;
  project: string;
  link_label: string;
  link_url: string;
  link_text: string;
  note: string;
};

/** 与后端 ``PHOTO_MIME_EXT`` 对齐（只用于给出更早的本地提示，最终以后端为准） */
const PHOTO_ACCEPT = "image/jpeg,image/png,image/webp,image/gif";
const PHOTO_MIME_OK = new Set(["image/jpeg", "image/png", "image/webp", "image/gif"]);
/** 与后端 ``MAX_PHOTO_BYTES`` 一致，上传前先拦，省一次无效往返 */
const MAX_PHOTO_BYTES = 10 * 1024 * 1024;

type UploadProgress = { total: number; done: number; failed: string[] };

export default function CTAdmin() {
  return (
    <AdminGate
      title="健康管理"
      subtitle="私有功能 · 全站操作密码"
      desc="维护检查记录与报告照片；分享页 /ct 的分享口令与此独立。"
      probe={() => ctAdminApi.session()}
      login={(pwd) => ctAdminApi.auth(pwd)}
      logout={() => ctAdminApi.logout()}
      accent="sky"
    >
      {({ onUnauthorized }) => <AdminPanel onUnauthorized={onUnauthorized} />}
    </AdminGate>
  );
}

function AdminPanel({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [exams, setExams] = useState<CtExam[]>([]);
  const [stats, setStats] = useState<{ exams: number; photos: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<CtExam | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [confirmDel, setConfirmDel] = useState<CtExam | null>(null);
  const [confirmSort, setConfirmSort] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<Record<number, UploadProgress>>({});
  const [notice, setNotice] = useState<string | null>(null);
  /** 展开的那次检查（同一时间只展开一条，避免又变成一屏大卡片） */
  const [expanded, setExpanded] = useState<number | null>(null);
  /** 新增成功后高亮的记录 id（2.5s 后自动消失） */
  const [highlight, setHighlight] = useState<number | null>(null);
  /** 筛选：关键字 + 年份（报告多了以后靠它快速定位） */
  const [q, setQ] = useState("");
  const [year, setYear] = useState("all");
  const rowRefs = useRef<Record<number, HTMLDivElement | null>>({});

  /* ---------------- 照片预览（与 /ct 检查结果同一套灯箱） ---------------- */

  /** 正在预览的照片；null = 关闭。管理页也要能看清原图才好判断「这张是不是传错了」。 */
  const [preview, setPreview] = useState<LightboxImage | null>(null);

  const closeLightbox = useCallback(() => setPreview(null), []);
  const lightHistory = useModalHistory("ctAdminLightbox", closeLightbox);

  const closeImage = useCallback(() => {
    setPreview(null);
    lightHistory.pop();
  }, [lightHistory]);

  const openPhoto = useCallback(
    (photo: CtPhoto) => {
      setPreview({ url: photo.url });
      lightHistory.push();
    },
    [lightHistory],
  );

  /** 静默刷新（不置 loading，不清空当前列表 → 页面不闪、滚动位置不变） */
  const load = useCallback(
    (opts: { keepExpanded?: boolean; silent?: boolean } = {}) => {
      if (!opts.silent) {
        setLoading(true);
        setErr(null);
      }
      return Promise.all([ctAdminApi.exams(), ctAdminApi.stats()])
        .then(([items, s]) => {
          setExams(items);
          setStats(s);
          setExpanded((cur) => {
            if (opts.keepExpanded && cur !== null && items.some((e) => e.id === cur)) return cur;
            // 默认展开最近一次（时间升序 → 最后一条最新）
            return items.length ? items[items.length - 1].id : null;
          });
        })
        .catch((e) => {
          if (isUnauthorized(e)) {
            onUnauthorized();
            return;
          }
          setErr(errText(e));
        })
        .finally(() => {
          if (!opts.silent) setLoading(false);
        });
    },
    [onUnauthorized],
  );

  useEffect(() => {
    load();
  }, [load]);

  const flash = useCallback((msg: string) => {
    setNotice(msg);
    window.setTimeout(() => setNotice(null), 2600);
  }, []);

  const withBusy = async (fn: () => Promise<unknown>, okMsg?: string) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      if (okMsg) flash(okMsg);
      load({ keepExpanded: true, silent: true });
    } catch (e) {
      if (isUnauthorized(e)) return onUnauthorized();
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };
  const openEdit = (e: CtExam) => {
    setEditing(e);
    setFormOpen(true);
  };

  const doDelete = () => {
    if (!confirmDel) return;
    const id = confirmDel.id;
    setConfirmDel(null);
    void withBusy(() => ctAdminApi.deleteExam(id), "已删除检查记录");
  };

  /** 上移/下移：只在「未筛选」时可点，否则列表顺序与真实 sort_order 对不上 */
  const move = (index: number, delta: number) => {
    const next = index + delta;
    if (next < 0 || next >= exams.length) return;
    const ids = exams.map((e) => e.id);
    [ids[index], ids[next]] = [ids[next], ids[index]];
    void withBusy(() => ctAdminApi.reorder(ids));
  };

  const resortByTime = () => {
    setConfirmSort(false);
    const ids = sortByTime(exams).map((e) => e.id);
    void withBusy(() => ctAdminApi.reorder(ids), "已按检查时间重排");
  };

  /**
   * 批量上传：一次选多张，**逐张顺序上传**（顺序 = 选图顺序，照片 sort_order 才不会乱），
   * 每成功一张就把它追加到本地 state —— 不调 load()，页面不重载、滚动位置不跳。
   */
  const uploadMany = async (examId: number, files: FileList | File[]) => {
    const list = Array.from(files).filter((f) => f.size > 0);
    if (!list.length) return;

    const failed: string[] = [];
    const queue: File[] = [];
    for (const f of list) {
      // 类型/体积先本地拦一道，错误信息比后端 415/413 更具体
      if (f.type && !PHOTO_MIME_OK.has(f.type)) {
        failed.push(`${f.name}：不支持的格式（仅 JPG / PNG / WebP / GIF）`);
      } else if (f.size > MAX_PHOTO_BYTES) {
        failed.push(`${f.name}：${(f.size / 1024 / 1024).toFixed(1)} MB，超过 10 MB 上限`);
      } else {
        queue.push(f);
      }
    }
    if (!queue.length) {
      setProgress((p) => ({ ...p, [examId]: { total: list.length, done: 0, failed } }));
      return;
    }

    // processed 已经包含「本地校验就没过」的那几张，进度条才与总张数对得上
    let processed = list.length - queue.length;
    const setPhase = (failedNow: string[]) =>
      setProgress((p) => ({
        ...p,
        [examId]: { total: list.length, done: processed, failed: [...failedNow] },
      }));
    setPhase(failed);
    let okCount = 0;
    for (const f of queue) {
      try {
        const photo = await ctAdminApi.uploadPhoto(examId, f, "");
        okCount += 1;
        setExams((prev) =>
          prev.map((e) =>
            e.id === examId ? { ...e, photos: [...e.photos, photo] } : e,
          ),
        );
        setStats((s) => (s ? { ...s, photos: s.photos + 1 } : s));
      } catch (e) {
        if (isUnauthorized(e)) {
          setProgress((p) => {
            const next = { ...p };
            delete next[examId];
            return next;
          });
          return onUnauthorized();
        }
        failed.push(`${f.name}：${errText(e)}`);
      }
      processed += 1;
      setPhase(failed);
    }
    flash(
      failed.length
        ? `已上传 ${okCount} 张，${failed.length} 张失败`
        : `已上传 ${okCount} 张照片`,
    );
    // 全成功就不留进度条；有失败则保留失败明细，等用户看完手动关掉
    if (!failed.length) {
      setProgress((p) => {
        const next = { ...p };
        delete next[examId];
        return next;
      });
    }
  };

  const dismissProgress = (examId: number) => {
    setProgress((p) => {
      const next = { ...p };
      delete next[examId];
      return next;
    });
  };

  /** 删照片同样只改本地 state（不再整页重载） */
  const doDeletePhoto = async (examId: number, photoId: number) => {
    setErr(null);
    try {
      await ctAdminApi.deletePhoto(photoId);
      setExams((prev) =>
        prev.map((e) =>
          e.id === examId ? { ...e, photos: e.photos.filter((p) => p.id !== photoId) } : e,
        ),
      );
      setStats((s) => (s ? { ...s, photos: Math.max(0, s.photos - 1) } : s));
      flash("照片已删除");
    } catch (e) {
      if (isUnauthorized(e)) return onUnauthorized();
      setErr(errText(e));
    }
  };

  /* ---------------- 筛选 / 分组 ---------------- */

  const years = useMemo(() => {
    const set = new Set<string>();
    exams.forEach((e) => {
      const m = (e.exam_time || "").match(/^(\d{4})/);
      if (m) set.add(m[1]);
    });
    return Array.from(set).sort((a, b) => Number(b) - Number(a));
  }, [exams]);

  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase();
    return exams.filter((e) => {
      const y = (e.exam_time || "").match(/^(\d{4})/)?.[1] || "";
      if (year !== "all" && y !== year) return false;
      if (!kw) return true;
      return [e.exam_time, e.project, e.note, e.link_label, e.link_text]
        .join(" ")
        .toLowerCase()
        .includes(kw);
    });
  }, [exams, q, year]);

  const groups = useMemo(() => groupByYear(filtered), [filtered]);
  const filtering = q.trim() !== "" || year !== "all";
  const ordered = useMemo(() => isTimeOrdered(exams), [exams]);

  /** 新增后：滚动到新记录 + 高亮。
      ⚠️ 依赖里必须带 exams.length：新增后先 setState 再 load()，第一轮渲染时
      新行还没进 DOM（rowRefs 拿不到），只监听 highlight 会滚不到任何地方。 */
  const [scrolledFor, setScrolledFor] = useState<number | null>(null);
  useEffect(() => {
    if (highlight === null) return;
    const node = rowRefs.current[highlight];
    if (node && scrolledFor !== highlight) {
      setScrolledFor(highlight);
      window.requestAnimationFrame(() => {
        const top = node.getBoundingClientRect().top + window.scrollY - 120;
        window.scrollTo({ top, behavior: "smooth" });
      });
    }
    const t = window.setTimeout(() => {
      setHighlight(null);
      setScrolledFor(null);
    }, 2600);
    return () => window.clearTimeout(t);
  }, [highlight, exams.length, scrolledFor]);

  return (
    <div className="pt-8">
      <PageHeader
        title="健康管理"
        subtitle="维护检查信息与报告照片 · 分享页 /ct 实时读取"
        icon={ScanLine}
        iconClass="text-brand-blue"
        badge={<PrivateBadge />}
        size="compact"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {exams.length > 0 && !ordered && (
              <button
                type="button"
                onClick={() => setConfirmSort(true)}
                disabled={busy}
                title="按检查时间升序重排（会覆盖手动调整的顺序）"
                className={`${BTN_SECONDARY} px-3 py-2 text-xs`}
              >
                <CalendarDays size={14} /> 按时间重排
              </button>
            )}
            <button type="button" onClick={openCreate} className={`${BTN_PRIMARY} px-3 py-2 text-xs`}>
              <Plus size={14} /> 新增检查
            </button>
          </div>
        }
      />

      <div className="mt-6 space-y-4">
        {stats && (
          <div className="glass flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-2xl px-4 py-3 text-xs text-paper-700 shadow-card">
            <span className="font-semibold text-paper-900">{stats.exams} 次检查</span>
            <span>{stats.photos} 张照片</span>
            <span className="text-paper-500">照片存于服务器目录，重部署不丢</span>
          </div>
        )}

        {notice && (
          <div className="rounded-xl border border-emerald-600/25 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
            {notice}
          </div>
        )}
        {err && <ErrorBlock message={err} onRetry={() => load({ keepExpanded: true })} />}
        {loading && <Loading label="正在加载检查记录…" className="py-16" />}

        {!loading && !err && !exams.length && (
          <div className="glass rounded-3xl shadow-card">
            <Empty text="还没有检查记录" hint="点右上角「新增检查」添加第一次。" />
          </div>
        )}

        {/* 筛选条：报告多了靠它定位；桌面一行、手机两行 */}
        {!loading && !err && exams.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <input
              className={`${INPUT_SM} min-w-0 flex-1 sm:max-w-xs`}
              value={q}
              onChange={(ev) => setQ(ev.target.value)}
              placeholder="搜索项目 / 日期 / 备注"
              aria-label="搜索检查记录"
            />
            <select
              className={`${INPUT_SM} cursor-pointer`}
              value={year}
              onChange={(ev) => setYear(ev.target.value)}
              aria-label="按年份筛选"
            >
              <option value="all">全部年份</option>
              {years.map((y) => (
                <option key={y} value={y}>{y} 年</option>
              ))}
            </select>
            {filtering && (
              <span className="text-[11px] text-paper-500">
                筛出 {filtered.length} / {exams.length} 次
                <button
                  type="button"
                  onClick={() => { setQ(""); setYear("all"); }}
                  className="ml-1.5 text-brand-blue underline decoration-brand-blue/40 underline-offset-2"
                >
                  清除
                </button>
              </span>
            )}
          </div>
        )}

        {!loading && !err && exams.length > 0 && !filtered.length && (
          <div className="glass rounded-3xl shadow-card">
            <Empty text="没有符合条件的检查" hint="换个关键字或年份试试。" />
          </div>
        )}

        {/* 按年份分组的折叠列表 */}
        {!loading && !err && groups.map((g) => (
          <section key={g.year} className="space-y-2">
            <div className="flex items-center gap-2 px-1 pt-1">
              <span className="text-xs font-bold tabular-nums text-paper-700">{g.year}</span>
              <span className="text-[11px] text-paper-500">{g.items.length} 次</span>
              <span className="h-px flex-1 bg-paper-200" />
            </div>

            {g.items.map((e) => {
              const i = exams.indexOf(e);
              const open = expanded === e.id;
              const p = progress[e.id];
              const uploading = !!p && p.done < p.total;
              return (
                <div
                  key={e.id}
                  ref={(el) => { rowRefs.current[e.id] = el; }}
                  className={`glass scroll-mt-28 overflow-hidden rounded-2xl shadow-card transition ${
                    highlight === e.id ? "ring-2 ring-brand-blue/50" : ""
                  }`}
                >
                  {/* 行头：手机两行（标题行 / 日期+操作行），桌面一行铺开 */}
                  <div className="px-3 py-2.5 sm:flex sm:flex-wrap sm:items-center sm:gap-x-3 sm:px-4 sm:py-2.5">
                    <button
                      type="button"
                      onClick={() => setExpanded(open ? null : e.id)}
                      aria-expanded={open}
                      /* ⚠️ no-shrink 是必须的：全局 `button:active{scale:.97}` 以中心缩放，
                         898px 宽的行按下后右边界内缩约 13px，贴在右边缘的展开箭头会落到
                         按钮外 → mouseup 在父 div、click 不触发（「点箭头没反应」的真因）。
                         见 index.css 的 .no-shrink 注释。 */
                      className="no-shrink flex w-full min-w-0 items-center gap-2.5 rounded-xl text-left transition-colors hover:bg-paper-100/60 sm:w-auto sm:flex-1"
                    >
                      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-brand-blue/12 text-[11px] font-bold tabular-nums text-brand-blue">
                        {i + 1}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-semibold text-paper-900">
                          {e.project || "（未填项目）"}
                        </span>
                        <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 sm:hidden">
                          {e.link_url && (
                            <span className="inline-flex items-center gap-0.5 rounded bg-paper-100 px-1 text-[10px] text-paper-600">
                              <Link2 size={9} /> 影像
                            </span>
                          )}
                          {p && <UploadBadge p={p} uploading={uploading} />}
                          <span className="whitespace-nowrap text-[11px] tabular-nums text-paper-600">
                            {e.exam_time || "未填时间"}
                          </span>
                        </span>
                      </span>
                      {/* 右对齐块：**日期放最后**，徽章挂在日期左边。
                          这样有没有「影像」徽章、有没有上传进度，日期的右边缘都不动 ——
                          整列日期竖向对齐（原来徽章在日期右侧，有徽章的行日期会左移）。 */}
                      <span className="hidden shrink-0 items-center gap-x-2 sm:flex">
                        {e.link_url && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-paper-100 px-1 text-[10px] text-paper-600">
                            <Link2 size={9} /> 影像
                          </span>
                        )}
                        {p && <UploadBadge p={p} uploading={uploading} />}
                        <span className="whitespace-nowrap text-xs font-medium tabular-nums text-paper-700">
                          {e.exam_time || "未填时间"}
                        </span>
                      </span>
                      <ChevronDown
                        size={15}
                        className={`shrink-0 text-paper-500 transition ${open ? "rotate-180" : ""}`}
                      />
                    </button>

                    <div className="mt-1.5 flex items-center justify-between gap-2 sm:mt-0 sm:shrink-0 sm:justify-end">
                      <span className="rounded-full bg-paper-100 px-2 py-0.5 text-[10px] tabular-nums text-paper-600">
                        {e.photos.length} 张
                      </span>
                      <div className="flex shrink-0 items-center gap-1">
                        <button
                          type="button"
                          title={filtering ? "筛选状态下不能调序" : "上移"}
                          aria-label="上移"
                          disabled={busy || filtering || i === 0}
                          onClick={() => move(i, -1)}
                          className="press grid h-7 w-7 place-items-center rounded-lg border border-paper-200 text-paper-700 transition hover:bg-paper-100 disabled:opacity-30"
                        >
                          <ArrowUp size={13} />
                        </button>
                        <button
                          type="button"
                          title={filtering ? "筛选状态下不能调序" : "下移"}
                          aria-label="下移"
                          disabled={busy || filtering || i === exams.length - 1}
                          onClick={() => move(i, 1)}
                          className="press grid h-7 w-7 place-items-center rounded-lg border border-paper-200 text-paper-700 transition hover:bg-paper-100 disabled:opacity-30"
                        >
                          <ArrowDown size={13} />
                        </button>
                        <button
                          type="button"
                          title="编辑"
                          aria-label="编辑"
                          disabled={busy}
                          onClick={() => openEdit(e)}
                          className="press grid h-7 w-7 place-items-center rounded-lg border border-paper-200 text-paper-700 transition hover:bg-paper-100 disabled:opacity-30"
                        >
                          <Pencil size={13} />
                        </button>
                        <button
                          type="button"
                          title="删除"
                          aria-label="删除"
                          disabled={busy}
                          onClick={() => setConfirmDel(e)}
                          className="press grid h-7 w-7 place-items-center rounded-lg border border-paper-200 text-rose-600 transition hover:bg-rose-50 disabled:opacity-30"
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </div>
                  </div>

                  {/* 展开区：详情 + 照片 + 上传 */}
                  {open && (
                    <div className="border-t border-paper-100 px-3 pb-3 pt-3 sm:px-4">
                      <dl className="grid gap-x-6 gap-y-1.5 text-xs sm:grid-cols-2">
                        <div className="flex gap-2">
                          <dt className="w-16 shrink-0 text-paper-500">检查项目</dt>
                          <dd className="min-w-0 break-words text-paper-800">{e.project || "未填"}</dd>
                        </div>
                        <div className="flex gap-2">
                          <dt className="w-16 shrink-0 text-paper-500">检查时间</dt>
                          <dd className="min-w-0 break-words tabular-nums text-paper-800">{e.exam_time || "未填"}</dd>
                        </div>
                        <div className="flex gap-2 sm:col-span-2">
                          <dt className="w-16 shrink-0 text-paper-500">影像链接</dt>
                          <dd className="min-w-0 flex-1 break-all text-paper-800">
                            {e.link_url ? (
                              <a
                                href={e.link_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="text-brand-blue underline decoration-brand-blue/40 underline-offset-2"
                              >
                                {e.link_label || e.link_url}
                              </a>
                            ) : (
                              e.link_label || "无"
                            )}
                            {e.link_text && <span className="ml-2 text-paper-500">{e.link_text}</span>}
                          </dd>
                        </div>
                        {e.note && (
                          <div className="flex gap-2 sm:col-span-2">
                            <dt className="w-16 shrink-0 text-paper-500">备注</dt>
                            <dd className="min-w-0 flex-1 whitespace-pre-wrap break-words text-paper-800">{e.note}</dd>
                          </div>
                        )}
                      </dl>

                      <div className="mt-3 border-t border-paper-100 pt-3">
                        <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs font-medium text-paper-600">
                          <ImagePlus size={13} />
                          报告照片
                          <span className="text-paper-500">· {e.photos.length} 张</span>
                        </div>

                        {e.photos.length > 0 && (
                          <div className="mb-3 grid grid-cols-3 gap-2 sm:grid-cols-4 xl:grid-cols-6">
                            {e.photos.map((ph, pi) => (
                              <div
                                key={ph.id}
                                className="group relative overflow-hidden rounded-lg border border-paper-200 bg-white"
                              >
                                {/* 点图看大图，和 /ct 检查结果的手感一致（同一个 Lightbox） */}
                                <button
                                  type="button"
                                  onClick={() => openPhoto(ph)}
                                  title={ph.caption || "点击放大"}
                                  aria-label={`查看第 ${pi + 1} 张报告照片`}
                                  className="press block w-full"
                                >
                                  <img
                                    src={ph.url}
                                    alt={ph.caption || "报告照片"}
                                    loading="lazy"
                                    className="block aspect-[3/4] w-full object-cover transition group-hover:opacity-90"
                                  />
                                  {/* 放大角标常显（与 /ct 检查结果同位置，都是右上角）：
                                      手机没有 hover，只靠 hover 提示等于没提示。 */}
                                  <span className="pointer-events-none absolute right-1 top-1 grid h-5 w-5 place-items-center rounded-md bg-black/50 text-white">
                                    <Maximize2 size={11} />
                                  </span>
                                </button>
                                {/* ⚠️ 删除按钮必须是预览按钮的**兄弟**，不能嵌在里面
                                   （button 套 button 是非法 HTML，会触发浏览器纠正 DOM）。
                                   z-10 + stopPropagation 保证点它不会顺带打开预览。 */}
                                <button
                                  type="button"
                                  title="删除照片"
                                  aria-label={`删除第 ${pi + 1} 张照片`}
                                  disabled={busy}
                                  onClick={(ev) => {
                                    ev.stopPropagation();
                                    void doDeletePhoto(e.id, ph.id);
                                  }}
                                  className="press absolute bottom-1 right-1 z-10 grid h-5 w-5 place-items-center rounded-full bg-black/55 text-white transition focus:opacity-100 disabled:opacity-30 sm:opacity-0 sm:group-hover:opacity-100"
                                >
                                  <Trash2 size={11} />
                                </button>
                              </div>
                            ))}
                          </div>
                        )}

                        {p && p.failed.length > 0 && (
                          <div className="mb-2 rounded-lg border border-amber-600/25 bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
                            <div className="flex items-start justify-between gap-2">
                              <ul className="min-w-0 flex-1 space-y-0.5">
                                {p.failed.map((msg) => (
                                  <li key={msg} className="break-all">· {msg}</li>
                                ))}
                              </ul>
                              <button
                                type="button"
                                onClick={() => dismissProgress(e.id)}
                                aria-label="关闭上传错误提示"
                                className="press shrink-0"
                              >
                                <X size={12} />
                              </button>
                            </div>
                          </div>
                        )}

                        <label
                          className={`${BTN_SECONDARY} inline-flex cursor-pointer px-3 py-2 text-xs ${
                            uploading ? "pointer-events-none opacity-60" : ""
                          }`}
                        >
                          {uploading ? <Upload size={14} className="animate-spin" /> : <Plus size={14} />}
                          {uploading ? `上传中 ${p.done}/${p.total}` : "添加照片"}
                          <input
                            type="file"
                            accept={PHOTO_ACCEPT}
                            multiple
                            className="hidden"
                            disabled={busy || uploading}
                            onChange={(ev) => {
                              const files = ev.target.files;
                              if (files?.length) void uploadMany(e.id, files);
                              // 必须清空，否则连续选同一批文件不会触发 onChange
                              ev.target.value = "";
                            }}
                          />
                        </label>
                        <span className="ml-2 text-[11px] text-paper-500">
                          可多选，单张 ≤ 10 MB
                        </span>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </section>
        ))}
      </div>

      {/* 新增 / 编辑表单 */}
      <ExitPresence open={formOpen}>
        {formOpen && (
          <ExamForm
            editing={editing}
            busy={busy}
            onClose={() => setFormOpen(false)}
            onSave={async (data) => {
              setBusy(true);
              setErr(null);
              try {
                if (editing) {
                  await ctAdminApi.updateExam(editing.id, data);
                  flash("已保存修改");
                  setFormOpen(false);
                  load({ keepExpanded: true, silent: true });
                } else {
                  const created = await ctAdminApi.createExam(data);
                  flash("已新增检查");
                  setFormOpen(false);
                  // 新增后展开并高亮它（后端按时间插位，位置可能不在末尾）
                  if (created?.id) {
                    setExpanded(created.id);
                    setHighlight(created.id);
                  }
                  load({ keepExpanded: true, silent: true });
                }
              } catch (e) {
                if (isUnauthorized(e)) return onUnauthorized();
                setErr(errText(e));
              } finally {
                setBusy(false);
              }
            }}
          />
        )}
      </ExitPresence>

      <ExitPresence open={confirmDel !== null}>
        {confirmDel !== null && (
          <ConfirmDialog
            title="删除检查记录"
            message={`确定删除「${confirmDel.project || confirmDel.exam_time || "这次检查"}」吗？该次检查下的照片会一并删除，不可恢复。`}
            onCancel={() => setConfirmDel(null)}
            onConfirm={doDelete}
            busy={busy}
          />
        )}
      </ExitPresence>

      <ExitPresence open={preview !== null}>
        {preview !== null && <Lightbox image={preview} onClose={closeImage} />}
      </ExitPresence>

      <ExitPresence open={confirmSort}>
        {confirmSort && (
          <ConfirmDialog
            title="按检查时间重排"
            message="将按「检查时间」从早到晚重新排列全部记录，手动上下调整过的顺序会被覆盖。"
            confirmText="重排"
            danger={false}
            onCancel={() => setConfirmSort(false)}
            onConfirm={resortByTime}
            busy={busy}
          />
        )}
      </ExitPresence>
    </div>
  );
}

/** 上传进度小徽章（行头里 PC / 手机两处复用同一段样式） */
function UploadBadge({ p, uploading }: { p: UploadProgress; uploading: boolean }) {
  return (
    <span
      className={`rounded px-1 text-[10px] font-medium ${
        p.failed.length ? "bg-amber-100 text-amber-800" : "bg-brand-blue/12 text-brand-blue"
      }`}
    >
      {uploading ? `上传中 ${p.done}/${p.total}` : `完成 ${p.done}/${p.total}`}
    </span>
  );
}

/** 新增/编辑表单（字段与后端 ct_exam 一一对应） */
function ExamForm({
  editing,
  busy,
  onClose,
  onSave,
}: {
  editing: CtExam | null;
  busy: boolean;
  onClose: () => void;
  onSave: (data: FormState) => Promise<void>;
}) {
  const [form, setForm] = useState<FormState>(() => ({
    exam_time: editing?.exam_time || "",
    project: editing?.project || "",
    link_label: editing?.link_label || "",
    link_url: editing?.link_url || "",
    link_text: editing?.link_text || "",
    note: editing?.note || "",
  }));

  const set = (k: keyof FormState) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  return (
    <AppModal
      onClose={onClose}
      title={<><FileText size={16} className="text-brand-blue" /> {editing ? "编辑检查记录" : "新增检查记录"}</>}
      description={
        editing
          ? "修改检查信息；照片在列表里展开该记录后上传。"
          : "保存后会按「检查时间」自动插到对应位置；照片保存后再上传。"
      }
      size="md"
      dismissable={!busy}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className={`${BTN_SECONDARY} px-4 py-2 text-sm`}>
            取消
          </button>
          <button
            type="button"
            disabled={busy || (!form.exam_time.trim() && !form.project.trim())}
            onClick={() => void onSave(form)}
            className={`${BTN_PRIMARY} px-4 py-2 text-sm`}
          >
            {busy ? "保存中…" : "保存"}
          </button>
        </div>
      }
    >
      <div className="space-y-3 px-5 py-4">
        <Field label="检查时间" hint="如 2026-11-10 18:56:38（决定排在第几位）">
          <input className={INPUT} value={form.exam_time} onChange={set("exam_time")} placeholder="2026-11-10 18:56:38" />
        </Field>
        <Field label="检查项目">
          <input className={INPUT} value={form.project} onChange={set("project")} placeholder="CT胸部（内科）" />
        </Field>
        <Field label="影像链接显示文字">
          <input className={INPUT} value={form.link_label} onChange={set("link_label")} placeholder="2026-11-10 影像报告" />
        </Field>
        <Field label="影像链接 URL" hint="https://… 打开报告/影像的链接">
          <input className={INPUT} value={form.link_url} onChange={set("link_url")} placeholder="https://…" />
        </Field>
        <Field label="影像链接备注" hint="如「手机号后4位：1234」，没有链接时也可单独填">
          <input className={INPUT} value={form.link_text} onChange={set("link_text")} placeholder="选填" />
        </Field>
        <Field label="备注">
          <textarea className={`${INPUT} min-h-[72px] resize-y`} value={form.note} onChange={set("note")} placeholder="选填" />
        </Field>
      </div>
    </AppModal>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-paper-700">
        {label}
        {hint && <span className="ml-1.5 font-normal text-paper-500">{hint}</span>}
      </span>
      {children}
    </label>
  );
}
