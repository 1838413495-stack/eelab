# 管理员工作区（#31）

页面：`/admin`，入口 `frontend/src/pages/AdminHome.tsx`；四个页签各自在 `frontend/src/pages/admin/` 下取数与写操作。展示口径的纯函数集中在 `frontend/src/features/admin.ts`。

## 信息架构

| 页签 | 回答的问题 | 主要接口 |
|---|---|---|
| 用户与角色 | 谁在用系统，角色与启停状态是什么 | `GET/PATCH /users`、`PATCH /users/{id}/role` |
| 课程 | 开哪些课，归属院系与学期 | `GET/POST/PATCH/DELETE /teaching/courses` |
| 教学班 | 课程下有哪些班，谁教、谁在册 | `/teaching/classes` 及教师/学生全量设置 |
| 操作记录 | 谁在什么时候对什么对象做了什么 | `GET /operation-logs` |

页签切换不丢筛选：`Tabs destroyOnHidden` 只卸载当前页签内容，筛选状态保存在各面板内；再次进入时按当前筛选重新取数。写操作成功后只失效对应 Query 前缀（`users` / `teaching` → `classes` / `operation-logs`）。

## 用户与角色

- 账号列表逐页取全（`listAllUsers`），角色过滤走后端 query，姓名/学号/邮箱/电话的关键字筛选在前端做——输入即筛，不为每个字符发请求。
- 新建账号时初始口令只提交给后端散列，创建后界面不再回显；使用安全渠道转交本人。
- 角色变更走独立端点并留痕（`user.role_change`），提示“立即生效”：后端每次请求重算权限，不需要退出重登。
- 停用自己会被后端以 `USER_CANNOT_DISABLE_SELF` 拒绝；界面仍给出确认框，说明现有会话在下一次请求失效。
- 批量导入学生账号（`POST /users/import`）本轮明确不做，账号逐个创建。

## 课程与教学班

- 课程编号创建后不可改；同一编号重复创建返回 `TEACHING_COURSE_CODE_TAKEN`。删除前先提示：课程下仍有教学班或实验任务时后端返回 `TEACHING_COURSE_IN_USE`，前端只展示错误，不做“级联删除”。
- 教学班必须挂在课程下，同一课程内班名唯一（`TEACHING_CLASS_NAME_TAKEN`）。
- 授课教师在创建时可指定主讲 / 协同，之后在「教师」弹窗做**全量替换**；姓名只来自账号表，不在教学班里复制一份。
- 「名单」弹窗读取 `GET /teaching/classes/{id}/students` 作为初始值，保存时 `PUT .../students` 全量提交；返回 `added_count` / `removed_count`，成功后提示“在册 N 人，新增 X、移出 Y”。仍有在册成员时删除教学班返回 `TEACHING_CLASS_HAS_ACTIVE_TASKS`。

## 操作记录

- 端点只读，按 `created_at desc, id desc` 排序，分页参数与其它列表一致；学生/教师访问返回 `403 AUTH_FORBIDDEN`。
- 支持按操作人、动作、对象类型、对象 ID 过滤；任一筛选变化都回到第 1 页，避免停留在越界空页。
- 操作人行显示姓名 + 角色 + ID；账号已不在用户表时保留 `actor_user_id`，姓名显示为 `账号 #id`，不丢审计事实。
- 动作同时显示中文标签与原始 action 字符串；展开行展示 `detail` JSON。
- 记录不可删除、不可改写；新增写操作时不要另建审计表，继续调用 `record_operation()`。

## 与设计 issue 的边界

上游设计 issue 未覆盖管理端细节时，本页沿用现有设计 token、`StatusTag` 与中文状态标签。设计走查回来后只调整布局、间距和文案；接口口径、错误码映射与“写操作必留痕”的约束不变。
