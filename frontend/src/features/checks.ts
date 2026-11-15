import type { ReportContent } from "@/api/modules/reports";
import {
  blockNumbers,
  numberLabel,
  type ReportBlock,
  type SectionModel,
} from "@/features/reportContent";

/**
 * 编写辅助检查（#24，docs/student-editor-ia.md 第 3/6 节）。
 *
 * 这是**不拦截提交**的建议层，与必要项门槛（requiredProgress）、提交后 AI 不确定项
 * （ai_uncertainties）分属三层：时机、来源、处理角色都不同，忽略记录不进教师处理流。
 * 契约按 #34 第 6 节：{ id, kind, section_key, block_id, label, ignorable: true }。
 *
 * 规则全部取自 #35 与原型已定的三条，不代替学生做实验分析：
 * - 表格完整性：数据区空单元格（聚合一条，列出位置）；
 * - 数据单位：纯数值列的符号表头没有任何单位标记；
 * - 格式：波形图图注未注明仿真条件（空载/负载）。
 * 图/表前缀由 blockNumbers 派生，不手填、不入库。
 */

export type AuxCheckKind = "格式" | "数据单位" | "表格完整性";

export interface AuxCheck {
  id: string;
  kind: AuxCheckKind;
  section_key: string;
  block_id: string;
  label: string;
  ignorable: true;
}

export interface CheckIgnoreActor {
  user_id: number;
  name: string;
}

export interface CheckIgnore {
  id: string;
  ignored_at: string;
  actor: CheckIgnoreActor;
}

/** 忽略记录挂在正文顶层；后端解析只读 sections，多这个键不触发 PARSE_FAILED。 */
export const CHECK_IGNORES_KEY = "check_ignores";

const NUMERIC_CELL = /^[-+]?\d+(\.\d+)?([eE][-+]?\d+)?$/;
const SYMBOL_HEADER = /^[A-Za-z][A-Za-z0-9_]*$/;
const UNIT_MARK = /[/()（）[\]%°]/;

function isNumericCell(value: string): boolean {
  return NUMERIC_CELL.test(value.trim());
}

function tableChecks(block: Extract<ReportBlock, { kind: "DATA_TABLE" }>, prefix: string, sectionKey: string): AuxCheck[] {
  const out: AuxCheck[] = [];
  const head = block.head.map((cell) => cell.trim());
  // 表头还没立起来的空表不提示，避免刚插入的默认表格立刻刷一堆建议。
  if (!head.some((cell) => cell)) return out;

  const empties: string[] = [];
  let filled = 0;
  block.rows.forEach((row, rowIndex) => {
    row.forEach((cell, colIndex) => {
      if (cell.trim()) {
        filled += 1;
        return;
      }
      const rowName = row[0]?.trim() || `第 ${rowIndex + 1} 行`;
      const colName = head[colIndex] || `第 ${colIndex + 1} 列`;
      empties.push(`${rowName} · ${colName}`);
    });
  });
  if (block.rows.length > 0) {
    if (filled === 0) {
      out.push({
        id: `empty:${block.block_id}`,
        kind: "表格完整性",
        section_key: sectionKey,
        block_id: block.block_id,
        label: `${prefix} 还没有填入数据。`,
        ignorable: true,
      });
    } else if (empties.length > 0) {
      const shown = empties.slice(0, 3).join("、");
      const more = empties.length > 3 ? ` 等 ${empties.length} 处` : "";
      out.push({
        id: `empty:${block.block_id}`,
        kind: "表格完整性",
        section_key: sectionKey,
        block_id: block.block_id,
        label: `${prefix} 存在空单元格（${shown}${more}）。`,
        ignorable: true,
      });
    }
  }

  head.forEach((header, colIndex) => {
    if (!header || UNIT_MARK.test(header) || !SYMBOL_HEADER.test(header)) return;
    const hasNumeric = block.rows.some((row) => isNumericCell(row[colIndex] ?? ""));
    if (!hasNumeric) return;
    out.push({
      id: `unit:${block.block_id}:${header}`,
      kind: "数据单位",
      section_key: sectionKey,
      block_id: block.block_id,
      label: `${prefix} 的 ${header} 列未标注单位。`,
      ignorable: true,
    });
  });
  return out;
}

export function auxChecks(models: SectionModel[]): AuxCheck[] {
  const numbers = blockNumbers(models);
  const out: AuxCheck[] = [];
  for (const model of models) {
    for (const block of model.blocks) {
      const prefix = numberLabel(numbers.get(block.block_id));
      if (block.kind === "DATA_TABLE") {
        out.push(...tableChecks(block, prefix, model.key));
      } else if (block.kind === "WAVEFORM_IMAGE") {
        const caption = block.caption.trim();
        if (caption && !/空载|负载/.test(caption)) {
          out.push({
            id: `caption:${block.block_id}`,
            kind: "格式",
            section_key: model.key,
            block_id: block.block_id,
            label: `${prefix} 图注未注明仿真条件（空载/负载）。`,
            ignorable: true,
          });
        }
      }
    }
  }
  return out;
}

function isIgnore(value: unknown): value is CheckIgnore {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const raw = value as Record<string, unknown>;
  const actor = raw.actor;
  return (
    typeof raw.id === "string" &&
    raw.id.length > 0 &&
    typeof raw.ignored_at === "string" &&
    !!actor &&
    typeof actor === "object" &&
    typeof (actor as Record<string, unknown>).user_id === "number" &&
    typeof (actor as Record<string, unknown>).name === "string"
  );
}

/** 读忽略记录：脏数据一律丢弃，不让一条坏记录把整面板弄崩。 */
export function readCheckIgnores(content: unknown): CheckIgnore[] {
  if (!content || typeof content !== "object" || Array.isArray(content)) return [];
  const raw = (content as Record<string, unknown>)[CHECK_IGNORES_KEY];
  if (!Array.isArray(raw)) return [];
  return raw.filter(isIgnore);
}

/** 合并忽略记录进正文；空数组时移除该键，保持正文干净。 */
export function withCheckIgnores(content: ReportContent, ignores: CheckIgnore[]): ReportContent {
  const { [CHECK_IGNORES_KEY]: _drop, ...rest } = content;
  return ignores.length > 0 ? { ...rest, [CHECK_IGNORES_KEY]: ignores } : rest;
}

export interface PartitionedChecks {
  open: AuxCheck[];
  ignored: { check: AuxCheck; ignore: CheckIgnore }[];
}

/** 未处理 / 已忽略分区；忽略记录里已不存在的建议不显示，但记录仍随正文保留。 */
export function partitionChecks(checks: AuxCheck[], ignores: CheckIgnore[]): PartitionedChecks {
  const byId = new Map(ignores.map((ignore) => [ignore.id, ignore]));
  const open: AuxCheck[] = [];
  const ignored: { check: AuxCheck; ignore: CheckIgnore }[] = [];
  for (const check of checks) {
    const ignore = byId.get(check.id);
    if (ignore) ignored.push({ check, ignore });
    else open.push(check);
  }
  return { open, ignored };
}