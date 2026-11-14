#!/usr/bin/env python3
"""旧入口转发：导出器已搬进 qoder-trail/，但 T0001 条目的 verify.cmd 写死了本路径。

条目流是 append-only、不许回改，保留这个转发口才能让历史条目里的命令克隆后仍可直接执行。
"""

import runpy
from pathlib import Path

runpy.run_path(
    str(Path(__file__).resolve().parent.parent / "qoder-trail" / "qoder_session_export.py"),
    run_name="__main__",
)
