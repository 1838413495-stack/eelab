#!/bin/sh
# 一条命令灌演示数据（issue #18 · 比赛站点定位）。
#
# 前置：cd deploy && cp .env.example .env && docker compose up -d
# 用法：sh deploy/scripts/seed.sh [--class-size 24] [--extra-students 0] [--password 'Demo-2026!']
#
# 数据只写进编排自己那份库与卷（.env 的 MYSQL_DATABASE），不碰宿主机任何目录；
# 想从头再来一次就 `docker compose down -v` 起干净栈再跑本脚本——所以脚本本身不做删除动作，
# 清场这件事交给"卷是可丢弃的"这一条编排约定，比在库里挑要删哪些表安全得多。
#
# 脚本被送进容器里执行：口令散列与业务写入都走应用自己的依赖，宿主不需要装 Python 依赖，
# 也和 backend/scripts/bootstrap_admin.py 一样只有一条执行路径要维护。
set -eu

DEPLOY_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SEED_SRC="$DEPLOY_DIR/scripts/seed_demo.py"

cd "$DEPLOY_DIR"
[ -f "$SEED_SRC" ] || { echo "找不到 $SEED_SRC" >&2; exit 1; }
if [ -z "$(docker compose ps -q api 2>/dev/null)" ]; then
  echo "api 容器没在跑：先 docker compose up -d" >&2
  exit 1
fi

docker compose cp "$SEED_SRC" api:/tmp/seed_demo.py >/dev/null
# PYTHONPATH=/app：脚本落在 /tmp，Python 只把脚本所在目录放进 sys.path，不补就导不到 app.*。
exec docker compose exec -T -e PYTHONPATH=/app api python /tmp/seed_demo.py "$@"
