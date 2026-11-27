from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.config import CONFIG, AppConfig
from app.db.connection import Database
from app.db.migrate import migrate
from app.db.postgres import PostgresDatabase
from app.db.repositories.api_tokens import ApiTokenRepository
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.history import HistoryRepository
from app.db.repositories.jobs import JobRepository
from app.db.repositories.pages import PageRepository
from app.db.repositories.rules import RulesRepository
from app.db.repositories.search import SearchRepository
from app.db.repositories.sessions import DEFAULT_SESSION_ID, SessionRepository
from app.db.repositories.settings import SettingsRepository
from app.operations.compress import CompressOperation
from app.operations.auto_rotate import AutoRotateOperation
from app.operations.compare import CompareOperation
from app.operations.crop import CropOperation
from app.operations.edit_metadata import EditMetadataOperation
from app.operations.extract import ExtractOperation
from app.operations.extract_annotations import ExtractAnnotationsOperation
from app.operations.extract_text import ExtractTextOperation
from app.operations.pdfa import PdfaOperation
from app.operations.images_to_pdf import ImagesToPdfOperation
from app.operations.merge import MergeOperation
from app.operations.pdf_to_images import PdfToImagesOperation
from app.operations.registry import OperationRegistry
from app.operations.page_numbers import PageNumbersOperation
from app.operations.rotate import RotateOperation
from app.operations.unlock import UnlockOperation
from app.operations.visual_signature import VisualSignatureOperation
from app.operations.split import SplitOperation
from app.operations.watermark import WatermarkOperation
from app.services.capabilities import CapabilityService
from app.services.event_bus import EventBus
from app.services.job_worker import JobWorker
from app.services.path_policy import PathPolicy
from app.services.preview_cache import PreviewCache
from app.storage import StorageBackend, build_storage


@dataclass
class Services:
    config: AppConfig
    db: Database | PostgresDatabase
    api_tokens: ApiTokenRepository
    sessions: SessionRepository
    documents: DocumentRepository
    pages: PageRepository
    rules: RulesRepository
    search: SearchRepository
    jobs: JobRepository
    history: HistoryRepository
    settings: SettingsRepository
    registry: OperationRegistry
    worker: JobWorker
    events: EventBus
    path_policy: PathPolicy
    previews: PreviewCache
    capabilities: CapabilityService
    storage: StorageBackend

    def close(self) -> None:
        self.worker.stop()
        self.db.close()


def build_services(config: AppConfig | None = None, *, db_path: str | Path | None = None) -> Services:
    cfg = config or CONFIG
    cfg.ensure_dirs()
    if cfg.is_cloud:
        db: Database | PostgresDatabase = PostgresDatabase(cfg.db_url)
    else:
        db = Database(db_path or cfg.db_path)
    migrate(db, cfg.migrations_dir)

    api_tokens = ApiTokenRepository(db)
    sessions = SessionRepository(db)
    documents = DocumentRepository(db)
    pages = PageRepository(db)
    rules = RulesRepository(db)
    search = SearchRepository(db)
    jobs = JobRepository(db)
    history = HistoryRepository(db)
    settings = SettingsRepository(db)
    sessions.ensure_default()

    storage = build_storage(cfg)
    registry = OperationRegistry()
    registry.register(MergeOperation(documents))
    registry.register(SplitOperation(documents, cfg))
    registry.register(ExtractOperation(documents, cfg))
    registry.register(RotateOperation(documents, cfg))
    registry.register(PdfToImagesOperation(documents, cfg))
    registry.register(ImagesToPdfOperation(documents, cfg))
    registry.register(ExtractTextOperation(documents, cfg))
    registry.register(EditMetadataOperation(documents, cfg))
    registry.register(CompressOperation(documents, cfg))
    registry.register(CropOperation(documents, cfg))
    registry.register(UnlockOperation(documents, cfg))
    registry.register(VisualSignatureOperation(documents, cfg))
    registry.register(AutoRotateOperation(documents, cfg))
    registry.register(ExtractAnnotationsOperation(documents, cfg))
    registry.register(PdfaOperation(documents, cfg))
    registry.register(WatermarkOperation(documents, cfg))
    registry.register(PageNumbersOperation(documents, cfg))

    events = EventBus()
    worker = JobWorker(
        jobs=jobs,
        history=history,
        registry=registry,
        tmp_root=cfg.temp_dir,
        bus=events,
        storage=storage,
        config=cfg,
        sessions=sessions,
    )
    return Services(
        config=cfg,
        db=db,
        api_tokens=api_tokens,
        sessions=sessions,
        documents=documents,
        pages=pages,
        rules=rules,
        search=search,
        jobs=jobs,
        history=history,
        settings=settings,
        registry=registry,
        worker=worker,
        events=events,
        path_policy=PathPolicy(cfg, documents, jobs),
        previews=PreviewCache(cfg),
        capabilities=CapabilityService(cfg),
        storage=storage,
    )


__all__ = ["Services", "build_services", "DEFAULT_SESSION_ID"]
