from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from cairn.models.base import AuditedBase, utcnow


class PublicationRelease(AuditedBase):
    __tablename__ = "publication_release"

    view_key: Mapped[str]
    released_at: Mapped[datetime] = mapped_column(default=utcnow)
    released_by: Mapped[str] = mapped_column(ForeignKey("user.id"))
    row_count: Mapped[int]
    withheld_count: Mapped[int]
    csv: Mapped[str] = mapped_column(Text)
    html: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str]
    previous_release_id: Mapped[str | None] = mapped_column(ForeignKey("publication_release.id"))
    changes: Mapped[dict] = mapped_column(JSON)
