import { useEffect, useRef, useState } from "react";
import { NodeViewContent, NodeViewWrapper } from "@tiptap/react";
import type { ReactNodeViewProps } from "@tiptap/react";
import { Button, Input, Select } from "antd";
import StatusTag from "@/components/StatusTag";
import { ApiError } from "@/api/envelope";
import {
  REPORT_UPLOAD_POLICY,
  fetchDownloadUrl,
  fetchPreviewUrl,
  uploadRejection,
  uploadReportFile,
} from "@/api/modules/files";
import { checkFormula } from "@/features/formula";
import {
  ANSWER_TYPE_HINT,
  numberLabel,
  validateBlock,
  type BlockFileRef,
  type ReportBlock,
  type ReportBlockKind,
} from "@/features/reportContent";
import {
  CODE_LANGS,
  EMPTY_HINT,
  STATE_TAG,
  deriveBlockState,
  startLabel,
  uploadKindFor,
  type BlockState,
} from "../blockState";
import { useBlockNumber } from "../blockNumbersContext";
import { blockFromNode } from "../serialize";
import { CodeEditor } from "./CodeEditor";

/**
 * 内容块的 NodeView（docs/content-blocks.md 第 2/4/5 节）。
 *
 * doc 里存的仍然是线格式的那几个字段，四态只是本组件的一次交互轨迹：
 * 内容改动一律走 `setBlockAttrs` 命令而不是 NodeView 自带的 updateAttributes——
 * 后者绕开 commands.ts 里的 `preventClearDocument`，全篇还没字的报告会被 clearNodes
 * 用 schema 默认值重建，刚敲进去的 src/code/caption 会连同 blockId 一起丢。
 */

const MONO = { fontFamily: "var(--eelab-typography-font-family-code)" } as const;

function fileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

function fileOf(block: ReportBlock | null): BlockFileRef | null {
  if (!block) return null;
  if (block.kind === "ATTACHMENT" || block.kind === "CIRCUIT_IMAGE" || block.kind === "WAVEFORM_IMAGE") {
    return block.file;
  }
  return null;
}

export interface BlockViewProps extends ReactNodeViewProps {
  kind: ReportBlockKind;
}

export function BlockView({ kind, node, editor, selected }: BlockViewProps) {
  const block = blockFromNode(node.toJSON());
  const blockId = block?.block_id ?? "";
  const uploadKind = uploadKindFor(kind);
  const editable = editor.isEditable;
  const picker = useRef<HTMLInputElement>(null);
  const number = useBlockNumber(blockId);
  const file = fileOf(block);
  const fileId = file?.file_id ?? 0;

  /**
   * 块的身份写进状态里，读的时候对上号才算数。
   * 删除或重排后同一个 NodeView 会换块，靠 effect 复位等于先用旧状态渲染一次，
   * 学生会在下一块上看到上一块的错误提示。
   */
  const [intent, setIntent] = useState<{ for: string; state: BlockState; message?: string } | null>(null);
  const [aside, setAside] = useState<{ for: string; busy: boolean; note: string | null }>({
    for: "",
    busy: false,
    note: null,
  });
  const [signed, setSigned] = useState<{ fileId: number; url: string | null; failed: boolean }>({
    fileId: 0,
    url: null,
    failed: false,
  });
  /**
   * 打开文件选择框是一次命令式的 DOM 动作，但渲染期不许直接碰 ref：
   * 按钮只把请求写进状态，真正的 click 落在 effect 里（同一次用户手势内，不丢授权）。
   */
  const [pickRequest, setPickRequest] = useState(0);
  useEffect(() => {
    if (pickRequest > 0) picker.current?.click();
  }, [pickRequest]);

  // 文本块的"编辑中"跟着真实焦点走：报告刚打开时 PM 也带一份默认选区，
  // 只看选区会让第一段永远是编辑态，学生还没碰它就被告知"正在改"。
  const [focused, setFocused] = useState(editor.isFocused);
  useEffect(() => {
    const onFocus = () => setFocused(true);
    const onBlur = () => setFocused(false);
    editor.on("focus", onFocus);
    editor.on("blur", onBlur);
    return () => {
      editor.off("focus", onFocus);
      editor.off("blur", onBlur);
    };
  }, [editor]);

  // 签名地址会过期，且没有按 ID 取元数据的端点，所以每次换文件重新取一次。
  useEffect(() => {
    if (!fileId) return undefined;
    let alive = true;
    fetchPreviewUrl(fileId)
      .then((result) => {
        if (alive) setSigned({ fileId, url: result.url, failed: false });
      })
      .catch(() => {
        if (alive) setSigned({ fileId, url: null, failed: true });
      });
    return () => {
      alive = false;
    };
  }, [fileId]);

  if (!block) {
    return <NodeViewWrapper className="eelab-block" />;
  }

  const derived = deriveBlockState(block);
  const mine = intent && intent.for === blockId ? intent : null;
  const doing = aside.for === blockId ? aside : { busy: false, note: null as string | null };
  const previewUrl = signed.fileId === fileId ? signed.url : null;
  // 预览地址取不到不算块的错误态：文件还在，只是这一屏画不出来，下载照旧可用。
  const note = doing.note ?? (signed.failed && signed.fileId === fileId ? "预览地址获取失败，下载仍可用。" : null);
  const state: BlockState =
    mine?.state ?? (kind === "TEXT" && focused && selected && editable ? "editing" : derived);
  const message = mine?.message ?? null;

  const commit = (patch: Record<string, unknown>) => {
    editor.commands.setBlockAttrs(blockId, patch);
  };

  const ask = (next: BlockState, why?: string) => setIntent({ for: blockId, state: next, message: why });

  const toPreview = () => {
    const result = validateBlock(block);
    ask(result.ok ? "preview" : "error", result.ok ? undefined : result.message);
  };

  const onPick = async (event: { target: HTMLInputElement }) => {
    const picked = event.target.files?.[0];
    // 清空 value：重选同一个文件也要再发一次，否则 change 事件不再触发。
    event.target.value = "";
    if (!picked || !uploadKind) return;
    // 预检先于请求：格式或容量不过，一次网络往返都不该发生（#35 第 2 节的行为承诺）。
    const rejection = uploadRejection(uploadKind, picked);
    if (rejection) {
      ask("error", rejection);
      return;
    }
    setAside({ for: blockId, busy: true, note: null });
    try {
      const uploaded = await uploadReportFile(uploadKind, picked);
      const ref: BlockFileRef = {
        file_id: uploaded.file_id,
        name: uploaded.name,
        size_bytes: uploaded.size_bytes,
        content_type: uploaded.content_type,
      };
      commit({ file: ref });
      // 文件已经在手里，剩下的只是块还缺别的必要项：保留文件，落错误态说清楚缺什么。
      const result = validateBlock({ ...block, file: ref } as ReportBlock);
      ask(result.ok ? "preview" : "error", result.ok ? undefined : result.message);
    } catch (error) {
      ask("error", error instanceof ApiError ? `${error.message}，请重试。` : "上传失败，请重试。");
    } finally {
      setAside({ for: blockId, busy: false, note: null });
    }
  };

  const download = async () => {
    if (!fileId) return;
    setAside({ for: blockId, busy: false, note: null });
    try {
      const url = await fetchDownloadUrl(fileId);
      window.open(url.url, "_blank", "noopener");
    } catch (error) {
      setAside({
        for: blockId,
        busy: false,
        note: error instanceof ApiError ? `${error.message}，请稍后重试。` : "下载失败，请稍后重试。",
      });
    }
  };

  const actions: { label: string; onClick: () => void; danger?: boolean }[] = [];
  const openPicker = () => setPickRequest((count) => count + 1);
  if (editable) {
    if (state === "empty" && kind !== "TEXT") {
      actions.push({ label: startLabel(kind), onClick: uploadKind ? openPicker : () => ask("editing") });
    }
    if (state === "editing") {
      if (uploadKind) actions.push({ label: file ? "重新上传" : "上传", onClick: openPicker });
      actions.push({ label: "预览", onClick: toPreview });
    }
    if (state === "error") {
      if (uploadKind) actions.push({ label: "重新上传", onClick: openPicker });
      actions.push({ label: "预览", onClick: toPreview });
      actions.push({ label: "返回编辑", onClick: () => ask("editing") });
    }
    if (state === "preview") actions.push({ label: "编辑", onClick: () => ask("editing") });
    if (block.free) actions.push({ label: "删除", onClick: () => editor.commands.removeBlock(blockId), danger: true });
  }

  return (
    <NodeViewWrapper
      className={`eelab-block eelab-block--${state}`}
      data-block-kind={kind}
      data-block-id={blockId}
    >
      <div className="eelab-block-head">
        <span className="eelab-block-kind">{ANSWER_TYPE_HINT[kind]}</span>
        {block.free ? <span className="eelab-block-kind">自由补充</span> : null}
        <span className="eelab-block-state">
          <StatusTag tone={STATE_TAG[state].tone}>{STATE_TAG[state].label}</StatusTag>
        </span>
        {number ? <span className="eelab-block-num">{numberLabel(number)} · 编号自动</span> : null}
        {doing.busy ? <span className="eelab-block-num">上传中…</span> : null}
        <span className="eelab-block-actions">
          {actions.map((action) => (
            <Button
              danger={action.danger}
              key={action.label}
              size="small"
              type={action.danger ? "link" : "default"}
              onClick={action.onClick}
            >
              {action.label}
            </Button>
          ))}
        </span>
      </div>

      {kind === "TEXT" ? (
        <NodeViewContent
          as="div"
          className="eelab-block-text"
          data-empty-hint={editable ? EMPTY_HINT.TEXT : ""}
        />
      ) : state === "preview" ? (
        <BlockPreview block={block} caption={numberLabel(number)} onDownload={download} previewUrl={previewUrl} />
      ) : state === "empty" ? (
        <div className="eelab-block-empty">{EMPTY_HINT[kind]}</div>
      ) : (
        <BlockEditor block={block} captionPrefix={numberLabel(number)} editable={editable} onCommit={commit} />
      )}

      {uploadKind ? (
        <input
          ref={picker}
          type="file"
          accept={REPORT_UPLOAD_POLICY[uploadKind].contentTypes.join(",")}
          className="eelab-block-picker"
          onChange={onPick}
        />
      ) : null}
      {state === "error" && message ? (
        <div className="eelab-block-error">
          <span className="eelab-block-dot" />
          {message}
        </div>
      ) : null}
      {note ? <div className="eelab-block-note">{note}</div> : null}
    </NodeViewWrapper>
  );
}

/** 编辑态：每类块自己的输入控件，改动即落到节点属性。 */
function BlockEditor({
  block,
  captionPrefix,
  editable,
  onCommit,
}: {
  block: ReportBlock;
  captionPrefix: string;
  editable: boolean;
  onCommit: (patch: Record<string, unknown>) => void;
}) {
  switch (block.kind) {
    case "FORMULA": {
      const live = checkFormula(block.src);
      return (
        <>
          <Input.TextArea
            aria-label="公式 LaTeX 源码"
            autoSize={{ minRows: 2 }}
            style={MONO}
            value={block.src}
            onChange={(event) => onCommit({ src: event.target.value })}
            placeholder="LaTeX 源码，如 A_u = -\frac{\beta R_c}{r_{be}}"
          />
          {/* 输入即解析：失败只报原因，不阻断继续敲（#35 第 2 节）。 */}
          {live.ok ? (
            <div
              className="eelab-block-tex eelab-block-tex--live"
              data-live-preview=""
              dangerouslySetInnerHTML={{ __html: live.html }}
            />
          ) : (
            <div className="eelab-block-live">{live.message}</div>
          )}
        </>
      );
    }
    case "CODE":
      return (
        <>
          <div className="eelab-block-field">
            <span>语言</span>
            <Select
              aria-label="代码语言"
              options={CODE_LANGS.map((lang) => ({ value: lang, label: lang }))}
              value={block.lang || "python"}
              onChange={(lang) => onCommit({ lang })}
            />
          </div>
          <CodeEditor
            blockId={block.block_id}
            code={block.code}
            lang={block.lang || "python"}
            editable={editable}
            onChange={(code) => onCommit({ code })}
          />
        </>
      );
    case "DATA_TABLE":
      return (
        <>
          <CaptionField caption={block.caption} prefix={captionPrefix} onCommit={onCommit} />
          <table className="eelab-block-table">
            <thead>
              <tr>
                {block.head.map((cell, index) => (
                  <th key={index}>
                    <Input
                      aria-label={`表头第 ${index + 1} 列`}
                      size="small"
                      value={cell}
                      placeholder="表头"
                      onChange={(event) => {
                        const head = [...block.head];
                        head[index] = event.target.value;
                        onCommit({ head });
                      }}
                    />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) => (
                    <td key={cellIndex}>
                      <Input
                        aria-label={`第 ${rowIndex + 1} 行第 ${cellIndex + 1} 列`}
                        size="small"
                        value={cell}
                        placeholder="（空）"
                        onChange={(event) => {
                          const rows = block.rows.map((item, i) =>
                            i === rowIndex ? item.map((value, j) => (j === cellIndex ? event.target.value : value)) : item,
                          );
                          onCommit({ rows });
                        }}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="eelab-block-tools">
            <Button
              size="small"
              onClick={() => onCommit({ rows: [...block.rows, block.head.map(() => "")] })}
            >
              + 行
            </Button>
            <Button
              size="small"
              onClick={() => onCommit({ head: [...block.head, ""], rows: block.rows.map((row) => [...row, ""]) })}
            >
              + 列
            </Button>
          </div>
        </>
      );
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return (
        <>
          <CaptionField caption={block.caption} prefix={captionPrefix} onCommit={onCommit} />
          {block.file ? (
            <div className="eelab-block-figure">
              <span className="eelab-block-filename">{block.file.name}</span>
            </div>
          ) : (
            <div className="eelab-block-empty">尚未上传有效图片。</div>
          )}
        </>
      );
    case "ATTACHMENT":
      return block.file ? (
        <div className="eelab-block-figure">
          <span className="eelab-block-filename">{block.file.name}</span>
        </div>
      ) : (
        <div className="eelab-block-empty">尚未上传有效附件。</div>
      );
    default:
      return null;
  }
}

/** 图题/表题：前缀是派生编号，不给手填（#35 第 4 节）。 */
function CaptionField({
  caption,
  prefix,
  onCommit,
}: {
  caption: string;
  prefix: string;
  onCommit: (patch: Record<string, unknown>) => void;
}) {
  return (
    <div className="eelab-block-field eelab-block-field--stack">
      <span>{prefix ? `${prefix} 标题（编号自动派生，不写入正文）` : "标题（编号自动派生，不写入正文）"}</span>
      <Input
        aria-label="图题或表题"
        value={caption}
        placeholder="填写图题/表题，如：空载输出波形"
        onChange={(event) => onCommit({ caption: event.target.value })}
      />
    </div>
  );
}

/** 预览态：渲染结果 + 规范要求的图注/表注位置（图下、表上）。 */
function BlockPreview({
  block,
  caption,
  onDownload,
  previewUrl,
}: {
  block: ReportBlock;
  caption: string;
  onDownload: () => void;
  previewUrl: string | null;
}) {
  switch (block.kind) {
    case "FORMULA": {
      const rendered = checkFormula(block.src);
      // KaTeX 输出在 trust:false 下不含脚本或外链，才敢走 innerHTML；换渲染库时要重新审这条。
      return rendered.ok ? (
        <div className="eelab-block-tex" dangerouslySetInnerHTML={{ __html: rendered.html }} />
      ) : (
        <div className="eelab-block-live">{rendered.message}</div>
      );
    }
    case "CODE":
      return (
        <pre className="eelab-block-code">
          <code>{block.code}</code>
        </pre>
      );
    case "DATA_TABLE":
      return (
        <>
          <div className="eelab-block-cap eelab-block-cap--top">
            {caption} {block.caption}
          </div>
          <table className="eelab-block-table">
            <thead>
              <tr>
                {block.head.map((cell, index) => (
                  <th key={index}>{cell}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) =>
                    cell === "" ? (
                      <td className="is-empty" key={cellIndex}>
                        （空）
                      </td>
                    ) : (
                      <td key={cellIndex}>{cell}</td>
                    ),
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </>
      );
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return (
        <>
          <div className="eelab-block-figure">
            {block.file && previewUrl ? <img alt={block.caption || block.file.name} src={previewUrl} /> : null}
            {block.file ? <span className="eelab-block-filename">{block.file.name}</span> : null}
          </div>
          <div className="eelab-block-cap">
            {caption} {block.caption}
          </div>
        </>
      );
    case "ATTACHMENT":
      return block.file ? (
        <div className="eelab-block-file">
          <span className="eelab-block-ext">{block.file.name.split(".").pop()?.toUpperCase() ?? "文件"}</span>
          <span className="eelab-block-fileinfo">
            <strong>{block.file.name}</strong>
            <span>{fileSize(block.file.size_bytes)}</span>
          </span>
          <Button size="small" onClick={onDownload}>
            下载
          </Button>
        </div>
      ) : null;
    default:
      return null;
  }
}

