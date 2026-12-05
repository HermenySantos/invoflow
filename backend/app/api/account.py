"""
Account endpoints: the whole-account data export, and account erasure.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.documents import get_or_create_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import RATE_LIMITS, limiter
from app.core.security import CurrentUser, get_current_user
from app.services.account_delete import AccountEraseError, erase_account
from app.services.account_export import get_account_export_service

router = APIRouter()

_ERASE_DETAILS = {
    "files_failed": "Não foi possível apagar os ficheiros. A conta mantém-se. Tente novamente.",
    "clerk_failed": "Os documentos e os ficheiros foram apagados, mas a conta de acesso não. Tente novamente.",
    "clerk_unconfigured": "A eliminação da conta de acesso não está configurada.",
}


@router.get("/export")
@limiter.limit(RATE_LIMITS["account_export"])
def export_account_data(
    request: Request,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """ZIP with every document, VAT-on-sales entry and receipt file of the current user."""
    if not get_settings().account_export_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    user = get_or_create_user(db, current_user)
    zip_bytes, filename = get_account_export_service().build(db, user)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(zip_bytes)),
            "Cache-Control": "no-store",
        },
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(RATE_LIMITS["account_delete"])
def delete_account(
    request: Request,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Erase the signed-in account: files, rows, then the Clerk user.

    Demo sign-in has no Clerk user. NEXT_PUBLIC_ACCOUNT_DELETE only gates the
    button; this route is available to any signed-in user.
    """
    user = get_or_create_user(db, current_user)
    try:
        erase_account(db, user, delete_clerk=not current_user.is_mock)
    except AccountEraseError as exc:
        detail = _ERASE_DETAILS.get(exc.code, _ERASE_DETAILS["files_failed"])
        status_code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if exc.code == "clerk_unconfigured"
            else status.HTTP_502_BAD_GATEWAY
        )
        raise HTTPException(status_code=status_code, detail=detail) from exc
