import { useQuery } from "@tanstack/react-query";
import { Button, Card, Skeleton, Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { Link, useParams } from "react-router-dom";
import {
  fetchExperimentDetail,
  fetchExperimentTemplate,
  listExperimentMaterials,
  MATERIAL_KIND_LABEL,
  SECTION_ANSWER_TYPE_LABEL,
  type TemplateSectionRead,
} from "@/api/modules/experiments";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { formatDue } from "@/features/studentTasks";

function formatSize(bytes: number | null): string {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

const sectionColumns: ColumnsType<TemplateSectionRead> = [
  {
    title: "章节",
    key: "title",
    render: (_, section) => (
      <Space orientation="vertical" size={2}>
        <Typography.Text strong>{section.title}</Typography.Text>
        {section.guidance ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {section.guidance}
          </Typography.Text>
        ) : null}
      </Space>
    ),
  },
  {
    title: "作答类型",
    key: "answer_type",
    width: 130,
    render: (_, section) => SECTION_ANSWER_TYPE_LABEL[section.answer_type],
  },
  {
    title: "是否必要",
    key: "required",
    width: 110,
    render: (_, section) =>
      section.required ? <Tag color="purple">必要</Tag> : <Tag>可选</Tag>,
  },
];

/**
 * #21 实验要求查看视图：详情 + 生效模板章节 + 素材。
 * 报告尚未创建（或学生只想先读要求）时的落点，不含编辑能力——撰写归 #22–#24。
 */
export default function StudentExperimentRequirements() {
  const { experimentId } = useParams();
  const id = Number(experimentId);
  const validId = Number.isInteger(id) && id > 0;

  const detail = useQuery({
    queryKey: ["experiments", "detail", id],
    queryFn: ({ signal }) => fetchExperimentDetail(id, signal),
    enabled: validId,
  });
  const template = useQuery({
    queryKey: ["experiments", "template", id],
    queryFn: ({ signal }) => fetchExperimentTemplate(id, signal),
    // 详情没放行（未下发 403 / 不存在 404）就不再打后面两个请求：叠三层错误框只会淹掉真正的那句提示。
    enabled: validId && detail.data != null,
  });
  const materials = useQuery({
    queryKey: ["experiments", "materials", id],
    queryFn: ({ signal }) => listExperimentMaterials(id, {}, signal),
    enabled: validId && detail.data != null,
  });

  const head = (
    <PageHeader
      title="实验要求"
      description="教师下发的要求、报告模板与素材；报告撰写与提交在报告页进行。"
      extra={
        <Link to="/student">
          <Button size="small" type="link">
            返回任务列表
          </Button>
        </Link>
      }
    />
  );

  if (!validId) {
    return (
      <>
        {head}
        <Card className="eelab-panel">
          <Typography.Text type="secondary">实验编号无效，请从任务列表进入。</Typography.Text>
        </Card>
      </>
    );
  }

  if (detail.isPending) {
    return (
      <>
        {head}
        <Card className="eelab-panel">
          <Skeleton active paragraph={{ rows: 4 }} />
        </Card>
      </>
    );
  }

  if (detail.isError) {
    return (
      <>
        {head}
        <RequestState query={detail}>{() => null}</RequestState>
      </>
    );
  }

  return (
    <>
      {head}
      <Space orientation="vertical" size={16} style={{ width: "100%" }}>
        <RequestState query={detail}>
          {(exp) => {
            const due = formatDue(exp.due_at);
            return (
              <Card
                className="eelab-panel"
                title={
                  <Space>
                    <Typography.Text strong>{exp.title}</Typography.Text>
                    <StatusTag tone={exp.status === "PUBLISHED" ? "processing" : "neutral"}>
                      {exp.status === "PUBLISHED" ? "已下发 · 进行中" : "未下发"}
                    </StatusTag>
                  </Space>
                }
              >
                <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                  <Space size={24} wrap>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      截止 {due.date}
                      {due.sub ? ` · ${due.sub}` : ""}
                    </Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      满分 {exp.max_score}
                    </Typography.Text>
                  </Space>
                  {exp.summary ? <Typography.Paragraph>{exp.summary}</Typography.Paragraph> : null}
                  {exp.description ? (
                    <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
                      {exp.description}
                    </Typography.Paragraph>
                  ) : null}
                </Space>
              </Card>
            );
          }}
        </RequestState>

        <RequestState query={template}>
          {(tpl) => (
            <Card
              className="eelab-panel"
              title={
                <Space>
                  <Typography.Text strong>报告要求</Typography.Text>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {tpl.name} · v{tpl.version}
                  </Typography.Text>
                </Space>
              }
            >
              <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                {tpl.instructions ? (
                  <Typography.Paragraph style={{ marginBottom: 0 }}>
                    {tpl.instructions}
                  </Typography.Paragraph>
                ) : null}
                <Table<TemplateSectionRead>
                  size="small"
                  rowKey={(section) => section.id ?? section.key}
                  pagination={false}
                  dataSource={tpl.sections}
                  columns={sectionColumns}
                  locale={{ emptyText: "该实验暂未确认报告模板" }}
                />
              </Space>
            </Card>
          )}
        </RequestState>

        <RequestState query={materials}>
          {(page) => (
            <Card className="eelab-panel" title="实验素材">
              {page.items.length === 0 ? (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  暂无素材
                </Typography.Text>
              ) : (
                <Space orientation="vertical" size={8} style={{ width: "100%" }}>
                  {page.items.map((material) => (
                    <Space
                      key={material.id}
                      style={{ width: "100%", justifyContent: "space-between" }}
                      wrap
                    >
                      <Space>
                        <StatusTag tone="neutral">
                          {MATERIAL_KIND_LABEL[material.kind] ?? material.kind}
                        </StatusTag>
                        <Typography.Text>{material.title}</Typography.Text>
                      </Space>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {material.file_name ?? "—"} · {formatSize(material.size_bytes)}
                      </Typography.Text>
                    </Space>
                  ))}
                </Space>
              )}
            </Card>
          )}
        </RequestState>

      </Space>
    </>
  );
}
