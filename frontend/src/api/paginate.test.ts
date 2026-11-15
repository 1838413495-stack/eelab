import { describe, expect, it } from "vitest";
import { collectAllPages, MAX_PAGE_SIZE } from "@/api/paginate";

interface Row {
  id: number;
}

const ids = (rows: { id: number }[]) => rows.map((row) => row.id);

describe("collectAllPages（列表必须取全，契约第 7 节）", () => {
  it("逐页收集到 total，最后一页不满也算取全", async () => {
    const rows = Array.from({ length: 7 }, (_, i) => ({ id: i + 1 }));
    const seen: Array<[number, number]> = [];
    const result = await collectAllPages<Row>(async (page, pageSize) => {
      seen.push([page, pageSize]);
      const start = (page - 1) * pageSize;
      return { items: rows.slice(start, start + pageSize), total: rows.length };
    }, { pageSize: 3 });

    expect(result).toEqual({ items: rows, total: 7, truncated: false });
    expect(seen).toEqual([[1, 3], [2, 3], [3, 3]]);
  });

  it("越界页返回空 items 即终止，不报错也不死循环", async () => {
    let calls = 0;
    const result = await collectAllPages<Row>(async (page) => {
      calls += 1;
      // total 说还有，但越界页给空 items（契约第 7 节），walker 认这个终止信号。
      return page > 2 ? { items: [], total: 99 } : { items: [{ id: page }], total: 99 };
    });

    expect(calls).toBe(3);
    expect(ids(result.items)).toEqual([1, 2]);
    expect(result.total).toBe(99);
    expect(result.truncated).toBe(true);
  });

  it("翻页期间列表位移造成重复条目时按 id 去重", async () => {
    const pages: Row[][] = [[{ id: 1 }, { id: 2 }], [{ id: 2 }, { id: 3 }], [{ id: 4 }, { id: 5 }]];
    const result = await collectAllPages<Row>(async (page) => ({
      items: pages[page - 1] ?? [],
      total: 5,
    }));

    expect(ids(result.items)).toEqual([1, 2, 3, 4, 5]);
    expect(result.truncated).toBe(false);
  });

  it("撞上轮数上限时标记 truncated，页面据此提示而不是静默少列", async () => {
    const rows = Array.from({ length: 500 }, (_, i) => ({ id: i + 1 }));
    const result = await collectAllPages<Row>(async (page, pageSize) => {
      const start = (page - 1) * pageSize;
      return { items: rows.slice(start, start + pageSize), total: rows.length };
    }, { pageSize: 100, maxPages: 3 });

    expect(result.items).toHaveLength(300);
    expect(result.total).toBe(500);
    expect(result.truncated).toBe(true);
  });

  it("page_size 夹进 1..100：越过上限后端直接 COMMON_VALIDATION_ERROR", async () => {
    const sizes: number[] = [];
    const empty = async () => ({ items: [] as Row[], total: 0 });
    await collectAllPages<Row>(async (_page, pageSize) => {
      sizes.push(pageSize);
      return empty();
    }, { pageSize: MAX_PAGE_SIZE * 5 });
    await collectAllPages<Row>(async (_page, pageSize) => {
      sizes.push(pageSize);
      return empty();
    }, { pageSize: 0 });

    expect(sizes).toEqual([MAX_PAGE_SIZE, 1]);
  });

  it("空列表只发一次请求", async () => {
    let calls = 0;
    const result = await collectAllPages<Row>(async () => {
      calls += 1;
      return { items: [], total: 0 };
    });

    expect(calls).toBe(1);
    expect(result).toEqual({ items: [], total: 0, truncated: false });
  });
});
