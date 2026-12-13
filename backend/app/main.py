from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, text

from .database import Base, SessionLocal, engine
from .models import User
from .routers import auth, config, matches, news, users
from .security import hash_password

# 唯一的管理员账号，首次启动写入数据库；登录后请尽快修改密码
DEFAULT_ADMIN_USERNAME = "alinger"
DEFAULT_ADMIN_PASSWORD = "alinger123"


def migrate_schema() -> None:
    """为已存在的 SQLite 库补充新增列（create_all 不会改老表）。"""
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(users)"))}
        if "is_registered" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN is_registered "
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        if "balance" not in columns:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN balance FLOAT NOT NULL DEFAULT 0")
            )
        if "password_hash" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN password_hash "
                    "VARCHAR(255) NOT NULL DEFAULT ''"
                )
            )

        match_columns = {
            row[1] for row in conn.execute(text("PRAGMA table_info(matches)"))
        }
        if "rounds" not in match_columns:
            conn.execute(
                text("ALTER TABLE matches ADD COLUMN rounds INTEGER NOT NULL DEFAULT 1")
            )
        if "round_seconds" not in match_columns:
            conn.execute(
                text(
                    "ALTER TABLE matches ADD COLUMN round_seconds "
                    "INTEGER NOT NULL DEFAULT 120"
                )
            )
        if "invite_code" not in match_columns:
            conn.execute(
                text(
                    "ALTER TABLE matches ADD COLUMN invite_code "
                    "VARCHAR(32) NOT NULL DEFAULT ''"
                )
            )


def seed_data() -> None:
    """只保留 alinger 一个管理员，清掉早期演示账号，并保证管理员有初始密码。"""
    with SessionLocal() as db:
        # 早期种下的 admin / editor / zhangsan 都删掉；选手没有 username，不受影响
        db.query(User).filter(
            User.username.isnot(None), User.username != DEFAULT_ADMIN_USERNAME
        ).delete(synchronize_session=False)

        admin = db.scalar(
            select(User).where(User.username == DEFAULT_ADMIN_USERNAME)
        )
        if admin is None:
            admin = User(
                username=DEFAULT_ADMIN_USERNAME,
                role="admin",
                password_hash=hash_password(DEFAULT_ADMIN_PASSWORD),
            )
            db.add(admin)
        elif not admin.password_hash:
            admin.password_hash = hash_password(DEFAULT_ADMIN_PASSWORD)
        db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    migrate_schema()
    seed_data()
    yield


app = FastAPI(title="管理员后台 API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(matches.router)
app.include_router(config.router)
app.include_router(news.router)


@app.get("/api/health", tags=["系统"], summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}
