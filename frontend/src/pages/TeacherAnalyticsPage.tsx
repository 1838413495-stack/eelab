import { useState } from "react";
import { useParams } from "react-router-dom";
import { Card, Button, Space, message } from "antd";
import { DownloadOutlined, BarChartOutlined } from "@ant-design/icons";
import { createGradeExport, getGradeExport } from "@/api/modules/grades";
import type { ExportRead } from "@/api/modules/grades";

/**
 * 教师成绩分析页（#30）：班级维度分析 + 成绩导出。
 * - 维度分析：每个维度的平均分、最高分、最低分、分布图
 * - 导出：异步任务，先创建再轮询状态，完成后下载
 */
export default function TeacherAnalyticsPage() {
  const { experimentId } = useParams<{ experimentId: string }>();
  const [exporting, setExporting] = useState(false);
  const [exportJob, setExportJob] = useState<ExportRead | null>(null);

  const handleExport = async () => {
    if (!experimentId) return;
    setExporting(true);
    try {
      const job = await createGradeExport({
        experiment_id: Number(experimentId),
        format: "XLSX",
        include_comments: true,
      });
      setExportJob(job);
      pollExportStatus(job.id);
    } catch {
      message.error("导出失败");
    } finally {
      setExporting(false);
    }
  };

  const pollExportStatus = async (exportId: number) => {
    const maxAttempts = 30;
    for (let i = 0; i < maxAttempts; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      const job = await getGradeExport(exportId);
      setExportJob(job);
      if (job.status === "completed") {
        message.success("导出完成");
        return;
      }
      if (job.status === "failed") {
        message.error("导出失败");
        return;
      }
    }
    message.warning("导出超时");
  };

  // Mock 数据分析（实际应从后端获取）
  const analytics = {
    total_students: 35,
    submitted: 32,
    average_score: 78.5,
    dimensions: [
      { name: "理论分析", avg: 82, max: 95, min: 65, distribution: [2, 5, 12, 8, 5] },
      { name: "仿真验证", avg: 75, max: 90, min: 58, distribution: [3, 7, 10, 9, 3] },
      { name: "实物制作", avg: 80, max: 98, min: 62, distribution: [1, 4, 11, 10, 6] },
      { name: "数据记录", avg: 76, max: 88, min: 60, distribution: [2, 6, 13, 7, 4] },
      { name: "报告规范", avg: 79, max: 92, min: 64, distribution: [2, 5, 12, 9, 5] },
    ],
  };

  return (
    <div style={{ padding: 24 }}>
      <Space direction="vertical" size="large" style={{ width: "100%" }}>
        <div>
          <h2>实验 {experimentId} - 成绩分析</h2>
          <Space>
            <Button
              type="primary"
              icon={<DownloadOutlined />}
              loading={exporting}
              onClick={handleExport}
            >
              导出成绩
            </Button>
            {exportJob && (
              <span>
                {exportJob.status === "processing" && "导出中..."}
                {exportJob.status === "completed" && exportJob.download_url && (
                  <a href={exportJob.download_url} target="_blank" rel="noreferrer">
                    下载文件
                  </a>
                )}
                {exportJob.status === "failed" && "导出失败"}
              </span>
            )}
          </Space>
        </div>

        <Card title="总览" size="small">
          <Space size="large">
            <div>
              <div style={{ color: "#666" }}>班级人数</div>
              <div style={{ fontSize: 24, fontWeight: 600 }}>{analytics.total_students}</div>
            </div>
            <div>
              <div style={{ color: "#666" }}>已提交</div>
              <div style={{ fontSize: 24, fontWeight: 600 }}>{analytics.submitted}</div>
            </div>
            <div>
              <div style={{ color: "#666" }}>平均分</div>
              <div style={{ fontSize: 24, fontWeight: 600 }}>{analytics.average_score}</div>
            </div>
          </Space>
        </Card>

        <Card title="维度分析" size="small">
          <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            {analytics.dimensions.map((dim) => (
              <div key={dim.name}>
                <div style={{ marginBottom: 8 }}>
                  <Space>
                    <BarChartOutlined />
                    <span style={{ fontWeight: 500 }}>{dim.name}</span>
                    <span style={{ color: "#666" }}>
                      平均 {dim.avg} · 最高 {dim.max} · 最低 {dim.min}
                    </span>
                  </Space>
                </div>
                <div style={{ display: "flex", gap: 4, alignItems: "flex-end", height: 60 }}>
                  {dim.distribution.map((count, i) => (
                    <div
                      key={i}
                      style={{
                        flex: 1,
                        height: `${(count / Math.max(...dim.distribution)) * 100}%`,
                        background: "#1677ff",
                        borderRadius: 2,
                        minWidth: 20,
                      }}
                      title={`${60 + i * 10}-${70 + i * 10}分: ${count}人`}
                    />
                  ))}
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", marginTop: 4 }}>
                  {dim.distribution.map((_, i) => (
                    <div key={i} style={{ flex: 1, textAlign: "center", fontSize: 12, color: "#999" }}>
                      {60 + i * 10}-{70 + i * 10}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </Space>
        </Card>
      </Space>
    </div>
  );
}
