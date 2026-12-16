from fastapi import Header, HTTPException

from app.config import get_settings


async def require_access_code(
    x_access_code: str | None = Header(default=None),
) -> None:
    """Optional shared access gate for public deployments.

    Empty APP_ACCESS_CODE disables the gate (local development).
    This is intentionally not a user account system.
    """
    expected = get_settings().app_access_code.strip()
    if not expected:
        return
    if (x_access_code or "").strip() != expected:
        raise HTTPException(
            status_code=401,
            detail="访问码无效。请向部署者获取访问码。",
        )


def resolve_deepseek_key(x_deepseek_key: str | None) -> str:
    """Per-request DeepSeek key: user header first, server .env as fallback."""
    key = (x_deepseek_key or "").strip()
    if key:
        return key
    return get_settings().deepseek_api_key.strip()


async def require_liepin_token(
    x_user_token: str | None = Header(default=None),
) -> str:
    token = (x_user_token or "").strip()
    if not token:
        raise HTTPException(
            status_code=401,
            detail="缺少猎聘 token。请先到猎聘授权页生成并粘贴 token。",
        )
    return token


async def require_session_id(
    x_session_id: str | None = Header(default=None),
) -> str:
    """Anonymous single-user session key used to scope saved data.

    Not authentication: it only separates data between browsers.
    """
    session_id = (x_session_id or "").strip()
    if not session_id:
        return "local"
    return session_id[:64]


async def require_qq_credentials(
    x_qq_email: str | None = Header(default=None),
    x_qq_auth_code: str | None = Header(default=None),
) -> tuple[str, str]:
    email = (x_qq_email or "").strip()
    auth_code = (x_qq_auth_code or "").strip()
    if not email or not auth_code:
        raise HTTPException(
            status_code=400,
            detail="请先在「连接配置」填写 QQ 邮箱和 SMTP/IMAP 授权码。",
        )
    return email, auth_code
