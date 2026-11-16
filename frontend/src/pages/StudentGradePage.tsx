import { useParams } from "react-router-dom";
import { Card, Progress, Space, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import RequestState from "@/components/RequestState";
import { getStudentGrade } from "@/api/modules/grades";

/**
 * 学生成绩反馈页（#25）。
 * 展示维度得分、总分、教师评语；AI 建议分与置信度不出现（#41 §4.1）。
 */
export default function StudentGradePage() {
  const { experimentId } = useParams();
  const grade = useQuery({
    queryKey: ["grades", "student", experimentId],
    queryFn: ({ signal }) => getStudentGrade(Number(experimentId), signal),
    enabled: Number.isFinite(Number(experimentId)),
  });

  return (
    <Space orientation="vertical" size={16} style={{ width: "100%", maxWidth: 720, margin: "0 auto" }}>
      <RequestState query={grade}>
        {(data) => (
          <>
            <Card title="成绩反馈">
              <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                <Typography.Text type="secondary">
                  实验 {data.experiment_id} · 课程 {data.course_id}
                </Typography.Text>
                <div style={{ fontSize: 32, fontWeight: 600, color: "var(--eelab-color-brand-primary)" }}>
                  {data.total_score}{" "}
                  <Typography.Text type="secondary" style={{ fontSize: 16 }}>
                    / 100
                  </Typography.Text>
                </div>
              </Space>
            </Card>

            <Card title="维度得分">
              <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                {(data.dimensions ?? []).map((d) => (
                  <div key={d.key}>
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                      <Typography.Text strong>{d.name}</Typography.Text>
                      <Typography.Text type="secondary">权重 {d.weight_percent}%</Typography.Text>
                    </div>
                    <Progress
                      percent={Math.round((Number(d.score) / Number(d.max_score ?? 100)) * 100)}
                      steps={10}
                      strokeColor="var(--eelab-color-brand-primary)"
                    />
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {d.score} / {d.max_score ?? "—"}
                    </Typography.Text>
                  </div>
                ))}
              </Space>
            </Card>

            {(data.comments ?? []).length > 0 && (
              <Card title="教师评语">
                <Space orientation="vertical" size={8}>
                  {(data.comments ?? []).map((c, i) => (
                    <Typography.Text key={i}>{c.content}</Typography.Text>
                  ))}
                </Space>
              </Card>
            )}

            <Typography.Text type="secondary" style={{ fontSize: 12, textAlign: "center" }}>
              AI 建议分与置信度不向学生展示（#41 §4.1）
            </Typography.Text>
          </>
        )}
      </RequestState>
    </Space>
  );
}
