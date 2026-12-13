import enum
from typing import TYPE_CHECKING, Optional
import uuid
from sqlalchemy import Boolean, Enum, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.tenant import SchoolTenantAliasMixin

if TYPE_CHECKING:
    from app.models.school import School


class UserType(str, enum.Enum):
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"
    PRINCIPAL = "principal"
    TEACHER = "teacher"
    STUDENT = "student"
    PARENT = "parent"


class User(Base, SchoolTenantAliasMixin):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("school_id", "email", name="uq_users_school_id_email"),
        Index(
            "uq_users_school_normalized_email",
            "school_id",
            "normalized_email",
            unique=True,
            postgresql_where=text("school_id IS NOT NULL AND normalized_email IS NOT NULL"),
        ),
        Index(
            "uq_users_superadmin_normalized_email",
            "normalized_email",
            unique=True,
            postgresql_where=text("school_id IS NULL AND normalized_email IS NOT NULL"),
        ),
        Index(
            "uq_users_superadmin_email",
            "email",
            unique=True,
            postgresql_where=text("school_id IS NULL"),
        ),
        Index(
            "uq_users_school_username",
            "school_id",
            "username",
            unique=True,
            postgresql_where=text("school_id IS NOT NULL AND username IS NOT NULL"),
        ),
        Index(
            "uq_users_superadmin_username",
            "username",
            unique=True,
            postgresql_where=text("school_id IS NULL AND username IS NOT NULL"),
        ),
        Index("idx_users_tenant_role_active", "school_id", "user_type", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    school_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        ForeignKey("schools.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    account_status: Mapped[str] = mapped_column(String(24), default="ACTIVE", nullable=False)
    credential_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    normalized_email: Mapped[Optional[str]] = mapped_column(String(254), nullable=True, index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    state: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    district: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    school: Mapped[Optional["School"]] = relationship("School", back_populates="users")
