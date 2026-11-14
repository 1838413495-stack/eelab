"""文件元数据表（issue #8）。

二进制内容在对象存储里，这张表只回答"谁传的、给谁看、是哪一类、多大、对象键是什么"。
业务侧的三处 ``file_id``（课件、成绩导出、AI 证据）在 #5 建表时只留了 ``BIGINT``，
由本模块的迁移补上指向 ``files.id`` 的外键——引用关系进了 DDL，级联规则才真的生效。

可见性用 ``(visibility, class_id)`` 两个字段表达，而不是等业务表来反推：
#7 的课件、#16 的导出在初始化上传时就知道归属班级，反推则要等那些模块全部建成。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin
from app.db.types import UTCDateTime


class FileCategory(StrEnum):
    """用途分类（spec §四.5：课件/报告/图片/导出）。

    分类决定大小与类型白名单，不参与可见性判定——同一类文件既可能私有也可能发给全班。
    """

    MATERIAL = "MATERIAL"
    REPORT = "REPORT"
    IMAGE = "IMAGE"
    EXPORT = "EXPORT"


class FileVisibility(StrEnum):
    """读取范围。

    - ``PRIVATE``：仅上传者与管理员。报告附件、还没发布的导出。
    - ``CLASS``：``class_id`` 班内的在册学生与任课教师，外加管理员。课件按班发布。
    - ``PUBLIC``：任何已登录账号。系内公开资料；不匿名可读，因此不需要公开桶策略。
    """

    PRIVATE = "PRIVATE"
    CLASS = "CLASS"
    PUBLIC = "PUBLIC"


class FileStatus(StrEnum):
    """上传生命周期。

    ``PENDING`` 是"已经开好一个对象键，字节还没落进来"；直传必须由调用方显式 ``complete``
    核对过大小才转 ``READY``，否则签名地址会给一个不存在的对象。
    """

    PENDING = "PENDING"
    READY = "READY"


class File(IdMixin, TimestampMixin, Base):
    __tablename__ = "files"
    __table_args__ = (
        UniqueConstraint("storage_key", name="uq_files_storage_key"),
        # "我的文件"列表按上传者+时间；按班级列课件再叠加类别与状态。
        # 两个复合索引的最左列同时覆盖各自的外键，MySQL 不会再自动补一个多余索引。
        Index("ix_files_owner_created", "owner_user_id", "created_at"),
        Index("ix_files_class_category_status", "class_id", "category", "status"),
    )

    owner_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False
    )
    # 可空：PRIVATE 文件没有班级归属，也不该为了填这一列假装属于某个班。
    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("teaching_classes.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    category: Mapped[FileCategory] = mapped_column(Enum(FileCategory), nullable=False)
    visibility: Mapped[FileVisibility] = mapped_column(
        Enum(FileVisibility), nullable=False, default=FileVisibility.PRIVATE
    )
    status: Mapped[FileStatus] = mapped_column(
        Enum(FileStatus), nullable=False, default=FileStatus.PENDING
    )
    # 原始文件名：只用于展示与下载时的 Content-Disposition，对象键与它无关。
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    # 初始化时是客户端声明值，complete 后替换成网关实际看到的大小。
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # 只有代理上传算得出摘要：直传时字节不经过后端，留空比写一个"来源不明的校验和"诚实。
    sha256: Mapped[str | None] = mapped_column(String(64))
    uploaded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
