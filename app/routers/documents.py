"""Document management endpoints: upload, list, inspect, delete, reprocess."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.database import Document, User, get_db
from app.rag.ingestion import purge_document, register_upload, submit_processing
from app.schemas import DocumentOut, UploadResult
from app.services import activity
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload", response_model=UploadResult)
async def upload_documents(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UploadResult:
    """Upload one or more files.

    Text extraction and local embedding run in the background so the browser
    gets a response immediately. Poll ``GET /api/documents`` to watch progress.
    """
    created: List[DocumentOut] = []
    duplicates: List[str] = []
    rejected: List[dict] = []

    for upload in files:
        data = await upload.read()
        document, status, message = register_upload(db, upload.filename, data)

        if status == "created" and document is not None:
            created.append(DocumentOut.model_validate(document))
            activity.log_event(db, activity.DOCUMENT_UPLOAD, user=user, detail=document.filename)
            submit_processing(document.id)  # extract -> chunk -> embed locally
        elif status == "duplicate":
            duplicates.append(upload.filename)
        else:
            rejected.append({"filename": upload.filename, "reason": message})

    if created:
        message = f"Uploaded {len(created)} file(s). Indexing has started."
    elif duplicates and not rejected:
        message = "All files were already in your library."
    else:
        message = "Nothing was uploaded."

    return UploadResult(documents=created, duplicates=duplicates, rejected=rejected, message=message)


@router.get("", response_model=List[DocumentOut])
def list_documents(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> List[DocumentOut]:
    """List every document, newest first."""
    documents = db.query(Document).order_by(Document.uploaded_at.desc()).all()
    return [DocumentOut.model_validate(doc) for doc in documents]


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentOut:
    """Return one document's details."""
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return DocumentOut.model_validate(document)


@router.delete("/{document_id}")
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """Delete a document, its chunks and its vectors."""
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    filename = document.filename
    purge_document(db, document)
    activity.log_event(db, activity.DOCUMENT_DELETE, user=user, detail=filename)
    return {"deleted": True, "id": document_id}


@router.post("/{document_id}/reprocess", response_model=DocumentOut)
def reprocess_document(
    document_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentOut:
    """Re-run indexing for a document (useful after a failure)."""
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    document.status = "pending"
    document.error = None
    db.commit()
    db.refresh(document)

    submit_processing(document.id)
    return DocumentOut.model_validate(document)
