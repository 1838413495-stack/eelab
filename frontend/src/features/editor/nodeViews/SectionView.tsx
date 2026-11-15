import { NodeViewContent, NodeViewWrapper } from "@tiptap/react";
import type { ReactNodeViewProps } from "@tiptap/react";
import { Button, Dropdown, Input } from "antd";
import type { MenuProps } from "antd";
import { ANSWER_TYPE_HINT, type ReportBlockKind } from "@/features/reportContent";
import { INSERT_ITEMS } from "../blockState";

/**
 * 章节的 NodeView（#34 第 1 节 + #35 第 3 节）。
 *
 * 标题头与插入按钮都在 contentDOM 之外，所以它们不会被当成正文——复制粘贴的往返
 * 仍走 schema 的 renderHTML，与这里渲染的 DOM 无关。
 * 模板章节锁定：title 不可改、章节不可删，`key` 是证据与批注的锚点（第 2 节）。
 */

const MENU_ITEMS: MenuProps["items"] = INSERT_ITEMS.map((item) => ({
  key: item.kind,
  label: (
    <span className="eelab-editor-insert-item">
      <strong>{item.name}</strong>
      <em>{item.desc}</em>
    </span>
  ),
}));

export function SectionView({ node, editor }: ReactNodeViewProps) {
  const sectionKey = String(node.attrs.key ?? "");
  const title = String(node.attrs.title ?? "");
  const locked = node.attrs.locked === true;
  const required = node.attrs.required === true;
  const answerType = String(node.attrs.answerType ?? "TEXT") as ReportBlockKind;
  const editable = editor.isEditable;

  const insert: MenuProps["onClick"] = ({ key }) => {
    editor.commands.insertBlock(sectionKey, key as ReportBlockKind);
  };

  /**
   * 改名走"失焦才落库"，输入框本身不归状态管：
   * 正文里的标题没变成功（比如交上去是空的）就把输入框拉回正文的值，
   * 界面上不许挂着一个正文里不存在的标题。
   */
  const commitTitle = (field: HTMLInputElement) => {
    const next = field.value.trim();
    if (next) editor.commands.setSectionTitle(sectionKey, next);
    else field.value = title;
  };

  return (
    <NodeViewWrapper className="eelab-editor-section" data-section-key={sectionKey}>
      <div className="eelab-editor-section-head">
        {locked || !editable ? (
          <span className="eelab-editor-section-title">{title}</span>
        ) : (
          <Input
            // key 带着正文标题：落库成功就换新默认值，失败则保留用户手里的草稿等他自己改。
            key={`${sectionKey}::${title}`}
            aria-label="补充章节标题"
            className="eelab-editor-section-rename"
            defaultValue={title}
            size="small"
            onBlur={(event) => commitTitle(event.currentTarget)}
            onPressEnter={(event) => commitTitle(event.currentTarget)}
          />
        )}
        <span className="eelab-editor-section-kind">
          {locked ? "模板章节" : "补充章节"}
          {required ? ` · 必填，需${ANSWER_TYPE_HINT[answerType] ?? "文本"}` : ""}
        </span>
        {locked ? <span className="eelab-editor-section-lock">不可删除或排序</span> : null}
        {!locked && editable ? (
          <Button danger size="small" type="link" onClick={() => editor.commands.removeFreeSection(sectionKey)}>
            删除章节
          </Button>
        ) : null}
      </div>
      <NodeViewContent className="eelab-editor-section-body" />
      {editable ? (
        <Dropdown menu={{ items: MENU_ITEMS, onClick: insert }} placement="bottomLeft" trigger={["click"]}>
          <Button className="eelab-editor-insert" size="small">
            + 插入内容块
          </Button>
        </Dropdown>
      ) : null}
    </NodeViewWrapper>
  );
}

