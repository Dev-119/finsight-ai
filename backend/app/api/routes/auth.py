import hmac

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.core.config import settings
from app.core.security import SESSION_COOKIE_NAME, require_api_access
from app.schemas.auth import SessionCreate, SessionRead

router = APIRouter()


@router.get("/session", response_model=SessionRead)
async def session_status(request: Request) -> SessionRead:
    if settings.api_auth_token is None:
        return SessionRead(authenticated=True, auth_required=False)
    try:
        require_api_access(request)
    except HTTPException:
        return SessionRead(authenticated=False, auth_required=True)
    return SessionRead(authenticated=True, auth_required=True)


@router.post("/session", status_code=status.HTTP_204_NO_CONTENT)
async def create_session(
    payload: SessionCreate, response: Response
) -> Response:
    expected = settings.api_auth_token
    if expected is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="API authentication is not enabled for this environment.",
        )
    submitted = payload.api_key.get_secret_value().encode("utf-8")
    configured = expected.get_secret_value().encode("utf-8")
    if not hmac.compare_digest(submitted, configured):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The access key is not valid.",
        )
    production = settings.app_env.casefold() == "production"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=expected.get_secret_value(),
        max_age=60 * 60 * 12,
        httponly=True,
        secure=production,
        samesite="strict",
        path="/api/v1",
    )
    return response


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(response: Response) -> Response:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/api/v1",
        httponly=True,
        secure=settings.app_env.casefold() == "production",
        samesite="strict",
    )
    return response
