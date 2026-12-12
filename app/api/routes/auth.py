# app/api/routes/auth.py

import logging
from typing import Optional

import jwt
from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
    status,
)
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.infrastructure.db.models.users import User
from app.infrastructure.db.session import get_db_session
from app.infrastructure.security.jwt import create_access_token
from app.infrastructure.security.pass_hash import verify_password

# ロガーの初期化
logger = logging.getLogger("datacore.auth")
logger.setLevel(logging.INFO)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# ブラウザ向け認証 Cookie の名前。
# トークン自体は Authorization ヘッダで運ぶものと同じ JWT で、
# 運び方だけが違う (ヘッダ = 機器・Reflex、Cookie = ブラウザ)。
AUTH_COOKIE_NAME = "access_token"


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user_id: str
    username: str


def _set_auth_cookie(response: Response, token: str) -> None:
    """ブラウザ向けに JWT を httpOnly Cookie として渡す。

    httpOnly なので JS からは読めず、ブラウザが自動で付ける。
    SameSite=lax で他サイトからの POST には付かない (CSRF 対策)。
    secure は HTTP 前提のため False。HTTPS 化したら True にする。
    """
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
        httponly=True,
        samesite="lax",
        secure=False,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
):
    client_ip = request.client.host if request.client else "unknown"

    stmt = select(User).where(User.username == body.username, User.is_active == True)
    result = await session.execute(stmt)
    user = result.scalars().first()

    if not user or not verify_password(body.password, user.hashed_password):
        logger.warning(
            f"[AUTH FAILURE] Failed login attempt for username='{body.username}' from IP={client_ip}"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="ユーザー名またはパスワードが正しくありません。",
        )

    token_data = {
        "sub": str(user.id),
        "username": user.username,
    }
    access_token = create_access_token(data=token_data)

    # ブラウザ向けに Cookie でも渡す (ヘッダ用に本文にも含める)
    _set_auth_cookie(response, access_token)

    logger.info(
        f"[AUTH SUCCESS] User '{user.username}' (ID: {user.id}) successfully logged in from IP={client_ip}"
    )

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        user_id=str(user.id),
        username=user.username,
    )


@router.post("/logout")
async def logout(response: Response):
    """認証 Cookie を消す。

    トークン自体の失効はしない (JWT は期限まで有効なまま)。
    期限切れでも呼べるよう、認証は必須にしない。
    """
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=False,
    )
    return {"status": "ok"}


async def get_current_user_id(
    authorization: Optional[str] = Header(
        default=None, description="Bearer <JWT_TOKEN>"
    ),
    access_token: Optional[str] = Cookie(default=None),
) -> str:
    """
    Authorization ヘッダか認証 Cookie のどちらかで JWT を受け取り、
    署名と期限を検証して、ユーザーID (sub) を返却するガードレール。
    ヘッダは機器・Reflex 用、Cookie はブラウザ用。
    """
    token: Optional[str] = None
    if authorization:
        parts = authorization.split(" ")
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type. Bearer token required.",
            )
        token = parts[1]
    elif access_token:
        token = access_token

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="認証トークンがありません。再度ログインしてください。",
        )

    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError) as e:
        logger.warning(
            f"[SECURITY ALERT] Invalid or expired JWT token submission blocked: {str(e)}"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="認証トークンが無効、または期限切れです。再度ログインしてください。",
        )

    user_id: Optional[str] = payload.get("sub")
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token payload invalid: missing sub.",
        )
    return user_id
