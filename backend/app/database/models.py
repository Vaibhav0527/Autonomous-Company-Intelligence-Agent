"""SQLAlchemy ORM models for persistent research jobs, intelligence, and events."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.session import Base


class ResearchJobRecord(Base):
    """Persisted multi-domain research job metadata and aggregate metrics."""

    __tablename__ = "research_jobs"
    __table_args__ = (
        Index("ix_research_jobs_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    domains_json: Mapped[str] = mapped_column(Text, nullable=False)
    total_domains: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_domains: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_pages_per_domain: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    enable_external_search: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    token_usage_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        index=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    results: Mapped[list["CompanyResultRecord"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
    )
    events: Mapped[list["AgentEventRecord"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
    )


class CompanyResultRecord(Base):
    """Persisted per-domain research outcome and intelligence summary."""

    __tablename__ = "company_results"
    __table_args__ = (
        Index("ix_company_results_job_domain", "job_id", "domain"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    company_overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_audience_icp: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence_breakdown_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unavailable"
    )
    pages_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_crawled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_visited: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    crawled_pages_meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_trace_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_usage_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    warnings_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    job: Mapped[ResearchJobRecord] = relationship(back_populates="results")
    emails: Mapped[list["CompanyEmailRecord"]] = relationship(
        back_populates="company_result",
        cascade="all, delete-orphan",
    )
    leadership: Mapped[list["LeadershipMemberRecord"]] = relationship(
        back_populates="company_result",
        cascade="all, delete-orphan",
    )
    sources: Mapped[list["SourceEvidenceRecord"]] = relationship(
        back_populates="company_result",
        cascade="all, delete-orphan",
    )


class CompanyEmailRecord(Base):
    """Normalized public contact email extracted for a company result."""

    __tablename__ = "company_emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    result_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)

    company_result: Mapped[CompanyResultRecord] = relationship(back_populates="emails")


class LeadershipMemberRecord(Base):
    """Normalized leadership member extracted for a company result."""

    __tablename__ = "leadership_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    result_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str | None] = mapped_column(String(255), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    company_result: Mapped[CompanyResultRecord] = relationship(back_populates="leadership")


class SourceEvidenceRecord(Base):
    """Normalized source evidence citation supporting extracted intelligence."""

    __tablename__ = "source_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    result_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    page_category: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="website")

    company_result: Mapped[CompanyResultRecord] = relationship(back_populates="sources")


class AgentEventRecord(Base):
    """Ordered SSE execution event persisted for replay and reconnection."""

    __tablename__ = "agent_events"
    __table_args__ = (
        Index("ix_agent_events_job_id_id", "job_id", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stage: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    pages_visited: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_domains: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_domains: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    job: Mapped[ResearchJobRecord] = relationship(back_populates="events")
