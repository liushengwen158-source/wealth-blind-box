import csv
import io
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Match, User
from ..schemas import GrantResult, UserCreate, UserOut, UserPage, UserUpdate
from ..security import get_current_user
from .config import get_or_create_config

router = APIRouter(
    prefix="/api/users",
    tags=["用户管理"],
    dependencies=[Depends(get_current_user)],
)


def get_user_or_404(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在"
        )
    return user


def ensure_username_unique(
    db: Session, username: str, exclude_id: int | None = None
) -> None:
    stmt = select(User).where(User.username == username)
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="用户名已存在"
        )


ROLE_LABELS = {
    "admin": "管理员",
    "editor": "编辑",
    "user": "普通用户",
    "PLAYER": "选手",
}


def build_user_query(keyword: str | None, match_id: int | None):
    """列表和导出共用同一套筛选，保证导出结果和页面看到的一致。"""
    stmt = select(User)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(
            or_(
                User.username.like(like),
                User.name.like(like),
                User.student_no.like(like),
                User.nickname.like(like),
            )
        )
    if match_id is not None:
        stmt = stmt.where(User.match_id == match_id)
    return stmt


def fill_match_and_assets(db: Session, items: list[User]) -> None:
    """补上「属于哪场比赛」和选手交易账户总资产，管理员才看得出是谁。"""
    match_ids = {u.match_id for u in items if u.match_id}
    match_names: dict[int, str] = {}
    if match_ids:
        match_names = dict(
            db.execute(
                select(Match.id, Match.name).where(Match.id.in_(match_ids))
            ).all()
        )
    assets: dict[int, float] = {}
    ids = [u.id for u in items]
    if ids:
        try:
            placeholders = ",".join(str(int(i)) for i in ids)
            rows = db.execute(
                text(
                    "SELECT user_id, total_assets FROM accounts "
                    f"WHERE user_id IN ({placeholders})"
                )
            ).all()
            assets = {uid: total / 100 for uid, total in rows}
        except Exception:  # noqa: BLE001 - 老库没有 accounts 表时不挡住列表
            assets = {}
    for user in items:
        user.match_name = match_names.get(user.match_id)
        user.total_assets = assets.get(user.id)


@router.get("", response_model=UserPage, summary="用户列表（分页 + 关键字搜索）")
def list_users(
    keyword: str | None = Query(
        default=None, description="按姓名 / 学号 / 昵称 / 用户名模糊搜索"
    ),
    match_id: int | None = Query(default=None, description="只看某场比赛的用户"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
) -> UserPage:
    stmt = build_user_query(keyword, match_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = (
        db.scalars(
            stmt.order_by(User.id).offset((page - 1) * page_size).limit(page_size)
        )
        .all()
    )
    fill_match_and_assets(db, items)
    return UserPage(total=total, items=list(items))


@router.get("/export", summary="导出用户列表 CSV（沿用当前筛选）")
def export_users(
    keyword: str | None = Query(default=None),
    match_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    stmt = build_user_query(keyword, match_id).order_by(User.id)
    items = list(db.scalars(stmt).all())
    fill_match_and_assets(db, items)

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "ID",
            "姓名",
            "学号",
            "昵称",
            "管理员账号",
            "所属比赛",
            "角色",
            "报名状态",
            "总资产（元）",
        ]
    )
    for user in items:
        assets = getattr(user, "total_assets", None)
        writer.writerow(
            [
                user.id,
                user.name or "",
                user.student_no or "",
                user.nickname or "",
                user.username or "",
                getattr(user, "match_name", None) or "",
                ROLE_LABELS.get(user.role, user.role),
                "已报名" if user.is_registered else "未报名",
                f"{assets:.2f}" if assets is not None else "",
            ]
        )

    # \ufeff 保证 Excel 打开中文不乱码
    content = "\ufeff" + buffer.getvalue()
    filename = "用户列表.csv"
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )


@router.get("/{user_id}", response_model=UserOut, summary="用户详情")
def get_user(user_id: int, db: Session = Depends(get_db)) -> User:
    return get_user_or_404(db, user_id)


@router.post(
    "/grant-initial-capital",
    response_model=GrantResult,
    summary="给所有普通用户批量发放初始资金",
)
def grant_initial_capital(db: Session = Depends(get_db)) -> GrantResult:
    config = get_or_create_config(db)
    users = db.scalars(select(User).where(User.role == "user")).all()
    for user in users:
        user.balance = config.initial_capital
    db.commit()
    return GrantResult(updated=len(users), amount=config.initial_capital)


@router.post(
    "",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增用户",
)
def create_user(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    ensure_username_unique(db, payload.username)
    user = User(**payload.model_dump())
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put("/{user_id}", response_model=UserOut, summary="编辑用户")
def update_user(
    user_id: int, payload: UserUpdate, db: Session = Depends(get_db)
) -> User:
    user = get_user_or_404(db, user_id)
    data = payload.model_dump(exclude_unset=True)
    if "username" in data:
        ensure_username_unique(db, data["username"], exclude_id=user_id)
    for field, value in data.items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return user


@router.delete(
    "/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除用户"
)
def delete_user(user_id: int, db: Session = Depends(get_db)) -> None:
    user = get_user_or_404(db, user_id)
    db.delete(user)
    db.commit()
