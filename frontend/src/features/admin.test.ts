import { describe, expect, it } from "vitest";
import type { UserOut } from "@/api/modules/users";
import {
  actionLabel,
  describeTarget,
  filterUsers,
  formatDateTime,
  matchesKeyword,
  roleLabel,
  ROLE_OPTIONS,
  statusTone,
} from "@/features/admin";

function user(patch: Partial<UserOut> = {}): UserOut {
  return {
    id: 1001,
    name: "演示学生",
    student_no: "20260001",
    email: "student@example.edu",
    phone: "13800000000",
    role: "STUDENT",
    status: "ACTIVE",
    last_login_at: null,
    created_at: "2026-09-01T08:00:00.000Z",
    ...patch,
  };
}

describe("管理端展示口径（#31）", () => {
  it("角色与状态标签有中文兜底", () => {
    expect(roleLabel("ADMIN")).toBe("管理员");
    expect(roleLabel("UNKNOWN")).toBe("UNKNOWN");
    expect(statusTone("ACTIVE")).toBe("success");
    expect(statusTone("DISABLED")).toBe("neutral");
    expect(ROLE_OPTIONS.map((option) => option.value)).toEqual(["STUDENT", "TEACHER", "ADMIN"]);
  });

  it("关键字匹配姓名、学号、邮箱与电话，忽略大小写与首尾空格", () => {
    expect(matchesKeyword(user(), " 演示 ")).toBe(true);
    expect(matchesKeyword(user(), "20260001")).toBe(true);
    expect(matchesKeyword(user(), "STUDENT@EXAMPLE")).toBe(true);
    expect(matchesKeyword(user(), "1380000")).toBe(true);
    expect(matchesKeyword(user(), "不存在")).toBe(false);
    expect(matchesKeyword(user({ email: null }), "")).toBe(true);
  });

  it("筛选不改变原数组顺序", () => {
    const rows = [user(), user({ id: 1002, name: "另一位", student_no: null })];
    expect(filterUsers(rows, "演示").map((row) => row.id)).toEqual([1001]);
    expect(rows).toHaveLength(2);
  });

  it("时间统一为分钟精度，空值与坏值不显示字面量", () => {
    const formatted = formatDateTime("2026-11-15T10:04:00.000Z");
    expect(formatted).toMatch(/^2026-11-15 \d{2}:04$/);
    expect(formatDateTime(null)).toBe("—");
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
  });

  it("操作记录的动作与对象拼成可读文本", () => {
    expect(actionLabel("class.set_students")).toBe("调整班级名单");
    expect(actionLabel("unknown.action")).toBe("unknown.action");
    expect(describeTarget({ target_type: "teaching_class", target_id: 1 })).toBe("教学班 #1");
    expect(describeTarget({ target_type: "user", target_id: null })).toBe("账号");
    expect(describeTarget({ target_type: "custom", target_id: 9 })).toBe("custom #9");
  });
});
