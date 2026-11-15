/**
 * 全站统一时间口径：本地时区 `YYYY-MM-DD HH:mm`（24 小时制、不带秒）。
 * 三端混用「11/21 07:59 / 2026-11-13 20:00:00 / 2026-11-13 12:00」会让师生误读先后与版本，
 * 新页面一律走这两个函数，不要再就地 toLocaleString。
 */

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 只要日期的场合（截止日、确认日）：从统一口径截前 10 位；空值保持「未设置/—」由调用方处理。 */
export function formatDate(value: string | null | undefined): string {
  const full = formatDateTime(value);
  return full === "—" ? full : full.slice(0, 10);
}
