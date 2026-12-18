"""File upload endpoint (per-user isolated storage)."""

from fastapi import APIRouter, Depends, UploadFile

from app.core.deps import get_current_user
from app.models import User
from app.schemas import UploadOut
from app.services.files import save_upload

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("", response_model=UploadOut, status_code=201)
async def upload_file(
    file: UploadFile, user: User = Depends(get_current_user)
):
    return await save_upload(user.id, file)