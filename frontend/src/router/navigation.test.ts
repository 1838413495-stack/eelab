// @vitest-environment jsdom
import { matchRoutes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { router } from "@/router";
import { ROLE_MENU } from "@/router/navigation";

/**
 * 侧栏菜单项与路由表必须同源：菜单 key 直接交给 navigate，
 * 少一条路由就落成 404 页面（成绩分析入口曾经只注册了 analytics/:experimentId）。
 */
const MENU_KEYS = Object.entries(ROLE_MENU).flatMap(([role, entries]) =>
  entries.map((entry) => `${role}:${entry.key}`),
);

describe("角色菜单入口都有对应路由", () => {
  it.each(MENU_KEYS)("%s", (key) => {
    const [, path] = key.split(":");
    const matches = matchRoutes(router.routes, path);
    const leaf = matches?.at(-1);
    expect(leaf, `${path} 未匹配任何路由`).toBeDefined();
    expect(leaf?.route.path, `${path} 落到 404 通配路由`).not.toBe("*");
  });
});
