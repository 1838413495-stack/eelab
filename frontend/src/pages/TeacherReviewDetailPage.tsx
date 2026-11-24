import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Input,
  InputNumber,
  Modal,
  Row,
  Segmented,
  Select,
  Space,
  Steps,
  Typography,
} from "antd";
import { fetchExperimentTemplate } from "@/api/modules/experiments";
import { fetchReportVersion, REPORT_STATUS_LABEL, REPORT_STATUS_TONE, type ReportStatus } from "@/api/modules/reports";
import { listAllClasses, listAllClassStudents } from "@/api/modules/teaching";
import { formatDateTime } from "@/features/datetime";
import type { CommentVisibility } from "@/api/modules/reviews";
import type { EvidenceRecordRead, UncertaintyRecordRead } from "@/api/modules/aiReviews";
import {
  addComment,
  confirmReview,
  createBatch,
  getReviewDetail,
  publishBatch,
  resolveUncertainty,
  startReview,
  updateDimensionScores,
  type DimensionScoreUpdate,
  type TeacherDimensionScoreRead,
} from "@/api/modules/reviews";
import { ApiError } from "@/api/envelope";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import UncertaintyTags from "@/components/AiStateTag";
import ReportBody from "@/features/evidence/ReportBody";
import PdfPreview from "@/features/evidence/PdfPreview";
import { describeTarget, evidenceTarget, firstImageBlockId, type EvidenceTarget } from "@/features/evidence/locate";
import { useIdentity } from "@/hooks/useIdentity";
import {
  AI_DISCLAIMER,
  AI_TOTAL_WITHHELD_LABEL,
  evidenceKindLabel,
  evidenceSourceLabel,
  formatConfidence,
} from "@/features/aiState";
import {
  aiTotalLabel,
  confirmBlockers,
  dimensionScoreLabel,
  hasNeedsHumanReview,
} from "@/features/review";

/**
 * #29 批阅详情三栏：左 = AI 预评 + 证据 + 疑点处置，中 = 钉住版本的正文（单向定位高亮），
 * 右 = 教师决定（采用/修改/拒绝 + 必填理由、批语、闸门自检、确认与发布）。
 * AI 分数永远只是参考——每条 AI 结论旁都挂「仅供教师参考，不构成最终成绩」。
 */

/**
 * 对照阅读不丢上下文（#36）：两侧栏吸顶并各自滚动——正文滚到证据处时，
 * 疑点列表与评分面板仍在视野里，不需要来回翻页。
 */
const SIDE_COL: CSSProperties = {
  position: "sticky",
  top: 12,
  maxHeight: "calc(100vh - 96px)",
  overflowY: "auto",
  paddingBottom: 4,
};

/** 复核动线（#36）：五步固定顺序，当前步由真实状态推导，不靠手点。 */
const FLOW_STEPS = ["核对版本与提交", "处置高危疑点", "逐项评分", "闸门自检", "确认并发布"];

interface RowDraft {
  decision: "ACCEPT" | "EDIT" | "REJECT";
  score: string;
  reason: string;
}

function EvidenceChips({
  ids,
  byId,
  scope,
  onLocate,
}: {
  ids: number[] | undefined;
  byId: Map<number, EvidenceRecordRead>;
  scope?: number | string;
  onLocate: (ev: EvidenceRecordRead) => void;
}) {
  if (!ids?.length) return null;
  return (
    <Space size={4} wrap>
      {ids.map((id, index) =>
        byId.has(id) ? (
          <Button
            key={id}
            size="small"
            type="link"
            style={{ padding: "0 4px" }}
            title={`${evidenceSourceLabel(byId.get(id)!.source)} · ${evidenceKindLabel(byId.get(id)!.kind)}`}
            onClick={() => onLocate(byId.get(id)!)}
          >
            证 {scope == null ? "" : `${scope}-`}{index + 1}
          </Button>
        ) : null,
      )}
    </Space>
  );
}

export default function TeacherReviewDetailPage() {
  const { reportId: reportIdParam } = useParams();
  const reportId = Number(reportIdParam);
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();

  const startedRef = useRef(false);
  const [overrides, setOverrides] = useState<Record<number, Partial<RowDraft>>>({});
  const [saveError, setSaveError] = useState<string | null>(null);
  // 点过一次保存才做行级红框：刚进页就满屏 error 是吓唬人，不是校验。
  const [saveTouched, setSaveTouched] = useState(false);
  const [flash, setFlash] = useState<{ target: EvidenceTarget | null; nonce: number }>({ target: null, nonce: 0 });
  const [viewVersion, setViewVersion] = useState<number | null>(null);
  const [pdf, setPdf] = useState<{ fileId: number; page: number | null } | null>(null);
  const [resolveDraft, setResolveDraft] = useState<{ uncertainty: UncertaintyRecordRead; status: "ACCEPTED" | "OVERRIDDEN"; note: string } | null>(null);
  const [commentText, setCommentText] = useState("");
  const [commentVisibility, setCommentVisibility] = useState<CommentVisibility>("STUDENT");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmNote, setConfirmNote] = useState("");
  const [publishOpen, setPublishOpen] = useState(false);

  const detail = useQuery({
    queryKey: ["reviews", "detail", reportId],
    queryFn: () => getReviewDetail(reportId),
    enabled: Number.isFinite(reportId),
  });

  // 教师认识的是姓名不是内部 ID：与提交台同一口径，用在册名单把 student_id 换回姓名。
  const roster = useQuery({
    queryKey: ["teaching", "roster", "all"],
    queryFn: async ({ signal }) => {
      const classes = await listAllClasses(undefined, { signal });
      const lists = await Promise.all(
        classes.items.map((row) => listAllClassStudents(row.id, { signal })),
      );
      const map = new Map<number, { name: string; student_no: string | null }>();
      for (const list of lists) {
        for (const student of list.items) {
          map.set(student.student_id, { name: student.name, student_no: student.student_no });
        }
      }
      return map;
    },
  });

  // 进页即开会话：后端按教师幂等，重复进页拿回同一条进行中会话（断点续批复）。
  useEffect(() => {
    if (!detail.data || startedRef.current) return;
    startedRef.current = true;
    startReview(reportId, { mode: "FULL" })
      .then(() => queryClient.invalidateQueries({ queryKey: ["reviews", "detail", reportId] }))
      .catch(() => {
        // 报告不可批阅（已被确认/退回）时详情仍可读，不额外打断。
      });
  }, [detail.data, reportId, queryClient]);

  const ai = detail.data?.ai_result ?? null;
  const report = detail.data?.report ?? null;
  const pinnedVersion = ai?.report_version ?? null;
  const shownVersion = viewVersion ?? pinnedVersion;

  const body = useQuery({
    queryKey: ["reviews", "body", reportId, shownVersion],
    queryFn: () => fetchReportVersion(reportId, shownVersion as number),
    enabled: shownVersion !== null,
  });

  const template = useQuery({
    queryKey: ["experiments", detail.data?.report.experiment_id, "template"],
    queryFn: () => fetchExperimentTemplate(detail.data!.report.experiment_id),
    enabled: !!detail.data?.report.experiment_id,
  });

  const sectionLites = useMemo(() => {
    const sections = template.data?.sections ?? [];
    return [...sections]
      .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0))
      .map((s) => ({ key: s.key, title: s.title }));
  }, [template.data]);

  const evidences = useMemo(() => {
    const list = ai?.evidences ?? [];
    return new Map(list.map((ev) => [ev.id, ev]));
  }, [ai]);

  // 处置留痕只带 user_id（#16 契约）；是本人就用身份里的姓名，其他人不越权反查，退回 id。
  const identity = useIdentity();
  const resolverName = (userId: number | null): string | null => {
    if (userId == null) return null;
    const me = identity.data;
    return me && me.user_id === userId ? me.name : null;
  };

  // 教师行的基线从服务端派生（已存分 > AI 建议；AI 为 null 默认「修改」待填），
  // 本地只存覆盖项：保存成功后清空覆盖，界面自然回落到最新服务端态。
  const rowOf = (t: TeacherDimensionScoreRead): RowDraft => {
    const value = t.score ?? t.ai_score ?? "";
    const base: RowDraft = {
      decision: t.score === null ? (t.ai_score === null ? "EDIT" : "ACCEPT") : t.is_overridden ? "REJECT" : "ACCEPT",
      score: value === "" ? "" : String(value),
      reason: "",
    };
    return { ...base, ...overrides[t.dimension_id] };
  };

  const invalidateDetail = () => {
    queryClient.invalidateQueries({ queryKey: ["reviews", "detail", reportId] });
    queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] });
  };

  const locateEvidence = (ev: EvidenceRecordRead) => {
    let target = evidenceTarget(ev);
    if (target.kind === "page") {
      if (target.fileId !== null) setPdf({ fileId: target.fileId, page: target.page });
      else message.warning("这条指导书证据没有页码可跳。");
      return;
    }
    if (target.kind === "box" && target.blockId === null) {
      target = { ...target, blockId: firstImageBlockId(body.data?.content, ev.section_key) };
    }
    if (target.kind === "unsupported") {
      message.info("这条证据没有可用的正文落点。");
      return;
    }
    setFlash((f) => ({ target, nonce: f.nonce + 1 }));
  };

  const saveScores = useMutation({
    mutationFn: () => {
      const updates: DimensionScoreUpdate[] = (detail.data?.teacher_scores ?? []).map((t) => {
        const row = rowOf(t);
        return { dimension_id: t.dimension_id, score: row.score, reason: row.reason.trim() || undefined };
      });
      return updateDimensionScores(reportId, { scores: updates });
    },
    onSuccess: () => {
      setOverrides({});
      setSaveError(null);
      setSaveTouched(false);
      // PUT 只落维度分；总分在确认成绩时由后端加权算出并写死（#28 复核状态机），保存阶段不猜总分。
      message.success("评分已保存；总分在确认成绩后生成");
      invalidateDetail();
    },
    onError: (error) => {
      setSaveError(error instanceof ApiError ? error.message : "保存失败，重试一次。");
    },
  });

  const resolve = useMutation({
    mutationFn: (draft: { id: number; status: "ACCEPTED" | "OVERRIDDEN"; note: string }) =>
      resolveUncertainty(reportId, draft.id, { status: draft.status, note: draft.note.trim() || undefined }),
    onSuccess: () => {
      setResolveDraft(null);
      message.success("疑点已处置。");
      invalidateDetail();
    },
    onError: (error) => message.error(error instanceof ApiError ? error.message : "处置失败。"),
  });

  const comment = useMutation({
    mutationFn: () =>
      addComment(reportId, { content: commentText.trim(), visibility: commentVisibility }),
    onSuccess: () => {
      setCommentText("");
      message.success("批语已添加。");
      invalidateDetail();
    },
    onError: (error) => message.error(error instanceof ApiError ? error.message : "批语保存失败。"),
  });

  const confirm = useMutation({
    mutationFn: () => confirmReview(reportId, { note: confirmNote.trim() || undefined }),
    onSuccess: () => {
      setConfirmOpen(false);
      message.success("成绩已确认。发布前学生看不到这条成绩。");
      invalidateDetail();
    },
    onError: (error) => message.error(error instanceof ApiError ? error.message : "确认被闸门拦下。"),
  });

  const publish = useMutation({
    mutationFn: async () => {
      const batch = await createBatch(
        { experiment_id: detail.data!.report.experiment_id, report_ids: [reportId] },
        `pub-${reportId}-${Date.now()}`,
      );
      return publishBatch(batch.id);
    },
    onSuccess: () => {
      setPublishOpen(false);
      message.success("成绩已发布，学生端可见。");
      invalidateDetail();
    },
    onError: (error) => message.error(error instanceof ApiError ? error.message : "发布失败。"),
  });

  if (!Number.isFinite(reportId)) {
    return (
      <>
        <PageHeader title="批阅详情" />
        <Card className="eelab-panel">
          <Empty description="报告编号不对，回队列重新进入。">
            <Button type="primary" onClick={() => navigate("/teacher")}>
              返回队列
            </Button>
          </Empty>
        </Card>
      </>
    );
  }

  return (
    <RequestState query={detail}>
      {(data) => {
        const gate = data.gate;
        const blockers = confirmBlockers(gate);
        const review = data.review;
        const confirmed = review?.status === "CONFIRMED";
        const stale = gate.ai_result_stale;
        const aiTotal = ai ? aiTotalLabel(ai.scores ?? [], ai.suggested_total_score ?? null) : null;
        const student = report?.student_id == null ? undefined : roster.data?.get(report.student_id);
        // 名册取数中/失败时不能伪装成"这名学生没名字"：给可区分的口径与重试。
        const studentLabel = student
          ? `${student.name}（${student.student_no ?? "无学号"}）`
          : roster.isPending
            ? "名单载入中…"
            : roster.isError
              ? `学生 #${report?.student_id ?? "—"}（名单加载失败）`
              : `学生 #${report?.student_id ?? "—"}`;
        const undecided = (data.teacher_scores ?? []).filter((t) => rowOf(t).score === "").length;
        const unresolvedHigh = (ai?.uncertainties ?? []).filter(
          (u) => u.status === "UNRESOLVED" && u.severity === "HIGH",
        ).length;
        const flowDone = [!stale, unresolvedHigh === 0, undecided === 0, blockers.length === 0, confirmed];
        const firstOpen = flowDone.findIndex((done) => !done);

        return (
          <>
            <PageHeader
              title={`批阅 · ${studentLabel}`}
              status={
                <StatusTag tone={REPORT_STATUS_TONE[(report?.status ?? "AWAITING_REVIEW") as ReportStatus] ?? "neutral"}>
                  {REPORT_STATUS_LABEL[(report?.status ?? "AWAITING_REVIEW") as ReportStatus] ?? report?.status}
                </StatusTag>
              }
              description="AI 只给建议分与疑点，最终成绩由你确认后发布。"
            />
            <Steps
              size="small"
              current={firstOpen === -1 ? flowDone.length : firstOpen}
              items={FLOW_STEPS.map((title) => ({ title }))}
              style={{ marginBottom: 16 }}
            />
            <Row gutter={12}>
            <Col span={6}>
              <div style={SIDE_COL}>
              <Card
                size="small"
                title="AI 预评 · 证据"
                style={{ marginBottom: 12 }}
                extra={<Typography.Text type="secondary" style={{ fontSize: 12 }}>{AI_DISCLAIMER}</Typography.Text>}
              >
                {stale ? (
                  <Alert
                    type="warning"
                    showIcon
                    style={{ marginBottom: 8 }}
                    title={`AI 预评基于 v${ai?.report_version ?? "?"}，学生已重交到 v${report?.submitted_version ?? "?"}。`}
                    description="确认前需按新版重跑 AI 评阅；本页数字只作历史参考。"
                  />
                ) : null}
                <Descriptions size="small" column={1} style={{ marginBottom: 8 }}>
                  <Descriptions.Item label="报告">#{report?.report_id} · {report?.title}</Descriptions.Item>
                  <Descriptions.Item label="学生">
                    {studentLabel}
                    {roster.isError ? (
                      <Button size="small" type="link" onClick={() => roster.refetch()}>
                        重试载入名单
                      </Button>
                    ) : null}
                  </Descriptions.Item>
                  <Descriptions.Item label="AI 建议总分">
                    {aiTotal
                      ? aiTotal
                      : hasNeedsHumanReview(ai?.scores ?? [])
                        ? <StatusTag tone="warning">{AI_TOTAL_WITHHELD_LABEL}</StatusTag>
                        : <Typography.Text type="secondary">未给总分</Typography.Text>}
                  </Descriptions.Item>
                </Descriptions>
                {(ai?.scores ?? []).map((s, dimIndex) => {
                  const evidenceIds = s.evidence_ids ?? [];
                  const uncertaintyIds = s.uncertainty_ids ?? [];
                  return (
                    <div key={s.dimension_id} style={{ border: "1px solid var(--eelab-color-neutral-border-subtle)", borderRadius: 8, padding: "8px 10px", marginBottom: 8 }}>
                      <Space style={{ width: "100%", justifyContent: "space-between" }}>
                        <Typography.Text strong>维度 {dimIndex + 1}</Typography.Text>
                        {s.verdict === "NEEDS_HUMAN_REVIEW" ? (
                          <StatusTag tone="warning">{dimensionScoreLabel(s.score, s.verdict)}</StatusTag>
                        ) : (
                          <Typography.Text>AI {dimensionScoreLabel(s.score, s.verdict)}{s.score !== null ? " 分" : ""}</Typography.Text>
                        )}
                      </Space>
                      {s.rationale ? (
                        <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "4px 0" }}>
                          {s.rationale}
                        </Typography.Paragraph>
                      ) : null}
                      <Space size={4} wrap>
                        {s.confidence ? <Typography.Text type="secondary" style={{ fontSize: 12 }}>置信度 {formatConfidence(s.confidence)}</Typography.Text> : null}
                        <EvidenceChips ids={evidenceIds} byId={evidences} scope={dimIndex + 1} onLocate={locateEvidence} />
                        {!evidenceIds.length && !uncertaintyIds.length ? (
                          <StatusTag tone="warning">缺引用</StatusTag>
                        ) : null}
                      </Space>
                    </div>
                  );
                })}
              </Card>

              <Card size="small" title={`疑点（未处置 ${(ai?.uncertainties ?? []).filter((u) => u.status === "UNRESOLVED").length}）`}>
                {(ai?.uncertainties ?? []).length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有疑点" /> : null}
                {(ai?.uncertainties ?? []).map((u) => (
                  <div key={u.id} style={{ border: "1px solid var(--eelab-color-neutral-border-subtle)", borderRadius: 8, padding: "8px 10px", marginBottom: 8 }}>
                    <UncertaintyTags uncertainty={u} resolverLabel={resolverName(u.resolved_by)} />
                    <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "4px 0" }}>
                      {u.reason}
                    </Typography.Paragraph>
                    <Space size={4} wrap>
                      {u.evidence_id && evidences.has(u.evidence_id) ? (
                        <Button size="small" type="link" style={{ padding: "0 4px" }} onClick={() => locateEvidence(evidences.get(u.evidence_id!)!)}>
                          看证据
                        </Button>
                      ) : null}
                      {u.status === "UNRESOLVED" ? (
                        <>
                          <Button size="small" onClick={() => setResolveDraft({ uncertainty: u, status: "ACCEPTED", note: "" })}>
                            采信
                          </Button>
                          <Button size="small" onClick={() => setResolveDraft({ uncertainty: u, status: "OVERRIDDEN", note: "" })}>
                            改判
                          </Button>
                        </>
                      ) : null}
                    </Space>
                  </div>
                ))}
              </Card>
              </div>
            </Col>

            <Col span={11}>
              <Card
                size="small"
                title={
                  <Space>
                    报告正文
                    <Select
                      size="small"
                      aria-label="报告版本切换"
                      style={{ width: 110 }}
                      value={shownVersion ?? undefined}
                      onChange={(v) => setViewVersion(v)}
                      options={Array.from({ length: report?.submitted_version ?? 1 }, (_, i) => ({
                        value: i + 1,
                        label: `v${i + 1}${i + 1 === pinnedVersion ? " · AI钉住" : ""}${i + 1 === report?.submitted_version ? " · 最新" : ""}`,
                      }))}
                    />
                  </Space>
                }
                extra={
                  flash.target ? (
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      定位：{describeTarget({} as EvidenceRecordRead, flash.target)}
                    </Typography.Text>
                  ) : null
                }
              >
                {/* 模板没到手时章节锚点会静默退化：明说并给重试，别让教师以为正文缺章节。 */}
                {template.isError ? (
                  <Alert
                    type="warning"
                    showIcon
                    style={{ marginBottom: 8 }}
                    title="章节模板加载失败，证据定位与章节标题可能不完整"
                    action={
                      <Button size="small" onClick={() => template.refetch()}>
                        重试
                      </Button>
                    }
                  />
                ) : null}
                <RequestState query={body}>
                  {({ content }) => (
                    <ReportBody content={content} template={sectionLites} target={flash.target} flashNonce={flash.nonce} />
                  )}
                </RequestState>
              </Card>
            </Col>

            <Col span={7}>
              <div style={SIDE_COL}>
              <Card
                size="small"
                title="教师决定"
                extra={
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    总分 {review?.total_score ?? "待确认成绩"}
                  </Typography.Text>
                }
                style={{ marginBottom: 12 }}
              >
                {(data.teacher_scores ?? []).map((t) => {
                  const row = rowOf(t);
                  const max = Number(t.max_score ?? 100);
                  const locked = row.decision === "ACCEPT" && t.ai_score !== null;
                  const needReason = row.decision !== "ACCEPT" || t.ai_score === null;
                  // 点过保存后，缺分/缺理由的行才标红：定位到具体维度，不靠一条全局 toast。
                  const scoreMissing = saveTouched && row.score === "";
                  const reasonMissing = saveTouched && needReason && !row.reason.trim();
                  const patch = (next: Partial<RowDraft>) =>
                    setOverrides((prev) => ({ ...prev, [t.dimension_id]: { ...row, ...prev[t.dimension_id], ...next } }));
                  return (
                    <div key={t.dimension_id} style={{ border: "1px solid var(--eelab-color-neutral-border-subtle)", borderRadius: 8, padding: "8px 10px", marginBottom: 8 }}>
                      <Space style={{ width: "100%", justifyContent: "space-between" }}>
                        <Typography.Text strong>{t.name}</Typography.Text>
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          AI：{dimensionScoreLabel(t.ai_score, t.verdict)} / {max}
                        </Typography.Text>
                      </Space>
                      <div style={{ marginTop: 6 }}>
                        <Segmented
                          size="small"
                          value={row.decision}
                          disabled={confirmed}
                          onChange={(v) => {
                            const decision = v as RowDraft["decision"];
                            if (decision === "ACCEPT") patch({ decision, score: t.ai_score ?? "" });
                            else if (decision === "REJECT") patch({ decision, score: "" });
                            else patch({ decision });
                          }}
                          options={[
                            { value: "ACCEPT", label: "采用", disabled: t.ai_score === null },
                            { value: "EDIT", label: "修改" },
                            { value: "REJECT", label: "拒绝" },
                          ]}
                        />
                      </div>
                      <Space style={{ marginTop: 6 }} wrap>
                        <InputNumber
                          size="small"
                          aria-label={`${t.name} 维度打分`}
                          min={0}
                          max={max}
                          step={0.5}
                          value={row.score === "" ? null : Number(row.score)}
                          disabled={confirmed || locked}
                          status={scoreMissing ? "error" : undefined}
                          onChange={(v) => patch({ score: v === null ? "" : String(v) })}
                          style={{ width: 90 }}
                        />
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          满分 {max}
                        </Typography.Text>
                      </Space>
                      {needReason ? (
                        <Input
                          size="small"
                          aria-label={`${t.name} 给分理由`}
                          style={{ marginTop: 6 }}
                          placeholder="偏离 AI 建议或 AI 未给分：理由必填"
                          value={row.reason}
                          disabled={confirmed}
                          status={reasonMissing ? "error" : undefined}
                          onChange={(e) => patch({ reason: e.target.value })}
                        />
                      ) : null}
                      {reasonMissing ? (
                        <Typography.Text type="danger" style={{ fontSize: 12, display: "block", marginTop: 4 }}>
                          这条维度需要填写给分理由
                        </Typography.Text>
                      ) : null}
                    </div>
                  );
                })}
                {saveError ? <Alert type="error" showIcon title={saveError} style={{ marginBottom: 8 }} /> : null}
                <Space wrap>
                  <Button
                    onClick={() => {
                      setSaveTouched(true);
                      const missingScore = (data.teacher_scores ?? []).filter((t) => rowOf(t).score === "");
                      if (missingScore.length > 0) {
                        message.warning(`还有 ${missingScore.length} 个维度没填分数：补齐标红处再保存。`);
                        return;
                      }
                      const missingReason = (data.teacher_scores ?? []).filter((t) => {
                        const row = rowOf(t);
                        const need = row.decision !== "ACCEPT" || t.ai_score === null;
                        return need && !row.reason.trim();
                      });
                      if (missingReason.length > 0) {
                        message.warning(`还有 ${missingReason.length} 个维度缺给分理由：偏离 AI 建议或 AI 未给分时理由必填。`);
                        return;
                      }
                      saveScores.mutate();
                    }}
                    loading={saveScores.isPending}
                    disabled={confirmed}
                  >
                    保存评分
                  </Button>
                  <Button
                    type="primary"
                    disabled={confirmed || blockers.length > 0}
                    onClick={() => setConfirmOpen(true)}
                  >
                    确认成绩
                  </Button>
                  {confirmed ? (
                    <Button onClick={() => setPublishOpen(true)}>发布成绩</Button>
                  ) : null}
                </Space>
                {blockers.length > 0 && !confirmed ? (
                  <ul style={{ marginTop: 8, paddingLeft: 18, marginBottom: 0 }}>
                    {blockers.map((b) => (
                      <li key={b}>
                        <Typography.Text type="warning" style={{ fontSize: 12 }}>
                          {b}
                        </Typography.Text>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </Card>

              <Card size="small" title="批语">
                {(data.comments ?? []).map((c) => (
                  <div key={c.id} style={{ borderBottom: "1px dashed var(--eelab-color-neutral-border-subtle)", padding: "6px 0" }}>
                    <Space size={6}>
                      <StatusTag tone={c.visibility === "STUDENT" ? "processing" : "neutral"}>
                        {c.visibility === "STUDENT" ? "学生会看到" : "仅教师可见"}
                      </StatusTag>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {formatDateTime(c.created_at)}
                      </Typography.Text>
                    </Space>
                    <Typography.Paragraph style={{ margin: "2px 0 0" }}>{c.content}</Typography.Paragraph>
                  </div>
                ))}
                <Space orientation="vertical" style={{ width: "100%", marginTop: 8 }}>
                  <Input.TextArea rows={2} aria-label="批语内容" value={commentText} onChange={(e) => setCommentText(e.target.value)} placeholder="给学生或自己的批语…" disabled={confirmed} />
                  <Space>
                    <Select
                      size="small"
                      aria-label="批语可见性"
                      style={{ width: 130 }}
                      value={commentVisibility}
                      onChange={setCommentVisibility}
                      disabled={confirmed}
                      options={[
                        { value: "STUDENT", label: "学生可见" },
                        { value: "TEACHER_ONLY", label: "仅教师可见" },
                      ]}
                    />
                    <Button size="small" loading={comment.isPending} disabled={confirmed || !commentText.trim()} onClick={() => comment.mutate()}>
                      添加
                    </Button>
                  </Space>
                </Space>
              </Card>

              <Card size="small" style={{ marginTop: 12 }}>
                <Space wrap>
                  <Typography.Text type="secondary">
                    提交于 {formatDateTime(report?.submitted_at)}
                  </Typography.Text>
                  <Button
                    size="small"
                    onClick={() => {
                      // overrides 是尚未落库的本地改动；非空就拦一次，别让人点了返回才发现分没保存。
                      if (Object.keys(overrides).length > 0 && !confirmed) {
                        modal.confirm({
                          title: "还有未保存的评分改动",
                          content: "离开会丢失这些改动。要先「保存评分」再返回吗？",
                          okText: "仍要离开",
                          okButtonProps: { danger: true },
                          cancelText: "留下继续",
                          onOk: () => navigate("/teacher"),
                        });
                        return;
                      }
                      navigate("/teacher");
                    }}
                  >
                    返回队列
                  </Button>
                </Space>
              </Card>
              </div>
            </Col>

            <Modal
              title={resolveDraft?.status === "ACCEPTED" ? "采信这条疑点" : "改判这条疑点"}
              open={resolveDraft !== null}
              okText="提交处置"
              confirmLoading={resolve.isPending}
              onOk={() =>
                resolveDraft &&
                resolve.mutate({ id: resolveDraft.uncertainty.id, status: resolveDraft.status, note: resolveDraft.note })
              }
              onCancel={() => setResolveDraft(null)}
            >
              {resolveDraft ? (
                <Space orientation="vertical" style={{ width: "100%" }}>
                  <Typography.Text>{resolveDraft.uncertainty.reason}</Typography.Text>
                  <Input.TextArea
                    rows={2}
                    aria-label="疑点处置说明"
                    placeholder="处置说明（可选，会追加到疑点理由里）"
                    value={resolveDraft.note}
                    onChange={(e) => setResolveDraft({ ...resolveDraft, note: e.target.value })}
                  />
                </Space>
              ) : null}
            </Modal>

            <Modal
              title="确认成绩"
              open={confirmOpen}
              okText="确认"
              confirmLoading={confirm.isPending}
              onOk={() => confirm.mutate()}
              onCancel={() => setConfirmOpen(false)}
            >
              <Space orientation="vertical" style={{ width: "100%" }}>
                <Typography.Text>确认后本份进入不可编辑状态；学生要等成绩发布才能看到。</Typography.Text>
                <Input.TextArea rows={2} aria-label="确认成绩总评" placeholder="总评（可选）" value={confirmNote} onChange={(e) => setConfirmNote(e.target.value)} />
              </Space>
            </Modal>

            <Modal
              title="发布成绩"
              open={publishOpen}
              okText="发布"
              confirmLoading={publish.isPending}
              onOk={() => publish.mutate()}
              onCancel={() => setPublishOpen(false)}
            >
              <Typography.Text>把这份已确认的成绩做成发布批次并立即生效，学生端成绩反馈随即可见。</Typography.Text>
            </Modal>

            <PdfPreview
              fileId={pdf?.fileId ?? null}
              initialPage={pdf?.page ?? null}
              open={pdf !== null}
              onClose={() => setPdf(null)}
            />
          </Row>
          </>
        );
      }}
    </RequestState>
  );
}
