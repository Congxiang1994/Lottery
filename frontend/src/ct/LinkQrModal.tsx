/**
 * 影像链接二维码（分享页 /ct 用）。
 *
 * 场景：检查报告常带影像平台链接（江苏健康通 / 瑞慈 ftimage），链接里往往是
 * 一长串 token 或短链。医生在自己电脑上打开不方便，**手机扫一扫直接在手机上
 * 打开**才是更顺的路径 —— 所以链接旁边给一个二维码按钮，点开就能扫。
 *
 * 设计约束
 * --------
 * - 码面恒为白底黑码（`qrImage.ts` 统一固定），夜间模式也不反色；
 * - 弹窗里同时保留「点链接直接跳转」和「复制链接」两条路，扫码只是第三条；
 * - 二维码生成是异步的（超容量会 reject），用一个 state 表达 生成中 / 失败，
 *   不要等 promise 静默失败后留一片空白。
 */
import { useEffect, useState } from "react";
import { ExternalLink, Maximize2, QrCode } from "lucide-react";

import { AppModal } from "../common/AppModal";
import { qrDataUrl } from "../common/qrImage";

export interface LinkQrModalProps {
  /** 打开二维码的目标 URL（调用方已保证是 http(s) 绝对地址） */
  url: string;
  /** 链接显示文字 */
  label: string;
  /** 附加提示（如「手机号后4位：1234」） —— 扫码后可能还要用到它 */
  hint?: string;
  onClose: () => void;
}

export function LinkQrModal({ url, label, hint, onClose }: LinkQrModalProps) {
  const [img, setImg] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    setImg("");
    setErr("");
    qrDataUrl(url, { size: 640, level: "M" })
      .then((data) => {
        if (alive) setImg(data);
      })
      .catch(() => {
        if (alive) setErr("链接太长，生成不了二维码，请改用「打开链接」或复制链接");
      });
    return () => {
      alive = false;
    };
  }, [url]);

  return (
    <AppModal
      onClose={onClose}
      size="sm"
      title={
        <>
          <QrCode size={16} className="text-brand-blue" /> 扫码在手机上打开
        </>
      }
      description={label}
    >
      <div className="space-y-3 px-5 pb-5 pt-1">
        <div className="grid place-items-center rounded-2xl border border-paper-200 bg-white p-3">
          {img ? (
            <img
              src={img}
              width={260}
              height={260}
              alt="影像链接二维码"
              className="block h-[260px] w-[260px] [image-rendering:pixelated]"
            />
          ) : (
            <div className="grid h-[260px] w-[260px] place-items-center px-6 text-center text-xs leading-relaxed text-paper-500">
              {err ? <span className="text-rose-600">{err}</span> : "正在生成二维码…"}
            </div>
          )}
        </div>

        {hint && (
          <p className="rounded-xl bg-amber-50 px-3 py-2 text-[11px] leading-relaxed text-amber-800">
            {hint}
          </p>
        )}

        <p className="text-center text-[11px] leading-relaxed text-paper-500">
          手机相机或微信「扫一扫」直接打开；电脑端也可直接点下面的链接
        </p>

        <div className="flex items-center gap-2">
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className="press inline-flex min-w-0 flex-1 items-center justify-center gap-1.5 rounded-xl border border-brand-blue/35 bg-brand-blue/10 px-3 py-2 text-xs font-semibold text-brand-blue transition hover:border-brand-blue/60 hover:bg-brand-blue/20"
          >
            <ExternalLink size={13} className="shrink-0" />
            <span className="truncate">打开影像链接</span>
          </a>
        </div>

        <p className="break-all text-center font-mono text-[10px] leading-relaxed text-paper-500">{url}</p>
      </div>
    </AppModal>
  );
}

/**
 * 卡片内嵌的二维码缩略图（不点开也能直接扫）。
 *
 * 为什么不是一个「扫码」按钮：这个页面的读者是医生，路径越短越好
 * —— 码一直在那儿，抬手就能扫，不用先点一下。
 *
 * 缩略图 112px 在手机屏上约 2.5cm，微信「扫一扫」正对屏幕 10~15cm 可稳定识别；
 * 想扫得更省力就点它放大到 260px（`LinkQrModal`）。
 * 生成的 dataURL 用 320px（1x~2x 屏都够清晰），比 640 省一半内存。
 */
export function LinkQrThumb({
  url,
  onExpand,
  size = 112,
  flat = false,
  className = "",
}: {
  url: string;
  onExpand: () => void;
  /** 码面边长（px）。卡片内嵌用 112 已够扫，列表里更小的场景可传 88。 */
  size?: number;
  /** 平铺模式：去掉自己的边框/内边距，交给外层卡片统一描边（避免双层框） */
  flat?: boolean;
  className?: string;
}) {
  const [img, setImg] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    qrDataUrl(url, { size: 320, level: "M" })
      .then((data) => {
        if (alive) setImg(data);
      })
      .catch(() => {
        if (alive) setErr("链接太长，二维码生成失败");
      });
    return () => {
      alive = false;
    };
  }, [url]);

  if (err) {
    return <span className="text-[11px] text-amber-700">{err}</span>;
  }

  const skin = flat
    ? "rounded-lg bg-white"
    : "rounded-xl border border-paper-200 bg-white p-1.5";
  return (
    <button
      type="button"
      onClick={onExpand}
      title="点击放大二维码"
      style={{ width: size + (flat ? 0 : 12) }}
      className={`press group relative shrink-0 overflow-hidden ${skin} ${className}`}
    >
      {img ? (
        <img
          src={img}
          width={size}
          height={size}
          alt="影像链接二维码"
          style={{ width: size, height: size }}
          className="block [image-rendering:pixelated]"
        />
      ) : (
        <span
          style={{ width: size, height: size }}
          className="grid place-items-center px-1 text-center text-[11px] leading-tight text-paper-400"
        >
          生成中…
        </span>
      )}
      <span className="absolute right-1.5 bottom-1.5 grid h-6 w-6 place-items-center rounded-lg bg-paper-900/70 text-white opacity-0 transition group-hover:opacity-100">
        <Maximize2 size={12} />
      </span>
    </button>
  );
}
