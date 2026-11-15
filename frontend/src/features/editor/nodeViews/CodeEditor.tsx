import { useEffect, useRef } from "react";
import { Compartment, EditorState, type Extension } from "@codemirror/state";
import { EditorView, keymap, placeholder } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { bracketMatching, defaultHighlightStyle, syntaxHighlighting } from "@codemirror/language";

/**
 * 代码块的 CodeMirror 6 宿主（docs/content-blocks.md 第 5 节）。
 *
 * 三个必须守住的口径：
 * - 内容仍是 `code` 字符串，CM 只是它的编辑器；序列化取 `doc.toString()`，不加任何隐藏字段。
 * - 语言切换走 compartment，语言包动态 import——报告里没有代码块就不下载 Python/C/MATLAB 语法。
 * - 事件在容器上截断：CM 自己的 Enter/Backspace/Ctrl+Z 不能被 ProseMirror 抢去当成块操作。
 *
 * CM 的 view 只在 blockId 变化时重建：每次键入都会把 attrs 写回 PM 并触发 React 重渲染，
 * 若跟着 props 重建，光标会在每个字符后跳回开头。
 */

async function loadLanguage(lang: string): Promise<Extension> {
  switch (lang) {
    case "python": {
      const { python } = await import("@codemirror/lang-python");
      return python();
    }
    case "c": {
      const { cpp } = await import("@codemirror/lang-cpp");
      return cpp();
    }
    case "matlab": {
      // CM6 没有官方 MATLAB 包；Octave 的注释符、end、矩阵语法同源，退而用它的流式模式。
      const [{ StreamLanguage }, { octave }] = await Promise.all([
        import("@codemirror/language"),
        import("@codemirror/legacy-modes/mode/octave"),
      ]);
      return StreamLanguage.define(octave);
    }
    default:
      return [];
  }
}

const theme = EditorView.theme({
  "&": {
    backgroundColor: "transparent",
    color: "var(--eelab-color-neutral-text-primary)",
    fontSize: "var(--eelab-typography-font-size-sm, 13px)",
  },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": {
    fontFamily: "var(--eelab-typography-font-family-code)",
    lineHeight: "1.55",
    overflow: "auto",
  },
  ".cm-content": { padding: "8px 0" },
  ".cm-line": { padding: "0 8px" },
  ".cm-cursor": { borderLeftColor: "var(--eelab-color-brand-primary)" },
});

const stop = (event: { stopPropagation: () => void }) => event.stopPropagation();

function writableExtensions(editable: boolean): Extension {
  return [EditorState.readOnly.of(!editable), EditorView.editable.of(editable)];
}

export interface CodeEditorProps {
  blockId: string;
  code: string;
  lang: string;
  editable: boolean;
  onChange: (code: string) => void;
}

export function CodeEditor({ blockId, code, lang, editable, onChange }: CodeEditorProps) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const language = useRef<Compartment | null>(null);
  const writable = useRef<Compartment | null>(null);
  const latest = useRef({ code, editable, onChange });
  // 渲染期不许写 ref；CM 的监听器读的是"最近一次提交的 props"，用 effect 跟上即可。
  useEffect(() => {
    latest.current = { code, editable, onChange };
  }, [code, editable, onChange]);

  useEffect(() => {
    if (!host.current) return undefined;
    const languageCompartment = new Compartment();
    const writableCompartment = new Compartment();
    language.current = languageCompartment;
    writable.current = writableCompartment;

    const instance = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: latest.current.code,
        extensions: [
          history(),
          keymap.of([...defaultKeymap, ...historyKeymap]),
          bracketMatching(),
          syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
          placeholder("在这里输入或粘贴代码"),
          EditorView.lineWrapping,
          writableCompartment.of(writableExtensions(latest.current.editable)),
          languageCompartment.of([]),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) latest.current.onChange(update.state.doc.toString());
          }),
          theme,
        ],
      }),
    });
    view.current = instance;
    return () => {
      instance.destroy();
      view.current = null;
      language.current = null;
      writable.current = null;
    };
  }, [blockId]);

  // 外部改动（刷新恢复、版本回滚）才替换全文；自己敲进去的内容与 doc 相同，直接跳过以免光标复位。
  useEffect(() => {
    const instance = view.current;
    if (!instance) return;
    const current = instance.state.doc.toString();
    if (current === code) return;
    instance.dispatch({ changes: { from: 0, to: current.length, insert: code } });
  }, [code]);

  useEffect(() => {
    let alive = true;
    void loadLanguage(lang).then((extension) => {
      if (alive && view.current && language.current) {
        view.current.dispatch({ effects: language.current.reconfigure(extension) });
      }
    });
    return () => {
      alive = false;
    };
  }, [lang]);

  useEffect(() => {
    const instance = view.current;
    if (instance && writable.current) {
      instance.dispatch({ effects: writable.current.reconfigure(writableExtensions(editable)) });
    }
  }, [editable]);

  return (
    <div
      className="eelab-block-cm"
      ref={host}
      onKeyDown={stop}
      onKeyUp={stop}
      onMouseDown={stop}
      onPaste={stop}
      onCopy={stop}
      onCut={stop}
    />
  );
}
