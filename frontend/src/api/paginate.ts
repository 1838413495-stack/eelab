import type { PageData } from "@/api/types/draft";

/** 契约第 7 节：page_size 允许 1..100，超过上限后端直接 COMMON_VALIDATION_ERROR，walker 必须夹在区间内。 */
export const MAX_PAGE_SIZE = 100;
/** 轮数兜底：每页 100 条时够取 2000 条，再多说明数据面异常，宁可标记截断也不要无界翻页。 */
export const MAX_PAGES = 20;

export type PagedFetcher<T> = (
  page: number,
  pageSize: number,
  signal?: AbortSignal,
) => Promise<Pick<PageData<T>, "items" | "total">>;

export interface Collected<T> {
  items: T[];
  total: number;
  /** 没取全（撞上轮数上限或 total 在翻页间涨过）：页面要显式说明，不能让学生以为任务只有这些。 */
  truncated: boolean;
}

function identityOf(item: unknown): string | number | null {
  if (typeof item !== "object" || item === null) return null;
  const record = item as { id?: unknown; experiment_id?: unknown };
  const value = record.id ?? record.experiment_id;
  return typeof value === "number" || typeof value === "string" ? value : null;
}

/**
 * 逐页收集一个列表的全部条目：单页请求只会拿到第 1 页，第二页之后的任务与报告
 * 在学生端会凭空消失或被误判成"尚未创建"（#21 复核）。
 * 终止条件是契约第 7 节的两条性质——越界页返回空 items、total 是过滤后总数；
 * 翻页期间别人提交会让 total 变大，所以按 id 去重后以"取到空页"收尾，而不是死算页数。
 */
export async function collectAllPages<T>(
  fetchPage: PagedFetcher<T>,
  options: { pageSize?: number; maxPages?: number; signal?: AbortSignal } = {},
): Promise<Collected<T>> {
  const requested = options.pageSize ?? MAX_PAGE_SIZE;
  const pageSize = Math.min(Math.max(Math.trunc(requested) || 1, 1), MAX_PAGE_SIZE);
  const maxPages = options.maxPages ?? MAX_PAGES;
  const items: T[] = [];
  const seen = new Set<string | number>();
  let total = 0;

  for (let page = 1; page <= maxPages; page += 1) {
    const result = await fetchPage(page, pageSize, options.signal);
    total = result.total;
    for (const item of result.items) {
      const key = identityOf(item);
      if (key !== null) {
        if (seen.has(key)) continue;
        seen.add(key);
      }
      items.push(item);
    }
    const complete = items.length >= total;
    if (result.items.length === 0 || complete) {
      return { items, total: Math.max(total, items.length), truncated: !complete };
    }
  }
  return { items, total, truncated: items.length < total };
}
