from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # 管理员用 username 登录；选手用 student_no 登录，两个字段都可以为空。
    username: Mapped[str | None] = mapped_column(
        String(50), unique=True, index=True, nullable=True
    )
    student_no: Mapped[str | None] = mapped_column(
        String(50), unique=True, index=True, nullable=True
    )
    nickname: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    # 选手真实姓名（选手端注册必填）；管理员可为空
    name: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    # 选手通过邀请码加入的比赛；管理员为空
    match_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="user")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")
    # 选手资金（单位：分）。管理端 balance 仍用元，两者互不影响。
    cash: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    initial_cash: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    frozen_cash: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 报名状态
    is_registered: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    # 账户当前资金
    balance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # 登录密码哈希（pbkdf2_sha256），空字符串表示未设置密码、不能登录
    password_hash: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    # pending=未开始, ongoing=进行中, finished=已结束
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    current_round: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 赛制配置：回合数、每回合时长（秒）
    rounds: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    round_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    # 选手端凭这个邀请码加入本场比赛
    invite_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")


class News(Base):
    """新闻公告。"""

    __tablename__ = "news"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    content: Mapped[str] = mapped_column(String, nullable=False)
    published_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )


class AppConfig(Base):
    """系统与赛制配置，全局仅一行（id=1）。"""

    __tablename__ = "app_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    initial_capital: Mapped[float] = mapped_column(
        Float, nullable=False, default=1_000_000
    )
    # 费率单位为百分比，例如 0.03 表示 0.03%
    commission_rate: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.03
    )
    stamp_duty_rate: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.1
    )
    total_duration: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    round_duration: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
