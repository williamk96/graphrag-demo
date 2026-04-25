from __future__ import annotations

from pathlib import Path

from fastapi import UploadFile

from backend.app.config import settings


def ensure_storage_layout() -> None:
    for folder in ("raw", "normalized", "processed"):
        (settings.app_storage_root / folder).mkdir(parents=True, exist_ok=True)


def document_storage_path(domain_slug: str, filename: str) -> Path:
    return settings.app_storage_root / "raw" / domain_slug / filename


def document_derivative_paths(domain_slug: str, filename: str) -> list[Path]:
    stem = Path(filename).stem
    return [
        settings.app_storage_root / "normalized" / domain_slug / f"{stem}.txt",
        settings.app_storage_root / "processed" / domain_slug / f"{stem}.json",
        settings.app_storage_root / "processed" / domain_slug / f"{stem}.meta.json",
    ]


async def save_uploaded_file(domain_slug: str, upload: UploadFile) -> Path:
    target = document_storage_path(domain_slug, upload.filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = await upload.read()
    target.write_bytes(content)
    return target
