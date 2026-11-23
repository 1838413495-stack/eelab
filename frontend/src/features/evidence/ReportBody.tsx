import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Typography } from "antd";
import { fetchPreviewUrl } from "@/api/modules/files";
import type { ReportContent } from "@/api/modules/reports";
import type { ReportBlock } from "@/features/reportContent";
import type { EvidenceTarget } from "@/features/evidence/locate";
import { BlockCode, BlockFormula, BlockImage, BlockTable, BlockText } from "@/features/evidence/BlockViews";
import "./evidence.css";

/** 公式块与文本证据共用 text 目标：公式无内部偏移，整块加高亮类。 */
function formulaHit(block: ReportBlock, target: EvidenceTarget | null): boolean {
  return !!target && target.kind === "text" && target.blockId === block.block_id;
}

/**
 * #29 中栏：固定报告版本的只读正文（docs/review-workbench.md）。
 * 章节顺序按生效模板，正文里多出来的（自由章节）按落库顺序补在后面。
 */

export interface TemplateSectionLite {
  key: string;
  title: string;
}

interface SectionEntry {
  key: string;
  title: string;
  blocks: ReportBlock[] | null;
  text: string | null;
}

function buildSections(content: ReportContent | null | undefined, template: TemplateSectionLite[]): SectionEntry[] {
  const record =
    content && typeof content === "object" ? ((content as { sections?: Record<string, unknown> }).sections ?? {}) : {};
  const known = new Set<string>();
  const list: SectionEntry[] = [];
  const toEntry = (key: string, title: string): SectionEntry => {
    const entry = record[key];
    const blocks = entry && typeof entry === "object" ? (entry as { blocks?: unknown }).blocks : null;
    const text = entry && typeof entry === "object" ? (entry as { text?: unknown }).text : null;
    return { key, title, blocks: Array.isArray(blocks) ? (blocks as ReportBlock[]) : null, text: typeof text === "string" ? text : null };
  };
  for (const section of template) {
    known.add(section.key);
    list.push(toEntry(section.key, section.title));
  }
  for (const key of Object.keys(record)) {
    if (known.has(key)) continue;
    const entry = record[key];
    const title = entry && typeof entry === "object" ? (entry as { title?: unknown }).title : null;
    list.push(toEntry(key, typeof title === "string" && title ? title : key));
  }
  return list;
}

function AttachmentView({ block }: { block: ReportBlock }) {
  const file = block.kind === "ATTACHMENT" ? block.file : null;
  const preview = useQuery({
    queryKey: ["files", "preview", file?.file_id ?? 0],
    queryFn: () => fetchPreviewUrl(file!.file_id),
    enabled: file !== null,
  });
  if (!file) return <Typography.Text type="secondary">（附件缺失）</Typography.Text>;
  return (
    <Typography.Link href={preview.data?.url} target="_blank" rel="noreferrer">
      {file.name}
    </Typography.Link>
  );
}

function BlockNode({ block, target }: { block: ReportBlock; target: EvidenceTarget | null }) {
  switch (block.kind) {
    case "TEXT":
      return <BlockText block={block} target={target} />;
    case "FORMULA":
      return <BlockFormula block={block} hit={formulaHit(block, target)} />;
    case "CODE":
      return <BlockCode block={block} target={target} />;
    case "DATA_TABLE":
      return <BlockTable block={block} target={target} />;
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return <ImageNode block={block} target={target} />;
    case "ATTACHMENT":
      return (
        <div style={{ margin: "0 0 8px" }}>
          <AttachmentView block={block} />
        </div>
      );
    default:
      return null;
  }
}

function ImageNode({ block, target }: { block: ReportBlock; target: EvidenceTarget | null }) {
  const file = block.kind === "CIRCUIT_IMAGE" || block.kind === "WAVEFORM_IMAGE" ? block.file : null;
  const preview = useQuery({
    queryKey: ["files", "preview", file?.file_id ?? 0],
    queryFn: () => fetchPreviewUrl(file!.file_id),
    enabled: file !== null,
  });
  return <BlockImage block={block} target={target} src={preview.data?.url ?? null} />;
}

export interface ReportBodyProps {
  content: ReportContent | null | undefined;
  template: TemplateSectionLite[];
  /** 当前证据的定位目标；null 表示无高亮。 */
  target: EvidenceTarget | null;
  /** 每次点击证据都自增：同一证据重复点击也能重新闪烁。 */
  flashNonce: number;
}

export default function ReportBody({ content, template, target, flashNonce }: ReportBodyProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const [flashNonceShown, setFlashNonceShown] = useState(0);
  const [flashVisible, setFlashVisible] = useState(false);

  // 点击证据→nonce 自增；状态在渲染期随 props 对齐（React 官方模式），2.4s 摘除才走 effect 定时器。
  if (flashNonce !== flashNonceShown) {
    setFlashNonceShown(flashNonce);
    setFlashVisible(target !== null);
  }

  useEffect(() => {
    if (!flashVisible) return;
    const timer = setTimeout(() => setFlashVisible(false), 2400);
    return () => clearTimeout(timer);
  }, [flashVisible, flashNonceShown]);

  useEffect(() => {
    if (!flashVisible) return;
    const hit = rootRef.current?.querySelector(".eelab-evidence-flash, .eelab-evidence-box");
    hit?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [flashVisible, flashNonceShown]);

  const sections = buildSections(content, template);
  const shown = flashVisible ? target : null;

  return (
    <div ref={rootRef}>
      {sections.map((section) => (
        <section key={section.key} id={`ev-sec-${section.key}`} style={{ marginBottom: 16 }}>
          {/* level=2 贴合页面 h1 的层级（design §9 heading-order），字号按原 h5 视觉不变（#46）。 */}
          <Typography.Title level={2} style={{ marginTop: 0, marginBottom: 6, fontSize: 16 }}>
            {section.title}
          </Typography.Title>
          {section.blocks?.length ? (
            section.blocks.map((block) => <BlockNode key={block.block_id} block={block} target={shown} />)
          ) : section.text !== null ? (
            <p style={{ whiteSpace: "pre-wrap", margin: "0 0 8px" }}>{section.text}</p>
          ) : (
            <Typography.Text type="secondary">（本章未作答）</Typography.Text>
          )}
        </section>
      ))}
    </div>
  );
}
