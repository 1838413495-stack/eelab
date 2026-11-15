import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/envelope";
import {
  fetchReportDetail,
  isParseActive,
  reparseReport,
  type ReportDetailOut,
} from "@/api/modules/reports";

export const PARSE_POLL_MS = 2_000;

/**
 * 解析轮询节奏：SUBMITTED/PARSING 期间持续刷新，终局即停。
 * 网络类错误不停（下一 tick 即断线恢复）；403/404 是权限/不存在，空转无意义。
 */
export function parsePollDelay(
  data: ReportDetailOut | undefined,
  error: unknown,
): number | false {
  if (error instanceof ApiError && (error.httpStatus === 403 || error.httpStatus === 404)) {
    return false;
  }
  if (data && !isParseActive(data.status)) return false;
  return PARSE_POLL_MS;
}

/** #32 解析进度：详情轮询 + 教师/管理员 reparse 重试；学生只读。 */
export function useReportParseProgress(reportId: number | null) {
  const queryClient = useQueryClient();

  const detail = useQuery({
    queryKey: ["reports", "detail", reportId],
    queryFn: ({ signal }) => fetchReportDetail(reportId as number, signal),
    enabled: reportId != null,
    refetchInterval: (query) => parsePollDelay(query.state.data, query.state.error),
  });

  const reparse = useMutation({
    mutationFn: () => reparseReport(reportId as number),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["reports"] }),
  });

  const data = detail.data;
  const status = data?.status;
  // 解析走到终局后列表行不能继续显示"解析中"：详情与列表是两个 query，靠这里对齐。
  useEffect(() => {
    if (reportId != null && status && !isParseActive(status)) {
      void queryClient.invalidateQueries({ queryKey: ["reports", "list"] });
    }
  }, [reportId, status, queryClient]);

  const openAnomalies = (data?.anomalies ?? []).filter((item) => item.status === "OPEN");
  return {
    detail,
    reparse,
    parsing: data ? isParseActive(data.status) : false,
    parseFailed: openAnomalies.some((item) => item.kind === "PARSE_FAILED"),
    openAnomalies,
  };
}
