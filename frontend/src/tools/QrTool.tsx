/**
 * URL → 二维码。
 *
 * 定位：粘一个链接，立刻得到能扫的码（微信「扫一扫」/ 系统相机 / 浏览器扫码框）。
 * 所以只留三件事：一个输入框、一张白底码、下载/复制。不做 logo、不做相框、
 * 不做艺术码 —— 扫码成功率优先于好看。
 *
 * 关键取舍
 * --------
 * - **白底黑码恒定**：整站有夜间模式，但二维码不能跟着变暗底亮码，
 *   夜间反而要保证白底+足够静区（margin ≥ 2），否则微信识别率明显下降。
 * - **实时生成 + 250ms 防抖**：输一个字符就重算会让大尺寸预览抖动，防抖后
 *   打字仍然「输完就出」，不用点「生成」按钮。
 * - 归一化（补 https / 剥引号 / 拒空格）全在 `qrUrl.ts`，那里有脚本自测。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import QRCode from "qrcode";
import { Download, Link2, QrCode as QrIcon, Trash2 } from "lucide-react";
import CopyBtn from "./CopyBtn";
import { normalizeQrInput, qrFileName } from "./qrUrl";
import { BTN_SECONDARY, INPUT } from "../common/ui";

type Level = "L" | "M" | "Q" | "H";

const SIZES: { label: string; px: number }[] = [
  { label: "小 256", px: 256 },
  { label: "中 512", px: 512 },
  { label: "大 1024", px: 1024 },
];

const LEVELS: { key: Level; label: string }[] = [
  { key: "L", label: "L · 7%" },
  { key: "M", label: "M · 15%" },
  { key: "Q", label: "Q · 25%" },
  { key: "H", label: "H · 30%" },
];

const STORAGE_KEY = "tools_qr_url";

/** 预览区固定显示尺寸（CSS 像素），与下载尺寸解耦 */
const PREVIEW_PX = 240;

export default function QrTool() {
  const [raw, setRaw] = useState<string>(() => localStorage.getItem(STORAGE_KEY) ?? "");
  const [px, setPx] = useState<number>(512);
  const [level, setLevel] = useState<Level>("M");
  const [png, setPng] = useState("");
  const [genErr, setGenErr] = useState("");
  const [pngSize, setPngSize] = useState(0);
  const timer = useRef(0);

  const norm = useMemo(() => normalizeQrInput(raw), [raw]);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, raw);
  }, [raw]);

  // 二维码随输入/尺寸/容错级别重算（250ms 防抖）
  useEffect(() => {
    window.clearTimeout(timer.current);
    if (!norm.value || norm.error) {
      setPng("");
      setGenErr("");
      setPngSize(0);
      return;
    }
    const value = norm.value;
    timer.current = window.setTimeout(() => {
      QRCode.toDataURL(value, {
        width: px,
        margin: 2,
        errorCorrectionLevel: level,
        color: { dark: "#000000", light: "#ffffff" },
      })
        .then((url) => {
          setPng(url);
          setGenErr("");
          // dataURL → 字节数（base64 部分按 3/4 折算）
          setPngSize(Math.round(((url.length - url.indexOf(",") - 1) * 3) / 4));
        })
        .catch((e: unknown) => {
          setPng("");
          setPngSize(0);
          setGenErr(String(e instanceof Error ? e.message : e).includes("too big") ? "内容太长，超出二维码容量（可改用短链或降低容错级别）" : "生成失败，请换个链接试试");
        });
    }, 250);
    return () => window.clearTimeout(timer.current);
  }, [norm.value, norm.error, px, level]);

  const download = () => {
    if (!png) return;
    const a = document.createElement("a");
    a.download = `${qrFileName(norm.value)}-${px}.png`;
    a.href = png;
    a.click();
  };

  const kindText =
    norm.kind === "url"
      ? "网页链接：扫码直接跳转"
      : norm.kind === "custom"
        ? "其它协议：手机可能直接唤起对应 App"
        : norm.kind === "text"
          ? "不是链接：扫码只显示这段文字"
          : "";

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr_320px]">
      {/* 左：输入与参数 */}
      <section className="glass rounded-3xl p-5 shadow-card">
        <h3 className="flex items-center gap-2 text-base font-bold text-paper-900">
          <Link2 size={16} className="text-[#0d9488]" /> 输入链接
        </h3>

        <textarea
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          rows={3}
          spellCheck={false}
          placeholder={"粘贴或输入链接，例如：\ndoudoutech.cloud/lottery\nhttps://example.com/a?b=1"}
          className={`${INPUT} mt-4 resize-none font-mono text-[13px] leading-relaxed`}
        />

        {/* 识别结果一行：补全提示 / 错误 */}
        <div className="mt-2 min-h-[18px] text-[11px] leading-tight">
          {norm.error ? (
            <span className="text-rose-600">{norm.error}</span>
          ) : norm.value ? (
            <span className="text-paper-600">
              {norm.autoPrefix && <span className="text-amber-700">已自动补全 https:// · </span>}
              {kindText}
            </span>
          ) : (
            <span className="text-paper-500">支持省略 https://，会自动补全；也支持 tel: / weixin:// 等协议</span>
          )}
        </div>

        {norm.value && !norm.error && (
          <div className="mt-1 flex items-center gap-2 rounded-xl border border-paper-200 bg-white/50 px-3 py-2">
            <span className="flex-1 break-all font-mono text-xs text-paper-900">{norm.value}</span>
            <CopyBtn text={norm.value} title="复制链接" />
          </div>
        )}

        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          <div>
            <div className="mb-1.5 text-[11px] font-medium text-paper-700">下载尺寸</div>
            <div className="flex items-center gap-1 rounded-xl border border-paper-200 bg-paper-100 p-1 text-xs font-medium">
              {SIZES.map((s) => (
                <button
                  key={s.px}
                  onClick={() => setPx(s.px)}
                  className={`flex-1 rounded-lg px-2 py-1.5 transition ${
                    px === s.px ? "bg-white text-paper-900 shadow-sm" : "text-paper-600 hover:text-paper-900"
                  }`}
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>
          <div>
            <div className="mb-1.5 text-[11px] font-medium text-paper-700">容错级别（越高越抗污损，容量越小）</div>
            <div className="flex items-center gap-1 rounded-xl border border-paper-200 bg-paper-100 p-1 text-xs font-medium">
              {LEVELS.map((l) => (
                <button
                  key={l.key}
                  onClick={() => setLevel(l.key)}
                  className={`flex-1 rounded-lg px-1 py-1.5 transition ${
                    level === l.key ? "bg-white text-paper-900 shadow-sm" : "text-paper-600 hover:text-paper-900"
                  }`}
                >
                  {l.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="mt-4 flex items-center gap-2">
          <button onClick={download} disabled={!png} className={`${BTN_SECONDARY} px-3 py-1.5 text-xs`}>
            <Download size={14} /> 下载 PNG
          </button>
          <button
            onClick={() => setRaw("")}
            disabled={!raw}
            className={`${BTN_SECONDARY} px-3 py-1.5 text-xs`}
          >
            <Trash2 size={14} /> 清空
          </button>
          {png && (
            <span className="text-[11px] text-paper-500">
              {px}×{px} · {(pngSize / 1024).toFixed(0)} KB
            </span>
          )}
        </div>
      </section>

      {/* 右：白底预览（固定白底，夜间模式也不反转） */}
      <section className="glass flex flex-col items-center rounded-3xl p-5 shadow-card">
        <div className="flex w-full items-center justify-between">
          <h3 className="flex items-center gap-2 text-sm font-bold text-paper-900">
            <QrIcon size={15} className="text-[#0d9488]" /> 预览
          </h3>
          {png && (
            <button onClick={download} title="下载 PNG" className="text-paper-600 transition hover:text-paper-900">
              <Download size={15} />
            </button>
          )}
        </div>

        <div className="mt-4 grid place-items-center rounded-2xl border border-paper-200 bg-white p-3">
          {png ? (
            <img
              src={png}
              width={PREVIEW_PX}
              height={PREVIEW_PX}
              alt="二维码预览"
              className="block h-[240px] w-[240px] [image-rendering:pixelated]"
            />
          ) : (
            <div className="grid h-[240px] w-[240px] place-items-center px-6 text-center text-xs leading-relaxed text-paper-500">
              {genErr ? <span className="text-rose-600">{genErr}</span> : "输入链接后这里实时生成二维码"}
            </div>
          )}
        </div>

        <p className="mt-3 text-center text-[11px] leading-relaxed text-paper-500">
          白底黑码，微信「扫一扫」、系统相机、浏览器扫码均可识别
        </p>
      </section>
    </div>
  );
}
