"""导出/校验 OpenAPI 契约快照。

用法：
- 生成：``uv run python scripts/export_openapi.py``
- 校验：``uv run python scripts/export_openapi.py --check``（CI 使用，防止契约漂移）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SNAPSHOT_PATH = ROOT.parent / "docs" / "api" / "openapi.json"


def render_snapshot() -> str:
    from app.main import create_app

    spec = create_app().openapi()
    return json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只校验快照是否与代码一致，不写文件")
    args = parser.parse_args()

    content = render_snapshot()
    if args.check:
        if not SNAPSHOT_PATH.is_file() or SNAPSHOT_PATH.read_text(encoding="utf-8") != content:
            print(
                f"OpenAPI 快照与代码不一致，请运行: uv run python {Path(__file__).name}",
                file=sys.stderr,
            )
            return 1
        print("OpenAPI 快照一致")
        return 0

    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(content, encoding="utf-8")
    print(f"已导出契约快照: {SNAPSHOT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
