import { useState } from "react";
import { PageHeader } from "../common/PageHeader";
import { Braces, Clock, FileText, GitCompare, Pencil, QrCode, Wrench, type LucideIcon } from "lucide-react";
import TimestampTool from "./TimestampTool";
import JsonTool from "./JsonTool";
import MarkdownTool from "./MarkdownTool";
import DrawTool from "./DrawTool";
import DiffTool from "./DiffTool";
import QrTool from "./QrTool";

type TabKey = "timestamp" | "json" | "diff" | "markdown" | "draw" | "qrcode";

const TABS: { key: TabKey; label: string; icon: LucideIcon }[] = [
  { key: "timestamp", label: "时间戳", icon: Clock },
  { key: "json", label: "JSON", icon: Braces },
  { key: "diff", label: "对比", icon: GitCompare },
  { key: "markdown", label: "Markdown", icon: FileText },
  { key: "draw", label: "画板", icon: Pencil },
  { key: "qrcode", label: "二维码", icon: QrCode },
];

export default function Tools() {
  const [tab, setTab] = useState<TabKey>("timestamp");
  return (
    <div className="pt-8">
      <PageHeader
        title="实用小工具"
        icon={Wrench}
        iconClass="text-[#0d9488]"
        subtitle="开发者随身工具箱：时间戳转换、JSON 源码与可折叠节点树、文本对比（支持行内推送）、Markdown 预览、随手画板、链接转二维码。"
      />

      {/* Tab 切换（沿用全站 segmented 样式）；窄屏横向滚动，不换行、不压扁文字 */}
      <div className="mt-5 -mx-1 max-w-full overflow-x-auto px-1 pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <div className="flex w-fit items-center gap-1 rounded-xl border border-paper-200 bg-paper-100 p-1 text-sm font-medium">
          {TABS.map((t) => (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-4 py-1.5 transition ${
                tab === t.key ? "bg-white text-paper-900 shadow-sm" : "text-paper-600 hover:text-paper-900"
              }`}
            >
              <t.icon size={14} /> {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-5">
        {tab === "timestamp" && <TimestampTool />}
        {tab === "json" && <JsonTool />}
        {tab === "diff" && <DiffTool />}
        {tab === "markdown" && <MarkdownTool />}
        {tab === "draw" && <DrawTool />}
        {tab === "qrcode" && <QrTool />}
      </div>
    </div>
  );
}
