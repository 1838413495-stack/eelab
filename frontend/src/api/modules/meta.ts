import { request } from "@/api/client";
import type { components } from "@/api/types/openapi";

export type MetaInfo = components["schemas"]["MetaInfo"];

/** 已挂载模块清单：布局底部用它判断"后端在线但本模块还没实现"。 */
export function fetchMeta(): Promise<MetaInfo> {
  return request<MetaInfo>({ path: "/meta" });
}
