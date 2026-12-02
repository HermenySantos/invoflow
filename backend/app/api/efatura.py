"""POST /api/efatura/pull. Off unless EFATURA_PULL_ENABLED is true."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.documents import get_or_create_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import RATE_LIMITS, limiter
from app.core.security import CurrentUser, get_current_user
from app.models.efatura import EfaturaSubject
from app.models.user import User
from app.schemas.efatura import EfaturaPullRequest, EfaturaPullResponse, EfaturaSkipped
from app.services.efatura import (
    AccountBusy,
    EFaturaConfigError,
    EFaturaDisabled,
    EFaturaSubjectMismatch,
    InvoiceQuery,
    build_efatura_client,
    import_purchases,
    is_hold_timeout,
)

router = APIRouter()

PULL_BUSY_DETAIL = (
    "Já está a decorrer uma importação do e-Fatura nesta conta. "
    "Tente novamente dentro de momentos."
)
PULL_TIMEOUT_DETAIL = (
    "A importação do e-Fatura demorou demasiado e foi cancelada. "
    "Nada foi alterado; tente novamente."
)


@router.post("/pull", response_model=EfaturaPullResponse)
@limiter.limit(RATE_LIMITS["efatura"])
def pull_efatura(
    request: Request,
    body: EfaturaPullRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    try:
        client = build_efatura_client(get_settings())
    except EFaturaDisabled as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EFaturaConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # A user who already pulled for one taxpayer must not fetch as another sub-user.
    existing = db.query(User).filter(User.clerk_id == current_user.user_id).one_or_none()
    if existing is not None:
        subject = (
            db.query(EfaturaSubject).filter(EfaturaSubject.user_id == existing.id).one_or_none()
        )
        if subject is not None and subject.taxpayer_nif != body.taxpayer_nif:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="taxpayer NIF does not match the one stored for this account",
            )

    try:
        invoices = client.fetch(
            InvoiceQuery(
                taxpayer_nif=body.taxpayer_nif,
                period_start=body.period_start,
                period_end=body.period_end,
            )
        )
    except NotImplementedError as exc:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)) from exc
    except EFaturaConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    user = get_or_create_user(db, current_user)
    try:
        result = import_purchases(
            db,
            user_id=user.id,
            taxpayer_nif=body.taxpayer_nif,
            invoices=invoices,
        )
        db.commit()
    except AccountBusy as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=PULL_BUSY_DETAIL,
            headers={"Retry-After": "10"},
        ) from exc
    except EFaturaSubjectMismatch as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except OperationalError as exc:
        db.rollback()
        if not is_hold_timeout(exc):
            raise
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=PULL_TIMEOUT_DETAIL,
            headers={"Retry-After": "10"},
        ) from exc

    return EfaturaPullResponse(
        created=list(result.created),
        linked_existing=list(result.linked_existing),
        unchanged=list(result.unchanged),
        skipped=[
            EfaturaSkipped(source_key=item.source_key, outcome=item.outcome, warning=item.warning)
            for item in result.skipped
        ],
        warnings=list(result.warnings),
    )
