"""引导首个管理员账号（issue #6 的运维入口）。

创建与改角色都要求调用者已经是管理员，因此一个全新的库没有任何账号能登录——这条命令是唯一的
"鸡生蛋"入口：直接连 `DATABASE_URL` 指向的库，不建表、不改结构，也不产生第二个免鉴权写入口。

用法：
    uv run python scripts/bootstrap_admin.py --email admin@example.edu.cn --name 教务管理员

口令优先从 ``--password-env`` 命名的环境变量读取（容器里执行用），否则交互输入且不回显；
不接受命令行明文口令，免得落进 shell 历史与 `ps` 输出。账号已存在但不是管理员时只提权，
**不重置口令**，避免一次误操作把在任管理员的凭证换掉。
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MIN_PASSWORD_LENGTH = 8
BOOTSTRAP_REASON = "引导脚本授权（首个管理员）"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="引导或提升管理员账号")
    parser.add_argument("--email", required=True, help="登录邮箱，入库前统一转小写")
    parser.add_argument("--name", help="显示名；仅新建账号时必填")
    parser.add_argument("--password-env", help="从该环境变量读取口令，适合容器内执行")
    return parser.parse_args()


def read_password(password_env: str | None) -> str:
    if password_env:
        value = os.environ.get(password_env, "")
        if not value:
            raise SystemExit(f"环境变量 {password_env} 未设置或为空")
        return value
    password = getpass.getpass("管理员口令: ")
    if getpass.getpass("再次输入确认: ") != password:
        raise SystemExit("两次输入的口令不一致")
    return password


def main() -> int:
    args = parse_args()
    email = args.email.strip().lower()

    from sqlalchemy import select

    from app.core.security import hash_password
    from app.db.audit import record_operation
    from app.db.session import session_scope
    from app.db.types import utc_now
    from app.modules.users.models import User, UserRole, UserRoleChange, UserStatus

    with session_scope() as db:
        row = db.scalars(select(User).where(User.email == email)).first()

        if row is not None and row.role is UserRole.ADMIN:
            print(f"已是管理员，未做修改：{email}（id={row.id}）")
            return 0

        if row is None:
            if not args.name:
                raise SystemExit("新建账号需要 --name")
            password = read_password(args.password_env)
            if len(password) < MIN_PASSWORD_LENGTH:
                raise SystemExit(f"口令至少 {MIN_PASSWORD_LENGTH} 位")
            row = User(
                name=args.name.strip(),
                email=email,
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
                password_hash=hash_password(password),
                password_updated_at=utc_now(),
            )
            db.add(row)
            db.flush()
            # 首次授权没有"改前的角色"，from_role 留空；操作人写他自己，
            # 审计行的 actor_user_id 保持为空——这是脚本执行的，不该冒充某个登录用户。
            db.add(
                UserRoleChange(
                    user_id=row.id,
                    from_role=None,
                    to_role=UserRole.ADMIN,
                    operator_id=row.id,
                    reason=BOOTSTRAP_REASON,
                )
            )
            record_operation(
                db,
                action="user.bootstrap",
                target_type="user",
                target_id=row.id,
                detail={"role": UserRole.ADMIN.value, "email": email},
            )
            print(f"已创建管理员：{email}（id={row.id}）")
            return 0

        previous = row.role
        row.role = UserRole.ADMIN
        db.add(
            UserRoleChange(
                user_id=row.id,
                from_role=previous,
                to_role=UserRole.ADMIN,
                operator_id=row.id,
                reason=BOOTSTRAP_REASON,
            )
        )
        record_operation(
            db,
            action="user.role_change",
            target_type="user",
            target_id=row.id,
            detail={"from_role": previous.value, "to_role": UserRole.ADMIN.value},
        )
        print(f"已提升为管理员：{email}（id={row.id}，{previous.value}→ADMIN），口令未改动")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
