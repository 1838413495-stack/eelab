import { useEffect, useRef, useState } from "react";
import { Alert, Button, Modal, Space, Typography } from "antd";
import pdfWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { fetchPreviewUrl } from "@/api/modules/files";

/**
 * #29 指导书（MATERIAL 证据）的页级预览：pdfjs-dist 只在弹窗打开时动态加载，
 * 一次只渲染当前页的 canvas——批阅时没人整本扫描，预取全部页面纯属浪费。
 */

interface PdfPreviewProps {
  fileId: number | null;
  /** 1 基页码；证据 locator 的 page 直接传进来。 */
  initialPage: number | null;
  open: boolean;
  onClose: () => void;
}

type PdfDoc = {
  numPages: number;
  getPage: (n: number) => Promise<{
    getViewport: (opts: { scale: number }) => { width: number; height: number };
    render: (opts: { canvasContext: CanvasRenderingContext2D; viewport: { width: number; height: number } }) => { promise: Promise<void> };
  }>;
};

export default function PdfPreview({ fileId, initialPage, open, onClose }: PdfPreviewProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const docRef = useRef<PdfDoc | null>(null);
  const taskRef = useRef<{ destroy: () => Promise<void> } | null>(null);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState<string | null>(null);

  // 打开目标变了就在渲染期对齐状态（React 官方模式），不在 effect 里补 setState。
  const openKey = `${fileId ?? 0}:${initialPage ?? 0}:${open ? 1 : 0}`;
  if (openKey !== resetKey) {
    setResetKey(openKey);
    setPage(Math.max(1, initialPage ?? 1));
    setPages(0);
    setError(null);
  }

  useEffect(() => {
    if (!open || fileId === null) return;
    let cancelled = false;
    (async () => {
      try {
        const signed = await fetchPreviewUrl(fileId);
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;
        const task = pdfjs.getDocument({ url: signed.url });
        taskRef.current = task;
        const doc = (await task.promise) as unknown as PdfDoc;
        if (cancelled || taskRef.current !== task) {
          void task.destroy();
          return;
        }
        docRef.current = doc;
        setPages(doc.numPages);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "指导书预览加载失败。");
      }
    })();
    return () => {
      cancelled = true;
      // pdfjs v6：destroy 挂在 loading task 上，解析出的 document 只有 cleanup。
      void taskRef.current?.destroy();
      taskRef.current = null;
      docRef.current = null;
    };
  }, [open, fileId, initialPage]);

  useEffect(() => {
    const doc = docRef.current;
    const canvas = canvasRef.current;
    if (!open || !doc || !canvas || pages === 0) return;
    let cancelled = false;
    (async () => {
      try {
        const pdfPage = await doc.getPage(Math.min(Math.max(1, page), pages));
        if (cancelled) return;
        const viewport = pdfPage.getViewport({ scale: 1.4 });
        const context = canvas.getContext("2d");
        if (!context) return;
        canvas.width = viewport.width;
        canvas.height = viewport.height;
        await pdfPage.render({ canvasContext: context, viewport }).promise;
      } catch {
        // destroy 与 render 竞态时 pdfjs 会抛取消错误：弹窗已关就不必再报。
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, page, pages]);

  return (
    <Modal
      title={`指导书预览${pages ? ` · 第 ${Math.min(page, pages)}/${pages} 页` : ""}`}
      open={open}
      onCancel={onClose}
      footer={
        <Space>
          <Button disabled={page <= 1 || pages === 0} onClick={() => setPage((p) => Math.max(1, p - 1))}>
            上一页
          </Button>
          <Typography.Text>{pages ? `${Math.min(page, pages)} / ${pages}` : "…"}</Typography.Text>
          <Button disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
            下一页
          </Button>
        </Space>
      }
      width={760}
      destroyOnHidden
    >
      {error ? (
        <Alert type="error" title="指导书预览打不开" description={error} showIcon />
      ) : (
        <div style={{ textAlign: "center", minHeight: 240 }}>
          <canvas ref={canvasRef} style={{ maxWidth: "100%", border: "1px solid var(--eelab-color-neutral-border-subtle)", borderRadius: 6 }} />
          {pages === 0 && !error ? <Typography.Text type="secondary">正在加载指导书…</Typography.Text> : null}
        </div>
      )}
    </Modal>
  );
}
