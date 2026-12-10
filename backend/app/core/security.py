import hmac

from fastapi import HTTPException, Request, status

from app.core.config import settings

SESSION_COOKIE_NAME = "finsight_session"


def validate_runtime_settings() -> None:
    if settings.app_env.casefold() != "production":
        return
    if settings.api_auth_token is None:
        raise RuntimeError("API_AUTH_TOKEN is required when APP_ENV=production.")
    if len(settings.api_auth_token.get_secret_value()) < 32:
        raise RuntimeError("API_AUTH_TOKEN must contain at least 32 characters in production.")
    allowed_hosts = {host.strip() for host in settings.allowed_hosts.split(",") if host.strip()}
    if not allowed_hosts or "*" in allowed_hosts:
        raise RuntimeError("ALLOWED_HOSTS must be restricted when APP_ENV=production.")
    if "*" in settings.cors_origins:
        raise RuntimeError("CORS_ORIGINS cannot use a wildcard in production.")


def require_api_access(request: Request) -> None:
    expected = settings.api_auth_token
    if expected is None:
        if settings.app_env.casefold() == "production":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="API authentication is not configured.",
            )
        return

    authorization = request.headers.get("authorization", "")
    bearer = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    cookie = request.cookies.get(SESSION_COOKIE_NAME, "")
    key = expected.get_secret_value()
    if hmac.compare_digest(bearer.encode("utf-8"), key.encode("utf-8")) or hmac.compare_digest(
        cookie.encode("utf-8"), key.encode("utf-8")
    ):
        return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Enter the configured FinSight API access key.",
        headers={"WWW-Authenticate": "Bearer"},
    )
