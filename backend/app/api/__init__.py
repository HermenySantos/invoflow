from fastapi import APIRouter
from app.api import account, documents, summary, exports, files, vat_sales, audit, efatura, projection, waitlist

router = APIRouter()

router.include_router(documents.router, prefix="/documents", tags=["documents"])
router.include_router(summary.router, prefix="/summary", tags=["summary"])
router.include_router(projection.router, prefix="/summary", tags=["summary"])
router.include_router(exports.router, prefix="/export", tags=["export"])
router.include_router(files.router, prefix="/files", tags=["files"])
router.include_router(vat_sales.router, prefix="/vat-sales", tags=["vat-sales"])
router.include_router(audit.router, prefix="/audit", tags=["audit"])
router.include_router(efatura.router, prefix="/efatura", tags=["efatura"])
router.include_router(account.router, prefix="/account", tags=["account"])
router.include_router(waitlist.router, tags=["waitlist"])
