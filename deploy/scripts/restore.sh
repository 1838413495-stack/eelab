#!/bin/sh
# 从 backup.sh 的产物恢复业务状态；顺序是校验和 -> MySQL -> SeaweedFS 数据卷。
#
# 说明：mysqldump 用了 --databases，转储里自带 CREATE DATABASE IF NOT EXISTS，
# 因此恢复到已存在的库是幂等的；存储卷先清空再解包，避免残留 vid 污染元数据。
set -eu

DEPLOY_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
OUT=${1:-}
[ -d "$OUT" ] || { echo "用法：sh deploy/scripts/restore.sh <备份目录>" >&2; exit 1; }
OUT=$(CDPATH= cd -- "$OUT" && pwd)
[ -f "$OUT/mysql.sql.gz" ] && [ -f "$OUT/seaweed-data.tar.gz" ] && [ -f "$OUT/SHA256SUMS" ] || {
  echo "$OUT 缺少 mysql.sql.gz / seaweed-data.tar.gz / SHA256SUMS" >&2
  exit 1
}

checksum() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi
}

cd "$DEPLOY_DIR"

if [ -z "${SEAWEED_VOLUME:-}" ]; then
  SEAWEED_VOLUME=$(docker volume ls --filter name=seaweed-data --format '{{.Name}}' | head -1)
fi
[ -n "$SEAWEED_VOLUME" ] || { echo "找不到 SeaweedFS 数据卷，可用 SEAWEED_VOLUME=<卷名> 指定" >&2; exit 1; }

echo "==> 校验和"
(cd "$OUT" && checksum -c SHA256SUMS)

echo "==> 恢复 MySQL"
gunzip -c "$OUT/mysql.sql.gz" | docker compose exec -T mysql sh -c \
  'exec mysql -u root -p"$MYSQL_ROOT_PASSWORD"'

echo "==> 恢复 SeaweedFS 数据卷 $SEAWEED_VOLUME"
docker compose stop storage >/dev/null
# 与 backup.sh 对称：tar 从 stdin 读，不把宿主备份目录挂进容器（Windows 路径转换不可靠）。
MSYS_NO_PATHCONV=1 docker run --rm -i \
  -v "$SEAWEED_VOLUME":/seaweed \
  --entrypoint sh \
  chrislusf/seaweedfs:4.53 \
  -c 'find /seaweed -mindepth 1 -maxdepth 1 -exec rm -rf {} +; tar xzf - -C /seaweed' \
  <"$OUT/seaweed-data.tar.gz"
docker compose up -d --wait storage >/dev/null

echo "==> 恢复后的表"
docker compose exec -T mysql sh -c \
  'mysql -u root -p"$MYSQL_ROOT_PASSWORD" -N -B -e \
     "SELECT TABLE_NAME, TABLE_ROWS FROM information_schema.TABLES WHERE TABLE_SCHEMA = \""$MYSQL_DATABASE"\" ORDER BY TABLE_NAME"'

echo "恢复完成；对象内容请用 python3 deploy/scripts/s3_check.py --action verify 复核"
