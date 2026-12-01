import os
from functools import lru_cache
from uuid import UUID, uuid4

import boto3
from botocore.config import Config
from fastapi import HTTPException, UploadFile

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MiB


def _bucket_name() -> str:
    name = os.environ.get("INVOICES_BUCKET")
    if not name:
        raise RuntimeError("INVOICES_BUCKET is not set.")
    return name


@lru_cache
def _s3():
    # Credentials come from boto3's default chain: your AWS profile on your
    # laptop, the task role on ECS. Nothing secret lives in code or .env.
    return boto3.client(
        "s3",
        region_name=os.environ.get("AWS_REGION"),
        config=Config(signature_version="s3v4"),
    )


async def validate_pdf(file: UploadFile) -> bytes:
    # The declared content type comes from the client and can be anything: it
    # is only a cheap first filter. The `%PDF-` signature check below is the
    # real guard; do not remove it on the assumption that this check suffices.
    if file.content_type != "application/pdf":
        raise HTTPException(
            status_code=415,
            detail="Only PDF files are supported.",
        )

    contents = await file.read(MAX_FILE_SIZE + 1)

    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="PDF must be 10 MiB or smaller.",
        )

    if not contents.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="Invalid PDF file.",
        )

    return contents


def generate_storage_path(bill_id: UUID) -> str:
    return f"bills/{bill_id}/{uuid4()}.pdf"


def upload_pdf(storage_path: str, contents: bytes) -> None:
    _s3().put_object(
        Bucket=_bucket_name(),
        Key=storage_path,
        Body=contents,
        ContentType="application/pdf",
        # Never overwrite an existing object (Supabase's upsert=false).
        IfNoneMatch="*",
    )


def delete_pdf(storage_path: str) -> None:
    _s3().delete_object(Bucket=_bucket_name(), Key=storage_path)


def create_pdf_signed_url(storage_path: str, expires_in: int = 300) -> str:
    return _s3().generate_presigned_url(
        "get_object",
        Params={"Bucket": _bucket_name(), "Key": storage_path},
        ExpiresIn=expires_in,
    )