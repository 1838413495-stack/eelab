import { Typography } from "antd";
import type { ReportBlock } from "@/features/reportContent";
import type { EvidenceTarget } from "@/features/evidence/locate";
import { boxPercentStyle, codeLineRange } from "@/features/evidence/locate";
import { checkFormula } from "@/features/formula";

/**
 * #29 只读正文的逐块渲染 + 证据高亮。
 *
 * 这里刻意不挂 Tiptap：批阅视图是"看固定版本的正文"，编辑器状态机（四态、编号、撤销）
 * 只会带来多余的重与坑。高亮口径与后端偏移一致——一律 `Array.from` 码点切片。
 */

const FLASH = "eelab-evidence-flash";

export function BlockText({ block, target }: { block: ReportBlock; target: EvidenceTarget | null }) {
  if (block.kind !== "TEXT") return null;
  if (!target || target.kind !== "text" || target.blockId !== block.block_id) {
    return (
      <p className="eelab-ev-text" style={{ whiteSpace: "pre-wrap", margin: "0 0 8px" }}>
        {block.text}
      </p>
    );
  }
  const chars = Array.from(block.text);
  const from = target.start === null ? 0 : Math.max(0, Math.min(chars.length, target.start));
  const to = target.end === null ? chars.length : Math.max(from, Math.min(chars.length, target.end));
  return (
    <p className="eelab-ev-text" style={{ whiteSpace: "pre-wrap", margin: "0 0 8px" }}>
      {chars.slice(0, from).join("")}
      <mark className={FLASH}>{chars.slice(from, to).join("")}</mark>
      {chars.slice(to).join("")}
    </p>
  );
}

export function BlockFormula({ block, hit }: { block: ReportBlock; hit: boolean }) {
  if (block.kind !== "FORMULA") return null;
  const checked = checkFormula(block.src);
  return (
    <div className={`eelab-ev-formula${hit ? ` ${FLASH}` : ""}`} style={{ margin: "8px 0", overflowX: "auto" }}>
      {checked.ok ? (
        <span dangerouslySetInnerHTML={{ __html: checked.html }} />
      ) : (
        <Typography.Text code>{block.src}</Typography.Text>
      )}
    </div>
  );
}

export function BlockCode({ block, target }: { block: ReportBlock; target: EvidenceTarget | null }) {
  if (block.kind !== "CODE") return null;
  const lines = block.code.split(/\r\n|\r|\n/);
  const hit =
    target && target.kind === "lines" && target.blockId === block.block_id
      ? codeLineRange(block, target.from, target.to)
      : null;
  return (
    <pre className="eelab-ev-code" style={{ background: "var(--eelab-color-neutral-bg-subtle)", borderRadius: 6, padding: "8px 10px", overflowX: "auto", margin: "0 0 8px" }}>
      {lines.map((line, index) => {
        const inHit = hit !== null && hit[0] <= index + 1 && index + 1 <= hit[1];
        return (
          <div key={index} className={inHit ? FLASH : undefined} style={{ display: "flex", gap: 12 }}>
            <span style={{ color: "var(--eelab-color-neutral-text-tertiary)", userSelect: "none", minWidth: 20, textAlign: "right" }}>{index + 1}</span>
            <span style={{ whiteSpace: "pre" }}>{line || " "}</span>
          </div>
        );
      })}
    </pre>
  );
}

export function BlockTable({ block, target }: { block: ReportBlock; target: EvidenceTarget | null }) {
  if (block.kind !== "DATA_TABLE") return null;
  const cell =
    target && target.kind === "cell" && target.blockId === block.block_id ? target : null;
  return (
    <div style={{ margin: "0 0 8px" }}>
      {block.caption ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {block.caption}
        </Typography.Text>
      ) : null}
      <table className="eelab-ev-table" style={{ borderCollapse: "collapse", width: "100%", marginTop: 4 }}>
        <thead>
          <tr>
            {block.head.map((h, c) => (
              <th key={c} style={{ border: "1px solid var(--eelab-color-neutral-border-subtle)", padding: "4px 8px", background: "var(--eelab-color-neutral-bg-subtle)", textAlign: "left" }}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {block.rows.map((row, r) => (
            <tr key={r}>
              {row.map((value, c) => (
                <td
                  key={c}
                  className={cell && cell.row === r && cell.column === c ? FLASH : undefined}
                  style={{ border: "1px solid var(--eelab-color-neutral-border-subtle)", padding: "4px 8px" }}
                >
                  {value}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function BlockImage({
  block,
  target,
  src,
}: {
  block: ReportBlock;
  target: EvidenceTarget | null;
  src: string | null;
}) {
  if (block.kind !== "CIRCUIT_IMAGE" && block.kind !== "WAVEFORM_IMAGE") return null;
  const box =
    target &&
    target.kind === "box" &&
    (target.blockId === null || target.blockId === block.block_id)
      ? target
      : null;
  return (
    <figure style={{ margin: "0 0 8px" }}>
      <div style={{ position: "relative", display: "inline-block", maxWidth: "100%" }}>
        {src ? (
          <img src={src} alt={block.caption || block.kind} style={{ maxWidth: "100%", display: "block", borderRadius: 6 }} />
        ) : (
          <div style={{ width: 240, height: 140, background: "var(--eelab-color-neutral-bg-hover)", borderRadius: 6, display: "grid", placeItems: "center" }}>
            <Typography.Text type="secondary">图片加载失败</Typography.Text>
          </div>
        )}
        {box ? <span className="eelab-evidence-box" style={boxPercentStyle(box)} /> : null}
      </div>
      {block.caption ? (
        <figcaption>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {block.caption}
          </Typography.Text>
        </figcaption>
      ) : null}
    </figure>
  );
}
