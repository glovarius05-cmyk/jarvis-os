"""Private, manual Personal actions. No agent, model, integration or vault write."""
from __future__ import annotations

import base64
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_container
from app.api.personal_private import PrivateRoute
from app.brain import client_fragments, personal_photos
from app.brain.personal_sources import Source, active_brain, verified_note
from app.container import AppContainer


class MediaRoute(PrivateRoute):
    def body_limit(self) -> int:
        return personal_photos.MAX_DATA_URL + 8192 if self.path.endswith("/markers") else super().body_limit()


router = APIRouter(prefix="/api/brain/media", tags=["studio"], route_class=MediaRoute)
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Brain = Annotated[str, Field(min_length=1, max_length=64)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class NoteRequest(Body):
    source: Source

    def read(self, container: AppContainer) -> str:
        return verified_note(container, **self.source.model_dump())[1]


class NewMarker(NoteRequest):
    image: str
    label: str = Field(min_length=1, max_length=160)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Search(Body):
    brain: Brain
    query: str = Field(min_length=1, max_length=500)


class Photo(Body):
    brain: Brain
    id: Digest


class Selection(NoteRequest):
    ids: list[Digest] = Field(min_length=1, max_length=1000)

    def render(self, container: AppContainer) -> tuple[str, str]:
        return client_fragments.selection(self.read(container), self.source.sha256, self.ids)


class Download(Selection):
    sha256: Digest
    confirmed: bool


@router.post("/markers")
def save_marker(body: NewMarker, container: AppContainer = Depends(get_container)):
    body.read(container)
    marker = personal_photos.save_marker(
        container.paths.state_dir, body.source.model_dump(), body.image, body.label, body.x, body.y
    )
    return {"marker": marker}


@router.post("/search")
def find_markers(body: Search, container: AppContainer = Depends(get_container)):
    brain = active_brain(container, body.brain)
    return {"matches": personal_photos.search(container.paths.state_dir, brain, body.query)}


@router.post("/photo")
def open_photo(body: Photo, container: AppContainer = Depends(get_container)):
    brain = active_brain(container, body.brain)
    marker, png = personal_photos.load_photo(container.paths.state_dir, brain, body.id)
    # A photo is a separate private record. Keep it viewable when the note changes,
    # but never silently rebind the historical marker to a new document at this path.
    try:
        verified_note(container, **marker["source"])
        status = "current"
    except HTTPException as exc:
        active_brain(container, brain)
        status = "changed" if exc.status_code in (409, 413) else "missing"
    image = personal_photos.PNG_PREFIX + base64.b64encode(png).decode("ascii")
    return {"marker": marker, "image": image, "source_status": status}


@router.post("/fragments")
def list_fragments(body: NoteRequest, container: AppContainer = Depends(get_container)):
    return {"fragments": client_fragments.fragments(body.read(container), body.source.sha256)}


@router.post("/preview")
def preview(body: Selection, container: AppContainer = Depends(get_container)):
    text, digest = body.render(container)
    return {"text": text, "sha256": digest}


@router.post("/download")
def download(body: Download, container: AppContainer = Depends(get_container)):
    if not body.confirmed:
        raise HTTPException(400, "Сначала подтвердите клиентскую выписку.")
    text, digest = body.render(container)
    if not secrets.compare_digest(body.sha256, digest):
        raise HTTPException(409, "Предпросмотр изменился. Проверьте выбранный текст ещё раз.")
    return Response(text.encode("utf-8"), media_type="text/plain", headers={
        "Content-Disposition": 'attachment; filename="client.txt"',
        "X-Content-Type-Options": "nosniff",
    })
