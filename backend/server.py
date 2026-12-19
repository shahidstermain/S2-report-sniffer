# ── Standard library ──
import asyncio
from collections import deque
from contextlib import ExitStack, asynccontextmanager
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import tarfile
import tempfile
from functools import partial
import time
from typing import Any
import uuid

# ── Third-party ──
import aiofiles
import httpx
from fastapi import FastAPI, APIRouter, UploadFile, File, Query, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from api_models import ApiError, LocalAiRequest, LogSearchResponse, ReportStatusResponse, UploadResponse
from local_ai import LocalAiDisabled, LocalAiService
from archive_security import find_escaping_symlink
from disk_reclamation import build_disk_intelligence
from health_scoring import (
    assessed_health_metrics,
    compute_health_metrics as _compute_health_metrics,
    health_grade as _health_grade,
)
from report_coverage import (
    RECORDED_ASSESSMENT_STATUSES,
    assess_coverage,
    collector_status,
    coverage_summary,
    report_assessment_status,
    sanitize_capabilities,
    sanitize_parse_warnings,
    score_label,
)
from services.analysis_jobs import AnalysisJobRunner
from services.isolated_parser import parse_archive_isolated, process_isolation_enabled
from log_timeline import build_timeline, json_lines
from storage_retention import (
    enforce_storage_retention,
    max_extracted_keep_bytes,
    max_retained_bytes,
    max_timeline_keep_bytes,
    max_timeline_rows,
    scrub_report_heavy_artifacts,
    sweep_stale_temp_dirs,
)
from bounded_cache import BoundedLRUCache
from glean_correlator import cache_get, cache_put, correlate, make_cache_key, parse_mcp_output
from glean_mcp_client import (
    GleanConfigError,
    GleanMcpAuthError,
    GleanMcpClient,
    GleanMcpError,
    GleanSettingsStore,
    StdioGleanMcpClient,
    callable_tool_names,
    delete_keychain_token,
    has_token,
    merge_config,
    oauth_stdio_invocation,
    public_status,
    save_keychain_token,
    stdio_invocation_from_env,
)
from glean_query_builder import (
    CaseIdError,
    build_fingerprint,
    build_tool_arguments,
    fingerprint_hash,
    normalize_case_id,
)

_UPLOAD_RATE_LIMIT = 10
_upload_counts: dict = {}
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_PATH_LIKE = re.compile(r"(?:/Users/|/home/|/var/|/tmp/|[A-Za-z]:\\)[^\s\"']+")


def _client_ip(request: Request) -> str:
    return request.client.host if request and request.client else "unknown"




def _redact_sensitive(text: str, limit: int = 200) -> str:
    """Strip filesystem paths from error strings before client/security logs."""
    if not text:
        return ""
    redacted = _PATH_LIKE.sub("[path]", str(text))
    return redacted[:limit]


def _client_error_message(exc: BaseException | None = None) -> str:
    """Generic client-facing message; details stay in server logs."""
    return "An internal error occurred. Please try again or contact support."


def _parse_api_timestamp(value) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


_LEGACY_HEALTH_BUCKETS = {"healthy", "warning", "critical"}
_LEGACY_HEALTH_FALLBACK = {"healthy": 95, "warning": 75, "critical": 50}


def _resolve_health_metrics(
    payload: dict,
) -> tuple[int | None, str | None, int | None]:
    """Normalize numeric or legacy categorical health fields for API responses."""
    recs = payload.get("recommendations") or []
    raw_score = payload.get("health_score")
    raw_grade = payload.get("health_grade")
    raw_risk = payload.get("cluster_risk_score")

    # A fresh analysis stored null on purpose (not enough evidence); recomputing
    # from findings here would turn "not scored" into 100/A.
    if raw_score is None and payload.get("assessment_status") in RECORDED_ASSESSMENT_STATUSES:
        return None, None, None

    if raw_score is not None:
        try:
            numeric = int(round(float(raw_score)))
            if 0 <= numeric <= 100:
                grade = str(raw_grade or _health_grade(numeric)).strip().upper()
                try:
                    risk = int(round(float(raw_risk))) if raw_risk is not None else min(100, 100 - numeric)
                except (TypeError, ValueError):
                    risk = min(100, 100 - numeric)
                return numeric, grade, max(0, min(100, risk))
        except (TypeError, ValueError):
            pass

        legacy = str(raw_score).strip().lower()
        if legacy in _LEGACY_HEALTH_BUCKETS:
            if recs:
                return _compute_health_metrics(recs)
            score = _LEGACY_HEALTH_FALLBACK[legacy]
            return score, _health_grade(score), min(100, 100 - score)

    if recs:
        return _compute_health_metrics(recs)

    return None, None, None


def _report_coverage(payload: dict, health_score: int | None) -> dict:
    """Coverage block shared by Overview and Issues responses."""
    method = payload.get("deployment_method")
    kubernetes = None if method in (None, "", UNKNOWN_DEPLOYMENT) else method in KUBERNETES_DEPLOYMENTS
    return coverage_summary(payload, health_score=health_score, kubernetes=kubernetes)


def _health_coverage(payload: dict) -> dict:
    availability = payload.get("collector_availability") or {}
    if not isinstance(availability, dict):
        availability = {}

    critical = {"mv_nodes", "cluster_status", "show_variables", "processlist", "tracelogs"}
    nodes = payload.get("nodes") or []
    overview = payload.get("cluster_overview") or {}

    inferred = {
        "mv_nodes": bool(nodes) or bool(overview.get("total_nodes")),
        "cluster_status": bool(overview.get("cluster_status")) or bool(payload.get("cluster_status")),
        "show_variables": any(bool(n.get("show_variables")) for n in nodes if isinstance(n, dict)),
        "processlist": bool(payload.get("processlist")) or bool(payload.get("active_queries")) or bool(overview.get("processlist")),
        "tracelogs": bool(payload.get("log_summary")) or bool(payload.get("logs")) or bool(payload.get("detected_log_patterns")),
    }
    effective_availability = {**inferred}
    for k, v in availability.items():
        if k in critical:
            effective_availability[k] = bool(v)
        elif isinstance(v, (bool, int, float)):
            effective_availability[k] = bool(v)
        elif isinstance(v, dict):
            effective_availability[k] = bool(v.get("stdout_available") or v.get("available"))

    available = [key for key, value in effective_availability.items() if bool(value)]
    missing = sorted(key for key in critical if not effective_availability.get(key))
    ratio = len(available) / max(1, len(effective_availability))
    level = "high" if ratio >= 0.8 and not missing else "medium" if ratio >= 0.5 else "low"
    return {
        "level": level,
        "available_collectors": len(available),
        "expected_collectors": len(effective_availability),
        "missing_critical_collectors": missing,
    }


def _is_loopback_origin(origin: str) -> bool:
    if not origin or origin == "null":
        return True
    try:
        from urllib.parse import urlparse

        parsed = urlparse(origin)
        host = (parsed.hostname or "").lower()
        if host in {"localhost", "127.0.0.1", "::1"}:
            return True
        return ipaddress.ip_address(host).is_loopback
    except Exception:
        return False


class _RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path in ("/api/reports/upload", "/reports/upload") or \
           request.url.path.rstrip("/") == "/api/reports/upload":
            ip = _client_ip(request)
            now = _time_now()
            if ip not in _upload_counts:
                _upload_counts[ip] = []
            _upload_counts[ip] = [t for t in _upload_counts[ip] if now - t < 60]
            if len(_upload_counts[ip]) >= _UPLOAD_RATE_LIMIT:
                return JSONResponse(
                    status_code=429,
                    content={"error": "rate_limit_exceeded", "detail": f"Upload rate limit: {_UPLOAD_RATE_LIMIT} per minute"},
                    headers={"Retry-After": "60"},
                )
            _upload_counts[ip].append(now)
            # Evict entries for IPs that have no recent uploads to prevent unbounded growth
            stale_ips = [k for k, v in _upload_counts.items() if not v]
            for k in stale_ips:
                del _upload_counts[k]
        return await call_next(request)


_time_now = time.time

ROOT_DIR = Path(__file__).parent

MAX_DECOMPRESSED_BUDGET = 50 * 1024 * 1024 * 1024
_BACKGROUND_TASK_SHUTDOWN_TIMEOUT_S = 30.0
_background_tasks: set[asyncio.Task] = set()
_analysis_runner: AnalysisJobRunner | None = None


def _track_background_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def _shutdown_background_tasks() -> None:
    if not _background_tasks:
        return
    pending = [task for task in _background_tasks if not task.done()]
    if not pending:
        return
    logger.info("Waiting for %d background task(s) to finish", len(pending))
    try:
        await asyncio.wait_for(
            asyncio.gather(*pending, return_exceptions=True),
            timeout=_BACKGROUND_TASK_SHUTDOWN_TIMEOUT_S,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "Background tasks did not finish within %ss; cancelling",
            _BACKGROUND_TASK_SHUTDOWN_TIMEOUT_S,
        )
        for task in pending:
            if not task.done():
                task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


def _analysis_worker_count() -> int:
    try:
        return max(1, min(4, int(os.environ.get("S2RS_ANALYSIS_WORKERS", "1"))))
    except ValueError:
        return 1


async def _analysis_lease_held(
    report_id: str,
    worker_id: str | None,
    lease_seconds: int,
) -> bool:
    """True when this worker still owns the analysis lease (or fencing is disabled)."""
    if not worker_id or not isinstance(store, LocalReportStore):
        return True
    try:
        return await store.renew_analysis_job(
            report_id, worker_id, max(30, int(lease_seconds or 300))
        )
    except Exception:
        logger.exception(
            "Failed to renew analysis lease for report %s; treating as lost",
            report_id,
        )
        return False


async def _run_analysis_job(report_id: str, request: dict) -> bool:
    # A prior attempt may have already persisted a ready report and deleted the
    # upload in ``finally`` before ``finish_analysis_job`` ran. Reclaiming that
    # lease must not re-parse a missing archive and downgrade ready → error.
    existing = await store.get_report_fields(report_id, fields=["status"])
    if existing and existing.get("status") == "ready":
        logger.info(
            "Analysis job for %s skipped: report already ready",
            report_id,
        )
        await _supersede_duplicate_reports(report_id)
        return True
    succeeded = await _parse_report_background(
        report_id,
        str(request["archive_path"]),
        int(request.get("file_size") or 0),
        remove_source_after_parse=bool(request.get("remove_source_after_parse")),
        anonymize=bool(request.get("anonymize", False)),
        report_name=request.get("report_name"),
        lease_worker_id=request.get("_worker_id"),
        lease_seconds=int(request.get("_lease_seconds") or 300),
    )
    if succeeded:
        await _supersede_duplicate_reports(report_id)
        if isinstance(store, LocalReportStore):
            try:
                await asyncio.to_thread(
                    enforce_storage_retention,
                    store,
                    protect_report_id=report_id,
                    upload_dir=UPLOAD_DIR,
                )
            except Exception:
                logger.warning(
                    "Post-parse storage retention sweep failed after %s",
                    report_id,
                    exc_info=True,
                )
    return succeeded


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(partial(handle.read, CHUNK_SIZE), b""):
            digest.update(block)
    return f"sha256:{digest.hexdigest()}"


def _directory_fingerprint(path: Path) -> str:
    # Directory imports are read in place, so the resolved path identifies them.
    return "dir:" + hashlib.sha256(str(path).encode("utf-8")).hexdigest()


async def _duplicate_report_notice(
    lookup_fingerprint: str | None,
    *,
    exclude_id: str,
    replace_duplicates: bool,
) -> dict[str, Any]:
    """Describe earlier analyses of the same Cluster Report for the submitter.

    Detection happens at submission time (fingerprint match), so the caller can be
    told immediately; the actual replacement still only happens once the new
    analysis is ``ready``. When ``replace_duplicates`` is false the earlier
    analyses are kept, but the submitter is still told they exist.

    ``replaces_report_ids`` keeps its original meaning: ids that WILL be replaced
    (always empty when the submitter opted out).
    """
    existing_ids = (
        await store.find_reports_by_fingerprint(lookup_fingerprint, exclude_id=exclude_id)
        if lookup_fingerprint
        else []
    )
    duplicate_of: list[dict[str, Any]] = []
    for existing_id in existing_ids:
        fields = await store.get_report_fields(
            existing_id, fields=["report_name", "status", "uploaded_at"]
        )
        if not fields:
            continue
        duplicate_of.append(
            {
                "id": existing_id,
                "report_name": fields.get("report_name"),
                "status": fields.get("status"),
                "uploaded_at": fields.get("uploaded_at"),
            }
        )
    matched_ids = [item["id"] for item in duplicate_of]
    will_replace = bool(matched_ids) and replace_duplicates
    return {
        "duplicate_detected": bool(matched_ids),
        "duplicate_of": duplicate_of,
        "replace_duplicates": replace_duplicates,
        "will_replace_duplicates": will_replace,
        "replaces_report_ids": matched_ids if will_replace else [],
    }


def _duplicate_message(base: str, notice: dict[str, Any]) -> str:
    if not notice["duplicate_detected"]:
        return base
    if notice["will_replace_duplicates"]:
        return (
            f"{base}; this Cluster Report was already analyzed and the earlier "
            "analysis will be replaced when this one is ready"
        )
    return (
        f"{base}; this Cluster Report was already analyzed and the earlier "
        "analysis is kept (replace_duplicates=false)"
    )


_REPLACED_REPORT_TTL_SECONDS = 30 * 60
_replaced_reports: BoundedLRUCache[tuple[str, float]] = BoundedLRUCache(
    max_entries=256,
    max_bytes=128 * 1024,
)


def _record_replaced_report(old_id: str, new_id: str) -> None:
    if not old_id or not new_id or old_id == new_id:
        return
    expires_at = time.time() + _REPLACED_REPORT_TTL_SECONDS
    _replaced_reports.put(old_id, (new_id, expires_at), len(old_id) + len(new_id) + 32)


def _lookup_replaced_by(report_id: str) -> str | None:
    """Return the newest replacement report_id for a recently superseded report."""
    now = time.time()
    current = report_id
    target: str | None = None
    seen: set[str] = {report_id}
    for _ in range(4):
        entry = _replaced_reports.get(current)
        if entry is None:
            break
        next_id, expires_at = entry
        if expires_at <= now:
            _replaced_reports.pop(current, None)
            break
        if next_id in seen:
            break
        seen.add(next_id)
        target = next_id
        current = next_id
    return target


def _report_not_found(report_id: str) -> HTTPException:
    replaced_by = _lookup_replaced_by(report_id)
    if replaced_by:
        return HTTPException(
            404,
            {
                "code": "report_replaced",
                "replaced_by": replaced_by,
                "message": "Report was replaced by a newer analysis",
            },
        )
    return HTTPException(404, "Report not found")


async def _supersede_duplicate_reports(report_id: str) -> None:
    """Replace older analyses of the same Cluster Report once this one is ready.

    Never fails the analysis job: the new report is already persisted, and a
    leftover duplicate is preferable to reporting a successful parse as failed.
    """
    try:
        current = await store.get_report_fields(report_id, fields=["status"])
        if not current or current.get("status") != "ready":
            return
        superseded = await store.supersede_duplicate_reports(report_id)
    except Exception:
        logger.warning(
            "Failed to replace duplicate analyses for report %s",
            report_id,
            exc_info=True,
        )
        return
    if not superseded:
        return
    logger.info(
        "Report %s replaced %d earlier analysis(es) of the same Cluster Report",
        report_id,
        len(superseded),
    )
    for old_id in superseded:
        _record_replaced_report(old_id, report_id)
        audit.log(
            action="report_superseded",
            resource="report",
            resource_id=old_id,
            actor="system",
            result="success",
            details={"replaced_by": report_id},
        )


async def _enqueue_analysis(report_id: str, **request: object) -> None:
    if _analysis_runner is None:
        # Some ASGI test harnesses intentionally skip lifespan. Preserve durable
        # enqueue semantics; a real application startup will claim the job.
        await store.enqueue_analysis_job(report_id, request)
        return
    await _analysis_runner.enqueue(report_id, request)


def _is_loopback_client(request: Request) -> bool:
    client = request.client
    if client is None:
        return False
    host = (client.host or "").split("%", 1)[0]
    if host == "testclient":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


async def _run_startup_storage_maintenance() -> None:
    """Reclaim oversized/stale report artifacts and temp files in the background."""
    try:
        if isinstance(store, LocalReportStore):
            await store.cleanup_old_chunks(older_than_hours=24)
            await asyncio.to_thread(
                enforce_storage_retention,
                store,
                upload_dir=UPLOAD_DIR,
                orphan_grace_seconds=60.0,
                temp_grace_seconds=60.0,
                upload_grace_seconds=300.0,
            )
        await asyncio.to_thread(sweep_stale_temp_dirs)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.warning("Startup storage maintenance failed", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _analysis_runner
    if os.environ.get("S2RS_LOG_ROUTES", "").strip().lower() in {"1", "true", "yes", "y"}:
        _log_routes(app)
    _analysis_runner = AnalysisJobRunner(
        store, _run_analysis_job, worker_count=_analysis_worker_count()
    )
    await _analysis_runner.start()
    _track_background_task(_run_startup_storage_maintenance())
    yield
    logger.info("Application shutdown started")
    if _analysis_runner is not None:
        await _analysis_runner.stop()
        _analysis_runner = None
    await _shutdown_background_tasks()
    try:
        await store.shutdown()
    except Exception:
        logger.exception("Store shutdown failed")
    logger.info("Application shutdown complete")


app = FastAPI(
    title="SingleStore Report Sniffer v1",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class _NoCacheUiStaticMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path.startswith("/ui") or path.startswith("/static"):
            request.scope["headers"] = [
                (k, v)
                for (k, v) in request.scope.get("headers", [])
                if k not in {b"if-none-match", b"if-modified-since"}
            ]
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
        return await call_next(request)


def _get_cors_origins() -> list[str]:
    env_val = os.environ.get('S2RS_CORS_ORIGINS', '').strip()
    if not env_val:
        return []
    if '*' in env_val:
        raise ValueError("Wildcard CORS origin ('*') is not permitted for security reasons")
    return [o.strip() for o in env_val.split(',') if o.strip()]


class _SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        connect_src = "'self'"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "font-src 'self'; "
            "worker-src 'self' blob:; "
            "object-src 'none'; "
            "frame-src 'none'; "
            f"connect-src {connect_src}; "
            "frame-ancestors 'none'; "
            "base-uri 'none'; "
            "form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response


class _RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        inbound = (request.headers.get("x-request-id") or "").strip()
        request_id = inbound if inbound and len(inbound) <= 128 else str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class _OriginCheckMiddleware(BaseHTTPMiddleware):
    """Lightweight CSRF guard for local-first APIs: reject cross-origin mutating calls."""

    async def dispatch(self, request: Request, call_next):
        if request.method in _MUTATING_METHODS:
            origin = (request.headers.get("origin") or "").strip()
            if origin and not _is_loopback_origin(origin):
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": "origin_forbidden",
                        "detail": "Cross-origin mutating requests are not permitted",
                    },
                )
        return await call_next(request)


from parsers import (
    resolve_partition_layout,
    resolve_cluster_overview,
    parse_report_archive_streaming,
    parse_report_directory,
    parse_sparse_report_file,
    infer_deployment_method,
    memory_ceiling_assessment,
    swap_assessment,
    _normalize_archive_exception,
    ensure_supported_archive_format,
    search_all_trace_logs,
    hydrate_extended_diagnostics,
    _primary_diagnostics_populated,
    extract_cpu_health,
    resolve_database_disk_usage,
    resolve_memory_utilization,
    resolve_alloc_memory,
    extract_table_storage_inventory,
    _as_row_list,
    KUBERNETES_DEPLOYMENTS,
    SPARSE_INPUT_SUFFIXES,
    UNKNOWN_DEPLOYMENT,
)
from validators import (
    RequestValidator,
    ValidationError,
    validate_report_id,
    validate_search_query,
    validate_severity_filter,
    validate_node_filter,
    validate_pagination,
    validate_offset_limit,
    validate_filename,
    validate_trace_id,
    validate_query_trace_selector,
    MAX_PAGE_SIZE,
    MAX_LOG_SEARCH_WINDOW,
)
from monitoring import (
    get_metrics,
    get_alerts,
    get_audit,
    get_health,
    get_performance,
    AlertSeverity,
    record_parsing_duration,
    record_validation_failure,
    record_security_event,
    process_memory_stats,
    record_upload_attempt,
    record_upload_complete,
    log_anomaly,
)
from search_guard import (
    REGEX_KEYWORD_MAX_LENGTH,
    InvalidLogPattern,
    RegexSearchTimeout,
    compile_log_pattern,
)
from storage import build_store, LocalReportStore

REGEX_TIMEOUT_MESSAGE = (
    "Regex search exceeded the time limit. Narrow the pattern or add a node, severity, or time filter."
)
from explainers import build_explainers_catalog, resolve_explainer
from finding_presentation import project_saved_findings
from investigation import (
    build_ai_export_json,
    build_glean_packet,
    normalize_finding_title,
    resolve_incident_clusters,
    resolve_finding_log_search_terms,
)
from product_features import (
    AutoUpdateSettingsStore,
    TelemetryStore,
    anonymize_report,
    build_markdown_export,
    build_portable_html,
    compare_reports,
)
from query_tracer import list_query_trace_candidates, resolve_query_trace, get_query_trace_by_id
def _ensure_upload_dir() -> Path:
    """Return a writable upload staging directory.

    Prefers ``{tempdir}/sdb_uploads``. If that path exists but is not writable
    (e.g. root-owned leftover), fall back to a private temp directory so uploads
    do not fail with PermissionError / HTTP 500.
    """
    preferred = Path(tempfile.gettempdir()) / "sdb_uploads"
    try:
        preferred.mkdir(exist_ok=True)
        probe = preferred / f".write_probe_{os.getpid()}"
        probe.write_text("")
        probe.unlink(missing_ok=True)
        return preferred
    except OSError:
        return Path(tempfile.mkdtemp(prefix="sdb_uploads_"))


UPLOAD_DIR = _ensure_upload_dir()




CHUNK_SIZE = 1024 * 1024
MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024 * 1024

metrics = get_metrics()
alerts = get_alerts()
audit = get_audit()
health_service = get_health()
perf = get_performance()
store = build_store()
settings_base_dir = getattr(store, "base_dir", Path.home() / ".s2-report-sniffer")
telemetry = TelemetryStore(settings_base_dir)
auto_update_settings = AutoUpdateSettingsStore(settings_base_dir)
glean_settings = GleanSettingsStore(settings_base_dir)
logger.info(f"Storage base_dir={getattr(store, 'base_dir', None)} db_path={getattr(store, 'db_path', None)}")


def _unrestricted_import_opted_in() -> bool:
    """True when S2RS_ALLOW_UNRESTRICTED_IMPORT opts in to the cwd/repo-root import default."""
    return os.environ.get("S2RS_ALLOW_UNRESTRICTED_IMPORT", "").strip().lower() in {"1", "true", "yes", "y"}


def _resolve_allowed_import_path(raw_path: str) -> Path:
    """Resolve and validate a local import/rehydrate path against the allowlist."""
    if not raw_path or not raw_path.strip():
        raise HTTPException(400, {"error": "Invalid path", "message": "Path is required"})
    if len(raw_path) > 4096:
        raise HTTPException(400, {"error": "Invalid path", "message": "Path too long"})

    p = Path(raw_path).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    try:
        resolved = p.resolve()
    except Exception:
        resolved = p.absolute()

    allowed_raw = os.environ.get("S2RS_IMPORT_ALLOWED_PATHS", "").strip()
    allowed_bases: list[Path] = []
    if allowed_raw:
        for entry in allowed_raw.split(os.pathsep):
            entry = entry.strip()
            if not entry:
                continue
            try:
                allowed_bases.append(Path(entry).expanduser().resolve())
            except Exception:
                continue
    if not allowed_bases:
        # Fail closed: local path imports need an explicit allowlist, or an
        # explicit opt-in to the legacy cwd/repo-root default. Checked before the
        # existence test so an unconfigured server reveals nothing about the path.
        if not _unrestricted_import_opted_in():
            raise HTTPException(
                403,
                {
                    "error": "Path not allowed",
                    "message": (
                        "Local path imports are disabled. Set S2RS_IMPORT_ALLOWED_PATHS "
                        "to the folders that may be imported."
                    ),
                    "path": str(resolved),
                },
            )
        allowed_bases = [Path.cwd().resolve()]
        repo_root = Path(__file__).resolve().parent.parent
        if repo_root not in allowed_bases:
            allowed_bases.append(repo_root)

    if not resolved.exists():
        raise HTTPException(404, {"error": "Path not found", "path": str(resolved)})

    if not any(resolved == base or resolved.is_relative_to(base) for base in allowed_bases):
        raise HTTPException(403, {"error": "Path not allowed", "path": str(resolved)})

    if resolved.is_dir():
        if not (os.access(resolved, os.R_OK) and os.access(resolved, os.X_OK)):
            raise HTTPException(403, {"error": "Permission denied", "message": "Directory is not readable", "path": str(resolved)})
        # Fail closed on crafted trees that symlink collectors/node dirs outside the
        # chosen import root (allowlist only checks the top-level path).
        escaped = find_escaping_symlink(resolved)
        if escaped:
            raise HTTPException(
                400,
                {
                    "error": "Symlink escapes import root",
                    "message": "Directory import/rehydrate refuses symlinks that resolve outside the selected path",
                    "path": escaped,
                },
            )
    elif resolved.is_file():
        if not os.access(resolved, os.R_OK):
            raise HTTPException(403, {"error": "Permission denied", "message": "File is not readable", "path": str(resolved)})
    else:
        raise HTTPException(400, {"error": "Unsupported path", "message": "Path must be a file or directory", "path": str(resolved)})
    return resolved


async def _load_logs_for_hydration(report_id: str, limit: int = 5000) -> list:
    """Load persisted parsed logs for extended_diagnostics backfill."""
    if not isinstance(store, LocalReportStore):
        return []
    logs_path = store._report_logs_path(report_id)
    if not logs_path.exists():
        return []

    def _read():
        rows = deque(maxlen=limit)
        with open(logs_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
        return list(rows)

    return await asyncio.to_thread(_read)


def _hydration_source(payload: dict, extracted_root: str | None) -> str:
    return extracted_root or (payload.get("import_source_path") or "").strip() or ""


def _hydration_already_empty(payload: dict, source: str) -> bool:
    """True when this source was already parsed and produced no primary diagnostics."""
    attempt = payload.get("diagnostics_hydration")
    return (
        isinstance(attempt, dict)
        and attempt.get("result") == "empty"
        and attempt.get("source") == source
    )


def _remember_hydration(payload: dict, source: str, diagnostics: dict) -> None:
    payload["extended_diagnostics"] = diagnostics
    if _primary_diagnostics_populated(diagnostics):
        payload.pop("diagnostics_hydration", None)
    else:
        payload["diagnostics_hydration"] = {"source": source, "result": "empty"}


async def _load_payload(report_id: str):
    """Read a report payload from storage, raising HTTP errors on missing or oversized payloads."""
    try:
        payload = await store.read_report_payload(report_id)
    except ValueError as exc:
        raise HTTPException(413, {"error": "payload_too_large", "message": str(exc)})
    if not payload:
        raise _report_not_found(report_id)
    return payload


def _health_check_storage() -> tuple:
    try:
        if isinstance(store, LocalReportStore):
            import sqlite3

            with sqlite3.connect(store.db_path, timeout=2) as conn:
                conn.execute("SELECT 1")
            return True, "Local storage OK"
        return True, "Storage OK"
    except Exception as e:
        return False, str(e)[:120]

health_service.register_check("storage", _health_check_storage, AlertSeverity.CRITICAL)


async def _update_progress_safe(report_id: str, stage: str, pct: int, message: str, **extra):
    try:
        progress = {"stage": stage, "pct": pct, "message": message}
        progress.update(extra)
        await store.update_report_fields(report_id, {"progress_json": json.dumps(progress)})
    except Exception as e:
        logger.warning(f"Failed to update progress for {report_id}: {e}")


@api_router.post(
    "/reports/upload",
    response_model=UploadResponse,
    summary="Upload and queue a SingleStore Cluster Report",
    responses={400: {"model": ApiError}, 413: {"model": ApiError}},
)
async def upload_report(
    request: Request,
    file: UploadFile | None = File(None),
    report: UploadFile | None = File(None),
    anonymize: bool = Query(False),
    replace_duplicates: bool = Query(True),
):
    start_time = time.time()

    client_ip = request.client.host if request and request.client else "unknown"

    active_file = file or report
    if active_file is None:
        raise HTTPException(400, {
            "error": "No file uploaded",
            "message": "Send the file as multipart form-data field named 'file' (preferred) or 'report'.",
        })

    metric_filename = "[ANONYMIZED]" if anonymize else (active_file.filename or "")
    upload_id = record_upload_attempt(metric_filename, 0, client_ip)

    filename = active_file.filename or ""
    lower_name = filename.lower()
    if lower_name.endswith(".zip"):
        detected_format = "zip"
        ext = ".zip"
    elif lower_name.endswith(".tar.gz") or lower_name.endswith(".tgz"):
        detected_format = "tar.gz"
        ext = ".tar.gz"
    elif lower_name.endswith(".tar"):
        detected_format = "tar"
        ext = ".tar"
    elif lower_name.endswith(".gz"):
        detected_format = "gz"
        ext = ".gz"
    elif lower_name.endswith((".log", ".txt", ".json", ".tsv", ".cnf", ".conf")):
        detected_format = "sparse"
        ext = Path(lower_name).suffix
    else:
        raise HTTPException(400, {
            "error": "Unsupported file type",
            "message": (
                "Accepted formats: .zip, .tar.gz, .tgz, .tar, .gz, "
                ".log, .txt, .json, .tsv, .cnf, .conf"
            ),
            "filename": filename,
        })

    is_valid, sanitized_name = validate_filename(filename)
    if not is_valid:
        record_validation_failure("filename", {"filename": active_file.filename})
        record_security_event("invalid_filename", {"filename": active_file.filename, "ip": client_ip})
        raise HTTPException(400, {
            "error": "Invalid filename",
            "message": sanitized_name,
            "filename": active_file.filename
        })

    report_id = str(uuid.uuid4())
    tmp_path = UPLOAD_DIR / f"{report_id}{ext}"
    stub_created = False
    analysis_enqueued = False

    try:
        file_size = 0
        max_file_size = MAX_UPLOAD_SIZE_BYTES
        content_digest = hashlib.sha256()

        async with aiofiles.open(tmp_path, "wb") as out:
            while True:
                chunk = await active_file.read(CHUNK_SIZE)
                if not chunk:
                    break

                if file_size + len(chunk) > max_file_size:
                    await out.close()
                    tmp_path.unlink(missing_ok=True)
                    metrics.increment("uploads.rejected", tags={"reason": "size_exceeded"})
                    raise HTTPException(413, {
                        "error": "file_size_exceeded",
                        "message": f"File exceeds maximum size of {max_file_size // (1024**3)}GB",
                        "max_size_gb": max_file_size // (1024**3),
                        "filename": filename,
                    })

                file_size += len(chunk)
                content_digest.update(chunk)
                await out.write(chunk)

        validation_result = RequestValidator.validate_report_upload_request(filename, file_size)
        if not validation_result.is_valid:
            for error in validation_result.errors:
                record_validation_failure("upload", {"filename": filename, "error": error.message})
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(400, {
                "error": "Invalid file",
                "message": "File validation failed",
                "details": [e.message for e in validation_result.errors],
                "filename": filename,
            })

        # Content sniffing catches gzip-compressed tar misnamed as .tar and wrong types (.deb).
        if detected_format != "sparse":
            try:
                detected_format = ensure_supported_archive_format(str(tmp_path))
            except ValueError as e:
                record_validation_failure("archive", {"filename": filename, "reason": str(e)})
                tmp_path.unlink(missing_ok=True)
                raise HTTPException(400, {
                    "error": "invalid_archive",
                    "message": str(e),
                    "filename": filename,
                })

        if detected_format == "zip":
            import zipfile
            try:
                with zipfile.ZipFile(tmp_path, "r") as zf:
                    infos = zf.infolist()
                    if not infos:
                        record_validation_failure("zip", {"filename": filename, "reason": "empty"})
                        tmp_path.unlink(missing_ok=True)
                        raise HTTPException(400, {
                            "error": "invalid_zip",
                            "message": "Zip archive is empty",
                            "filename": filename,
                        })
                    if any((zi.flag_bits & 0x1) == 0x1 for zi in infos):
                        record_validation_failure("zip", {"filename": filename, "reason": "encrypted"})
                        tmp_path.unlink(missing_ok=True)
                        raise HTTPException(400, {
                            "error": "encrypted_zip",
                            "message": "Password-protected zip archives are not supported",
                            "filename": filename,
                        })
                    if len(infos) > 200000:
                        record_validation_failure("zip", {"filename": filename, "reason": "too_many_entries", "entries": len(infos)})
                        tmp_path.unlink(missing_ok=True)
                        raise HTTPException(400, {
                            "error": "zip_too_large",
                            "message": "Zip archive contains too many entries",
                            "filename": filename,
                        })
            except zipfile.BadZipFile:
                record_validation_failure("zip", {"filename": filename, "reason": "bad_zip"})
                tmp_path.unlink(missing_ok=True)
                raise HTTPException(400, {
                    "error": "invalid_zip",
                    "message": "Corrupted or unsupported zip archive",
                    "filename": filename,
                })
            except RuntimeError as e:
                msg = str(e).lower()
                if "password required" in msg or "encrypted" in msg:
                    record_validation_failure("zip", {"filename": filename, "reason": "encrypted_runtime"})
                    tmp_path.unlink(missing_ok=True)
                    raise HTTPException(400, {
                        "error": "encrypted_zip",
                        "message": "Password-protected zip archives are not supported",
                        "filename": filename,
                    })
                raise
        elif detected_format in {"tar.gz", "tar", "gz"}:
            try:
                if detected_format == "tar.gz":
                    budget = MAX_DECOMPRESSED_BUDGET
                    with tarfile.open(tmp_path, "r:gz") as tf:
                        for member in tf:
                            if member.isfile():
                                budget -= member.size or 0
                                if budget < 0:
                                    raise HTTPException(400, {
                                        "error": "decompression_bomb",
                                        "message": "Archive decompressed size exceeds safety limit (50 GB)",
                                        "filename": filename,
                                    })
                elif detected_format == "tar":
                    with tarfile.open(tmp_path, "r:") as tf:
                        for _member in tf:
                            pass
                else:
                    budget = MAX_DECOMPRESSED_BUDGET
                    with gzip.open(tmp_path, "rb") as gf:
                        while True:
                            chunk = gf.read(1024 * 1024)
                            if not chunk:
                                break
                            budget -= len(chunk)
                            if budget < 0:
                                raise HTTPException(400, {
                                    "error": "decompression_bomb",
                                    "message": "Archive decompressed size exceeds safety limit (50 GB)",
                                    "filename": filename,
                                })
            except Exception as e:
                normalized = _normalize_archive_exception(e, str(tmp_path))
                record_validation_failure("archive", {"filename": filename, "reason": str(normalized)})
                tmp_path.unlink(missing_ok=True)
                raise HTTPException(400, {
                    "error": "invalid_archive",
                    "message": str(normalized),
                    "filename": filename,
                })

        upload_duration = (time.time() - start_time) * 1000
        perf.record_request("/reports/upload", upload_duration, 200)
        record_upload_complete(report_id, metric_filename, upload_duration, "success")

        report_doc = {
            "id": report_id,
            "report_name": sanitized_name,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
            "status": "processing",
            "file_size": file_size,
            "progress": {
                "stage": "queued",
                "pct": 0,
                "message": "Upload complete. Starting extraction...",
                "nodes_discovered": 0,
                "files_processed": 0,
                "log_lines_indexed": 0,
            },
        }
        stored_report_name = "Anonymized Report" if anonymize else sanitized_name
        upload_fingerprint = f"sha256:{content_digest.hexdigest()}"
        content_fingerprint = upload_fingerprint if replace_duplicates else None
        duplicate_notice = await _duplicate_report_notice(
            upload_fingerprint, exclude_id=report_id, replace_duplicates=replace_duplicates
        )
        replaces_report_ids = duplicate_notice["replaces_report_ids"]
        await store.create_report_stub(
            report_id,
            stored_report_name,
            file_size,
            detected_format,
            content_fingerprint=content_fingerprint,
        )
        stub_created = True
        await store.update_report_fields(report_id, {"progress_json": json.dumps(report_doc["progress"])})

        try:
            await _enqueue_analysis(
                report_id,
                archive_path=str(tmp_path),
                file_size=file_size,
                remove_source_after_parse=True,
                anonymize=anonymize,
                report_name=sanitized_name,
            )
            analysis_enqueued = True
        except Exception:
            try:
                await store.delete_report(report_id)
                stub_created = False
            except Exception:
                logger.warning(
                    "Failed to remove orphan report stub %s after enqueue failure",
                    report_id,
                    exc_info=True,
                )
            raise

        audit.log(
            action="report_upload",
            resource="report",
            resource_id=report_id,
            actor="anonymous",
            result="success",
            details={
                "filename": "[ANONYMIZED]" if anonymize else sanitized_name,
                "size": file_size,
                "duration_ms": upload_duration,
                "anonymized": anonymize,
                "replaces_report_ids": replaces_report_ids,
            },
            ip_address=client_ip,
        )

        return {
            "id": report_id,
            "status": "processing",
            "file_size": file_size,
            "detected_format": detected_format,
            "anonymized": anonymize,
            **duplicate_notice,
            "message": _duplicate_message("Report uploaded and queued for processing", duplicate_notice),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Upload failed: %s", _redact_sensitive(str(e), 500), exc_info=True)
        if tmp_path.exists() and not analysis_enqueued:
            tmp_path.unlink(missing_ok=True)
        if stub_created and not analysis_enqueued:
            try:
                await store.delete_report(report_id)
            except Exception:
                logger.warning(
                    "Failed to remove orphan report stub %s after upload failure",
                    report_id,
                    exc_info=True,
                )
        record_upload_complete(report_id, active_file.filename or "", (time.time() - start_time) * 1000, "error")
        record_security_event(
            "upload_error",
            {"error": _redact_sensitive(str(e)), "ip": client_ip},
        )
        error_detail = {
            "error": "Upload failed",
            "message": _client_error_message(e),
            "report_id": report_id if "report_id" in locals() else None,
        }
        raise HTTPException(500, error_detail)


@api_router.options("/reports/upload")
async def upload_report_options():
    return Response(status_code=204)


@api_router.post(
    "/reports/import",
    response_model=UploadResponse,
    summary="Import a local SingleStore Cluster Report path",
    responses={400: {"model": ApiError}, 403: {"model": ApiError}},
)
async def import_report(request: Request):
    if os.environ.get('S2RS_DISABLE_LOCAL_IMPORT', '').strip().lower() in {'1', 'true', 'yes', 'y'}:
        raise HTTPException(403, {"error": "Local import is disabled"})
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, {"error": "Local import is not supported by this storage backend"})

    try:
        body = await request.json()
    except Exception:
        body = {}
    raw_anonymize = body.get("anonymize", False)
    if isinstance(raw_anonymize, str):
        anonymize = raw_anonymize.strip().lower() not in {"0", "false", "no", "off", "n"}
    else:
        anonymize = bool(raw_anonymize)
    raw_path = (body.get("path") or "").strip()
    anonymize = body.get("anonymize", False)
    if not isinstance(anonymize, bool):
        raise HTTPException(400, {"error": "anonymize must be a boolean"})
        raise HTTPException(
            400,
            {
                "error": "Invalid anonymize option",
                "message": "anonymize must be a boolean",
            },
        )
    replace_duplicates = body.get("replace_duplicates", True)
    if not isinstance(replace_duplicates, bool):
        raise HTTPException(400, {"error": "replace_duplicates must be a boolean"})
    resolved = _resolve_allowed_import_path(raw_path)

    if resolved.is_dir():
        detected_format = "directory"
        file_size = 0
        scanned = 0
        try:
            for fp in resolved.rglob("*"):
                if fp.is_file():
                    try:
                        file_size += fp.stat().st_size
                    except Exception:
                        pass
                    scanned += 1
                    if scanned >= 50000:
                        break
        except Exception:
            pass
        report_name = resolved.name or "Imported directory"
    elif resolved.is_file():
        lower_name = resolved.name.lower()
        if lower_name.endswith(".zip"):
            detected_format = "zip"
        elif lower_name.endswith(".tar.gz") or lower_name.endswith(".tgz"):
            detected_format = "tar.gz"
        elif lower_name.endswith(".tar"):
            detected_format = "tar"
        elif lower_name.endswith(".gz"):
            detected_format = "gz"
        elif lower_name.endswith((".log", ".txt", ".json", ".tsv", ".cnf", ".conf")):
            detected_format = "sparse"
        else:
            raise HTTPException(400, {
                "error": "Unsupported file type",
                "message": (
                    "Accepted formats: .zip, .tar.gz, .tgz, .tar, .gz, "
                    ".log, .txt, .json, .tsv, .cnf, .conf, or a directory"
                ),
                "path": str(resolved),
            })
        if detected_format != "sparse":
            try:
                detected_format = ensure_supported_archive_format(str(resolved))
            except ValueError as e:
                raise HTTPException(400, {
                    "error": "invalid_archive",
                    "message": str(e),
                    "path": str(resolved),
                })
        try:
            file_size = resolved.stat().st_size
        except Exception:
            file_size = 0
        report_name = resolved.name
    else:
        raise HTTPException(400, {"error": "Unsupported path", "message": "Path must be a file or directory", "path": str(resolved)})

    if len(report_name) > 255:
        report_name = report_name[:255]

    report_id = str(uuid.uuid4())
    client_ip = request.client.host if request and request.client else "unknown"

    # Always fingerprint so a duplicate can be reported even when the caller opts
    # out of replacement; only persist it when replacement is enabled.
    lookup_fingerprint: str | None = None
    if detected_format == "directory":
        lookup_fingerprint = _directory_fingerprint(resolved)
    else:
        try:
            lookup_fingerprint = await asyncio.to_thread(_sha256_file, resolved)
        except OSError:
            logger.warning("Could not fingerprint import source; duplicates will be kept")
    content_fingerprint = lookup_fingerprint if replace_duplicates else None
    duplicate_notice = await _duplicate_report_notice(
        lookup_fingerprint, exclude_id=report_id, replace_duplicates=replace_duplicates
    )
    replaces_report_ids = duplicate_notice["replaces_report_ids"]

    stored_report_name = "Anonymized Report" if anonymize else report_name
    await store.create_report_stub(
        report_id,
        stored_report_name,
        file_size,
        detected_format,
        content_fingerprint=content_fingerprint,
    )
    await store.update_report_fields(report_id, {"progress_json": json.dumps({
        "stage": "queued",
        "pct": 0,
        "message": "Import queued. Starting parsing...",
        "nodes_discovered": 0,
        "files_processed": 0,
        "log_lines_indexed": 0,
    })})

    try:
        await _enqueue_analysis(
            report_id,
            archive_path=str(resolved),
            file_size=file_size,
            remove_source_after_parse=False,
            anonymize=anonymize,
            report_name=report_name,
        )
    except Exception:
        try:
            await store.delete_report(report_id)
        except Exception:
            logger.warning(
                "Failed to remove orphan report stub %s after import enqueue failure",
                report_id,
                exc_info=True,
            )
        raise

    audit.log(
        action="report_import",
        resource="report",
        resource_id=report_id,
        actor="anonymous",
        result="success",
        details={
            "path": "[ANONYMIZED]" if anonymize else str(resolved),
            "detected_format": detected_format,
            "size": file_size,
            "anonymized": anonymize,
            "replaces_report_ids": replaces_report_ids,
        },
        ip_address=client_ip,
    )

    return {
        "id": report_id,
        "status": "processing",
        "file_size": file_size,
        "detected_format": detected_format,
        "anonymized": anonymize,
        **duplicate_notice,
        "message": _duplicate_message("Report import queued for processing", duplicate_notice),
    }


def _extracted_keep_cap_bytes() -> int:
    """Max decompressed bytes to keep on disk for raw search (env-tunable).

    ``S2RS_MAX_EXTRACTED_KEEP_GB=0`` (or any non-positive value) disables
    retention. Unset / invalid values keep the default 2 GB cap.
    """
    return max_extracted_keep_bytes()


def _under_extracted_keep_cap(path: str | None) -> bool:
    """True if the extracted payload should be persisted for raw search.

    For archives (``path is None``) this only answers whether retention is
    enabled at all; callers must measure the persisted tree afterward and
    discard it when over the cap. For directory imports (``path`` set) we
    measure the directory size on disk before retaining the path.
    """
    cap = _extracted_keep_cap_bytes()
    if cap <= 0:
        return False
    if path is None:
        return True
    try:
        total = 0
        for fp in Path(path).rglob("*"):
            if fp.is_file():
                try:
                    total += fp.stat().st_size
                except OSError:
                    pass
                if total > cap:
                    return False
        return total <= cap
    except Exception:
        return False


def _discard_owned_extracted_if_over_cap(report_id: str, parsed: dict) -> None:
    """Drop archive-retained extract trees that exceed the keep cap.

    Directory imports never pass through here with an owned tree: they only
    record the existing import path when already under the cap.
    """
    extracted_path = str(parsed.get("extracted_path") or "")
    if not extracted_path or _under_extracted_keep_cap(extracted_path):
        return
    if not isinstance(store, LocalReportStore):
        parsed.pop("extracted_path", None)
        return
    owned_root = str(store._extracted_dir(report_id))
    try:
        resolved = str(Path(extracted_path).resolve())
        owned_resolved = str(Path(owned_root).resolve())
    except OSError:
        parsed.pop("extracted_path", None)
        return
    if resolved == owned_resolved or resolved.startswith(owned_resolved + os.sep):
        shutil.rmtree(owned_root, ignore_errors=True)
    parsed.pop("extracted_path", None)
    logger.info(
        "Discarded extracted tree for %s: exceeds S2RS_MAX_EXTRACTED_KEEP_GB cap",
        report_id,
    )


async def _parse_report_background(
    report_id: str,
    archive_path: str,
    file_size: int,
    *,
    remove_source_after_parse: bool = False,
    anonymize: bool = False,
    report_name: str | None = None,
    lease_worker_id: str | None = None,
    lease_seconds: int = 300,
):
    start_time = time.time()
    loop = asyncio.get_running_loop()
    # When the analysis lease is reclaimed mid-parse, skip persist and source
    # deletion so a successor worker (or an already-ready report) is not clobbered.
    lease_lost = False
    scratch = ExitStack()

    try:
        raw_spool = timeline = None
        timeline_enabled = (
            isinstance(store, LocalReportStore)
            and max_timeline_rows() > 0
            and max_timeline_keep_bytes() > 0
            and max_retained_bytes() > 0
        )
        if timeline_enabled:
            raw_spool = Path(scratch.enter_context(tempfile.TemporaryDirectory(prefix="s2rs-tracelog-"))) / "entries.jsonl"
            index_dir = scratch.enter_context(tempfile.TemporaryDirectory(prefix=".timeline-", dir=store.base_dir))
            timeline = Path(index_dir) / "tracelogs.sqlite"

        await _update_progress_safe(report_id, "extracting", 5, "Discovering report structure...", files_processed=0)

        progress_state = {"files": 0, "nodes": 0, "logs": 0}

        def progress_callback(stage, files=0, nodes=0, logs=0, message=""):
            progress_state["files"] += files
            progress_state["nodes"] = max(progress_state["nodes"], nodes)
            progress_state["logs"] += logs
            progress_message = (
                f"Parsing... {progress_state['files']} files, "
                f"{progress_state['logs']} log lines"
            )
            if not anonymize and message:
                progress_message = message
            asyncio.run_coroutine_threadsafe(
                _update_progress_safe(report_id, stage,
                    min(90, 10 + (progress_state["files"] * 80 // max(progress_state["nodes"] * 50, 1))),
                    progress_message or f"Parsing... {progress_state['files']} files, {progress_state['logs']} log lines",
                    nodes_discovered=progress_state["nodes"],
                    files_processed=progress_state["files"],
                    log_lines_indexed=progress_state["logs"],
                ),
                loop
            )

        if os.path.isfile(archive_path) and Path(archive_path).suffix.lower() in SPARSE_INPUT_SUFFIXES:
            parsed = await loop.run_in_executor(
                None, parse_sparse_report_file, archive_path, report_name or os.path.basename(archive_path), raw_spool
            )
        elif os.path.isdir(archive_path):
            parsed = await loop.run_in_executor(
                None, parse_report_directory, archive_path, os.path.basename(archive_path), progress_callback, raw_spool
            )
            parsed["detected_format"] = "directory"
            if not anonymize:
                # Directory imports already live on disk. Non-anonymized reports
                # may retain the source path for rehydration and raw log search.
                parsed["import_source_path"] = str(archive_path)
                if _under_extracted_keep_cap(archive_path):
                    parsed["extracted_path"] = str(archive_path)
        else:
            persist_to = None
            # An anonymized report never persists raw extracted files. The parser
            # may use temporary extraction space, which is cleaned after parsing.
            if not anonymize and _under_extracted_keep_cap(None) and max_retained_bytes() > 0:
                persist_to = str(store._extracted_dir(report_id)) if isinstance(store, LocalReportStore) else None
            if process_isolation_enabled():
                parsed = await parse_archive_isolated(archive_path, persist_to, raw_spool)
            else:
                parsed = await loop.run_in_executor(
                    None,  # type: ignore[arg-type]
                    parse_report_archive_streaming,  # type: ignore[arg-type]
                    archive_path,
                    progress_callback,
                    persist_to,
                    raw_spool,
                )
            if not remove_source_after_parse and not anonymize:
                parsed["import_source_path"] = str(archive_path)
            # Archive retention is decided before size is known; enforce the keep
            # cap against the persisted tree and fall back to parsed search.
            _discard_owned_extracted_if_over_cap(report_id, parsed)

        # Recommendations are produced during parse; this stage covers
        # deployment inference + optional anonymization. Both must stay off the
        # asyncio event loop — anonymize_report is CPU-heavy on large clusters
        # and previously froze /api/* (UI "Network Error") until quit.
        await _update_progress_safe(
            report_id, "analyzing", 90, "Inferring deployment method..."
        )

        def _infer_deployment() -> dict:
            return infer_deployment_method(
                parsed.get("nodes", []),
                parsed.get("cluster_overview", {}),
                parsed.get("report_root"),
            )

        # The parser infers deployment from the report tree before scoring. An
        # archive's scratch tree is gone by now, so re-inferring would drop
        # tree-only signals such as kube-metadata and disagree with the scores.
        if parsed.get("deployment_method"):
            deployment = {
                "method": parsed.get("deployment_method"),
                "confidence": parsed.get("deployment_confidence"),
                "signals": parsed.get("deployment_signals"),
            }
        else:
            deployment = await loop.run_in_executor(None, _infer_deployment)
        deployment_method = deployment.get("method")
        deployment_confidence = deployment.get("confidence")
        deployment_signals = deployment.get("signals")
        parsed["deployment_method"] = deployment_method
        parsed["deployment_confidence"] = deployment_confidence
        parsed["deployment_signals"] = deployment_signals

        timeline_count = len(parsed.get("logs") or [])

        def write_timeline(rows):
            nonlocal timeline_count
            timeline_count = build_timeline(timeline, rows)

        timeline_options = {}
        if raw_spool is not None and raw_spool.is_file():
            timeline_options = {"log_rows": partial(json_lines, raw_spool), "write_timeline": write_timeline}

        if anonymize:
            await _update_progress_safe(
                report_id, "analyzing", 92, "Anonymizing sensitive values..."
            )
            parsed, privacy_manifest = await loop.run_in_executor(
                None, partial(anonymize_report, parsed, **timeline_options)
            )
            deployment_method = parsed.get("deployment_method")
            deployment_confidence = parsed.get("deployment_confidence")
            deployment_signals = parsed.get("deployment_signals")
            logger.info(
                "Anonymized report %s with %d replacement(s)",
                report_id,
                privacy_manifest["replacements"],
            )
        else:
            if timeline_options:
                await asyncio.to_thread(write_timeline, json_lines(raw_spool))
            parsed["privacy"] = {
                "anonymized": False,
                "scheme": "none",
            }

        # If the operator deleted this report while parsing was in flight, stop
        # before any payload/log persistence. Storage write fences also refuse
        # resurrecting writes, but exiting here avoids wasted work and keeps
        # extracted scratch from being retained for a gone report.
        if await store.get_report_fields(report_id, fields=["id"]) is None:
            logger.info(
                "Report %s deleted during parse; discarding analysis results",
                report_id,
            )
            if isinstance(store, LocalReportStore):
                extracted = store._extracted_dir(report_id)
                if extracted.exists():
                    shutil.rmtree(extracted, ignore_errors=True)
                report_dir = store._report_payload_path(report_id).parent
                if report_dir.exists():
                    shutil.rmtree(report_dir, ignore_errors=True)
            return False

        recs = parsed.get("recommendations", [])
        assessment_status = assess_coverage(parsed.get("collector_coverage") or {}, recs)
        health_score, health_grade, cluster_risk_score = assessed_health_metrics(recs, assessment_status)

        overview = parsed.get("cluster_overview", {})
        logs = parsed.pop("logs", [])

        # Lease may have been reclaimed during the long parse/anonymize window.
        # Refuse to persist so a successor worker cannot be overwritten.
        if not await _analysis_lease_held(report_id, lease_worker_id, lease_seconds):
            lease_lost = True
            logger.warning(
                "Lost analysis lease for report %s before persist; skipping writes",
                report_id,
            )
            return False

        if isinstance(store, LocalReportStore):
            if logs:
                await store.write_report_logs(report_id, logs)
            if timeline is not None:
                if not timeline.is_file():
                    await asyncio.to_thread(write_timeline, logs)
                tl_cap = max_timeline_keep_bytes()
                retained_cap = max_retained_bytes()
                effective_tl_cap = min(tl_cap, retained_cap) if (tl_cap > 0 and retained_cap > 0) else 0
                tl_size = timeline.stat().st_size if timeline.is_file() else 0
                if effective_tl_cap > 0 and tl_size <= effective_tl_cap:
                    if not await asyncio.to_thread(store.publish_timeline, report_id, timeline, lease_worker_id):
                        lease_lost = True
                        return False
                elif timeline.is_file():
                    logger.info(
                        "Discarded tracelogs.sqlite for %s (%d bytes exceeds cap %d)",
                        report_id,
                        tl_size,
                        effective_tl_cap,
                    )
                    timeline.unlink(missing_ok=True)
                    timeline_count = len(logs)

        # Persist the extracted report root path so /logs/search can run raw
        # tracelog search with context. Empty/missing path => fallback to the
        # parsed-log storage search (no context).
        extracted_path = parsed.pop("extracted_path", "") or ""
        if extracted_path and isinstance(store, LocalReportStore):
            try:
                await store.set_extracted_path(report_id, extracted_path)
            except Exception as exc:
                logger.warning("Failed to record extracted_path for %s: %s", report_id, exc)

        update_doc = {
            "status": "ready",
            "parsed_at": parsed.get("parsed_at"),
            "detected_format": parsed.get("detected_format", "unknown"),
            "input_mode": parsed.get("input_mode", "bundle"),
            "capabilities": parsed.get("capabilities", {}),
            "privacy": parsed.get("privacy", {}),
            "parse_warnings": parsed.get("parse_warnings", []),
            "node_count": parsed.get("raw_node_count", 0),
            "version": overview.get("version"),
            "assessment_status": assessment_status,
            "health_score": health_score,
            "health_grade": health_grade,
            "recommendation_count": len(recs),
            "cluster_risk_score": cluster_risk_score,
            "cluster_overview": overview,
            "nodes": parsed.get("nodes", []),
            "databases": parsed.get("databases", []),
            "storage": parsed.get("storage", []),
            "table_storage": parsed.get("table_storage", {}),
            "queries": parsed.get("queries", []),
            "events": parsed.get("events", []),
            "pipelines": parsed.get("pipelines", []),
            "log_summary": parsed.get("log_summary", {}),
            "log_count": timeline_count,
            "recommendations": recs,
            "incident_clusters": parsed.get("incident_clusters", []),
            "workload_management": parsed.get("workload_management", []),
            "replication_status": parsed.get("replication_status", []),
            "config_health": parsed.get("config_health", {}),
            "backup_history": _as_row_list(parsed.get("backup_history")),
            "resource_pools": parsed.get("resource_pools", []),
            "database_disk_usage": parsed.get("database_disk_usage", []),
            "partitions": parsed.get("partitions", {}),
            "pressure_events_per_hour": parsed.get("pressure_events_per_hour", {}),
            "memory_utilization": parsed.get("memory_utilization", {}),
            "alloc_memory": parsed.get("alloc_memory") or {},
            "disk_intelligence": parsed.get("disk_intelligence", {}),
            "disk_reclamation": parsed.get("disk_reclamation", {}),
            "cluster_overhead": parsed.get("cluster_overhead", {}),
            "blobs_referenced_delta": parsed.get("blobs_referenced_delta", {}),
            # Overview dashboard aggregates — computed in parsers.py but easy to
            # omit from the persisted payload; without these, /overview returns
            # empty backup/process/layout/event panels after a successful parse.
            "cluster_layout": parsed.get("cluster_layout", {}),
            "log_timeframe": parsed.get("log_timeframe", {}),
            "backup_summary": parsed.get("backup_summary", {}),
            "process_health": parsed.get("process_health", {}),
            "node_events": parsed.get("node_events", []),
            "rebalance_events": parsed.get("rebalance_events", {}),
            "query_analysis": parsed.get("query_analysis", {}),
            "query_patterns": parsed.get("query_patterns", {}),
            "replication_lag_patterns": parsed.get("replication_lag_patterns", {}),
            "long_running_transactions": parsed.get("long_running_transactions", {}),
            "extended_diagnostics": parsed.get("extended_diagnostics", {}),
            "collector_availability": parsed.get("collector_availability", {}),
            "collector_coverage": parsed.get("collector_coverage") or {},
            "version_history": parsed.get("version_history", []),
            "availability_groups": parsed.get("availability_groups", []),
            "users": parsed.get("users", []),
            "detected_log_patterns": parsed.get("detected_log_patterns", []),
            "dmesg_events": parsed.get("dmesg_events", []),
            "deployment_method": deployment_method,
            "deployment_confidence": deployment_confidence,
            "deployment_signals": deployment_signals,
            "memory_ceiling_assessment": parsed.get("memory_ceiling_assessment")
            or memory_ceiling_assessment(deployment_method),
            "swap_assessment": parsed.get("swap_assessment") or swap_assessment(deployment_method),
            "progress": {
                "stage": "complete", "pct": 100,
                "message": f"Analysis complete. {parsed.get('raw_node_count', 0)} nodes, {timeline_count} tracelog entries, {len(recs)} recommendations",
                "nodes_discovered": parsed.get("raw_node_count", 0),
                "files_processed": progress_state.get("files", 0),
                "log_lines_indexed": timeline_count,
            },
        }
        if not anonymize:
            update_doc["import_source_path"] = parsed.get("import_source_path")

        # Persist report.json before flipping SQLite status to ready. Marking ready
        # first leaves a crash window where list/status show ready but overview 404s
        # forever (recovery only rewrites `processing` rows).
        if isinstance(store, LocalReportStore):
            meta = await store.get_report_fields(report_id, fields=["report_name", "uploaded_at", "file_size", "detected_format"])
            payload = dict(update_doc)
            payload["id"] = report_id
            payload["report_name"] = meta.get("report_name") if meta else ""
            payload["uploaded_at"] = meta.get("uploaded_at") if meta else datetime.now(timezone.utc).isoformat()
            payload["file_size"] = meta.get("file_size") if meta else None
            payload["detected_format"] = meta.get("detected_format") if meta else payload.get("detected_format")
            await store.write_report_payload(report_id, payload)

        await store.update_report_fields(report_id, {
            "status": "ready",
            "node_count": parsed.get("raw_node_count", 0),
            "version": overview.get("version"),
            "health_score": health_score,
            "recommendation_count": len(recs),
            "cluster_risk_score": cluster_risk_score,
            "deployment_method": deployment_method,
            "deployment_confidence": deployment_confidence,
            "deployment_signals": (",".join(deployment_signals) if isinstance(deployment_signals, list) else deployment_signals) or None,
            "progress_json": json.dumps(update_doc["progress"]),
        })

        duration_ms = (time.time() - start_time) * 1000
        record_parsing_duration(report_id, duration_ms, "success")
        metrics.gauge("parsing.last_duration_ms", duration_ms)
        version_text = str(overview.get("version") or "")
        version_match = re.search(r"(\d+)", version_text)
        telemetry.record("parse_complete", {
            "duration_ms": int(duration_ms),
            "checker_ids": [row.get("checker_id", "") for row in recs[:20]],
            "input_mode": parsed.get("input_mode", "bundle"),
            "engine_major": int(version_match.group(1)) if version_match else None,
            "node_count": parsed.get("raw_node_count", 0),
            "status": "success",
        })

        logger.info(f"Report {report_id} parsed: {parsed.get('raw_node_count', 0)} nodes, {len(logs)} logs, {len(recs)} recs in {duration_ms:.0f}ms")
        return True

    except Exception as e:
        duration_ms = (time.time() - start_time) * 1000
        record_parsing_duration(report_id, duration_ms, "error")
        stored_error = "Report parsing failed" if anonymize else str(e)
        if anonymize:
            logger.error(
                "Parsing failed for anonymized report %s (%s)",
                report_id,
                type(e).__name__,
            )
        else:
            logger.error(f"Parsing failed for {report_id}: {e}", exc_info=True)
        log_anomaly(
            "parsing_failure",
            AlertSeverity.ERROR,
            {"report_id": report_id, "error": stored_error},
        )

        # A reclaimed lease means another worker owns this report — do not
        # downgrade a successor's ready/error state from this stale failure.
        if not await _analysis_lease_held(report_id, lease_worker_id, lease_seconds):
            lease_lost = True
            logger.warning(
                "Lost analysis lease for report %s after parse failure; "
                "skipping error status write",
                report_id,
            )
            return False

        # Never downgrade a report that already reached ready. Upload cleanup in
        # ``finally`` runs even when a later reclaim/retry fails on a deleted
        # source, and overwriting ready would hide a completed analysis.
        existing = await store.get_report_fields(report_id, fields=["status"])
        if existing and existing.get("status") == "ready":
            logger.warning(
                "Preserving ready status for %s after later parse failure (%s)",
                report_id,
                type(e).__name__,
            )
            return True

        await store.update_report_fields(report_id, {
            "status": "error",
            "error": stored_error,
            "progress_json": json.dumps(
                {"stage": "failed", "pct": 0, "message": stored_error}
            ),
        })
        if isinstance(store, LocalReportStore):
            try:
                await asyncio.to_thread(scrub_report_heavy_artifacts, store, report_id)
            except Exception:
                logger.debug("Failed scrubbing heavy artifacts for failed report %s", report_id, exc_info=True)
        return False
    finally:
        scratch.close()
        # Only delete temp upload files under UPLOAD_DIR — never user-provided
        # import paths. Never delete after lease loss: the successor may still
        # need the staged archive.
        if remove_source_after_parse and not lease_lost:
            try:
                src = Path(archive_path).resolve()
                if src.is_file() and src.parent.resolve() == UPLOAD_DIR.resolve():
                    src.unlink(missing_ok=True)
            except Exception:
                pass


@api_router.get("/reports")
async def list_reports(
    response: Response,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    offset, limit = validate_offset_limit(offset, limit, MAX_PAGE_SIZE)
    rows = await store.list_reports(limit=limit, offset=offset)
    count_reports = getattr(store, "count_reports", None)
    try:
        total = await count_reports() if count_reports else offset + len(rows)
    except NotImplementedError:
        total = offset + len(rows)
    response.headers["X-Total-Count"] = str(total)
    if isinstance(store, LocalReportStore):
        for row in rows:
            if row.get("status") != "ready":
                row["diagnostics_ready"] = False
                hs, hg, crs = _resolve_health_metrics({
                    "health_score": row.get("health_score"),
                    "cluster_risk_score": row.get("cluster_risk_score"),
                })
                row["health_score"] = hs
                row["health_grade"] = hg
                row["cluster_risk_score"] = crs
                row["assessment_status"] = None
                continue
            try:
                payload = await store.read_report_payload(row["id"])
                if payload:
                    hs, hg, crs = _resolve_health_metrics(payload)
                    row["health_score"] = hs
                    row["health_grade"] = hg
                    row["cluster_risk_score"] = crs
                    row["assessment_status"] = report_assessment_status(payload)
                dx = (payload or {}).get("extended_diagnostics") or {}
                row["diagnostics_ready"] = _primary_diagnostics_populated(dx)
            except Exception:
                row["diagnostics_ready"] = False
    return rows


@api_router.get(
    "/reports/{report_id}/status",
    response_model=ReportStatusResponse,
    summary="Get analysis status and progress",
    responses={404: {"model": ApiError}},
)
async def get_report_status(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        record_validation_failure("report_id", {"report_id": report_id})
        raise HTTPException(400, e.message)

    logger.info(f"Fetching status for report {report_id}")
    doc = await store.get_report_fields(report_id, fields=["id", "status", "error", "progress_json", "deployment_method", "deployment_confidence", "deployment_signals", "detected_format", "file_size"])
    if not doc:
        logger.warning(f"Report {report_id} not found in database")
        raise _report_not_found(report_id)
    
    logger.info(f"Report {report_id} status: {doc.get('status')}")
    progress_json = doc.get("progress_json")
    progress = None
    if progress_json:
        try:
            progress = json.loads(progress_json)
        except Exception as e:
            logger.error(f"Failed to parse progress_json for {report_id}: {e}")
    return {
        "id": report_id,
        "status": doc.get("status"),
        "error": doc.get("error"),
        "progress": progress,
        "detected_format": doc.get("detected_format"),
        "file_size": doc.get("file_size"),
        "deployment_method": doc.get("deployment_method"),
        "deployment_confidence": doc.get("deployment_confidence"),
        "deployment_signals": doc.get("deployment_signals"),
    }


@api_router.get("/reports/{report_id}/overview")
async def get_report_overview(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        record_validation_failure("report_id", {"report_id": report_id})
        raise HTTPException(400, e.message)

    logger.info(f"Fetching overview for report {report_id}")

    if not isinstance(store, LocalReportStore):
        logger.warning("Overview endpoint called with non-LocalReportStore")
        raise HTTPException(501, "Overview endpoint is only supported in local storage mode")
    
    payload = await _load_payload(report_id)
    logger.info("Report payload loaded for %s, extracting overview data", report_id)

    dx = payload.get("extended_diagnostics") or {}
    if not _primary_diagnostics_populated(dx):
        extracted_root = await store.get_extracted_path(report_id)
        source = _hydration_source(payload, extracted_root)
        # Cache both populated and empty results without altering the shared payload.
        cached = store.get_overview_diagnostics(report_id, payload, source)
        if cached is not None:
            dx = cached
        elif not _hydration_already_empty(payload, source):
            all_logs = await _load_logs_for_hydration(report_id)
            dx = await asyncio.to_thread(
                hydrate_extended_diagnostics,
                payload,
                all_logs,
                None,
                source or None,
                payload.get("report_name"),
            )
            store.cache_overview_diagnostics(report_id, payload, source, dx)

    payload = project_saved_findings(payload)
    hs, hg, crs = _resolve_health_metrics(payload)
    result = {
        "cluster_overview": resolve_cluster_overview(payload),
        "topology_inventory": [
            {"hostname": n.get("hostname"), "role": n.get("role"),
             "port": (n.get("show_variables") or {}).get("port") or (n.get("config") or {}).get("port")}
            for n in payload.get("nodes") or [] if isinstance(n, dict)
        ],
        "recommendations": payload.get("recommendations", []),
        "events": payload.get("events", []),
        "report_name": payload.get("report_name"),
        "uploaded_at": payload.get("uploaded_at"),
        "status": payload.get("status"),
        "input_mode": payload.get("input_mode"),
        "capabilities": sanitize_capabilities(payload.get("capabilities")),
        "parse_warnings": sanitize_parse_warnings(payload.get("parse_warnings")),
        "assessment_status": report_assessment_status(payload),
        "coverage": _report_coverage(payload, hs),
        "health_score": hs,
        "health_grade": hg,
        "cluster_risk_score": crs,
        "node_count": payload.get("node_count", payload.get("raw_node_count", 0)),
        "version": payload.get("version"),
        "log_summary": payload.get("log_summary", {}),
        "database_disk_usage": resolve_database_disk_usage(payload),
        "availability_groups": payload.get("availability_groups", []),
        "version_history": payload.get("version_history", []),
        "detected_log_patterns": payload.get("detected_log_patterns", []),
        "dmesg_events": payload.get("dmesg_events", []),
        "detected_format": payload.get("detected_format"),
        "file_size": payload.get("file_size"),
        "deployment_method": payload.get("deployment_method"),
        "deployment_confidence": payload.get("deployment_confidence"),
        "deployment_signals": payload.get("deployment_signals"),
        "memory_ceiling_assessment": payload.get("memory_ceiling_assessment"),
        "swap_assessment": payload.get("swap_assessment"),
        "log_count": payload.get("log_count", 0),
        "progress": payload.get("progress", {}),
        "cluster_layout": resolve_partition_layout(payload),
        "log_timeframe": payload.get("log_timeframe", {}),
        "backup_summary": payload.get("backup_summary", {}),
        "backup_history": _as_row_list(payload.get("backup_history")),
        "pressure_events_per_hour": payload.get("pressure_events_per_hour", {}),
        "memory_utilization": resolve_memory_utilization(payload),
        "process_health": payload.get("process_health", {}),
        "query_patterns": payload.get("query_patterns", {}),
        "replication_lag_patterns": payload.get("replication_lag_patterns", {}),
        "replication_status": payload.get("replication_status", []),
        "long_running_transactions": payload.get("long_running_transactions", {}),
        "node_events": payload.get("node_events", []),
        "rebalance_events": payload.get("rebalance_events", {}),
        "incident_clusters": resolve_incident_clusters(payload),
        "extended_diagnostics": dx,
        "collector_availability": payload.get("collector_availability") or dx.get("collector_availability") or {},
        "diagnostics_ready": _primary_diagnostics_populated(dx),
    }
    logger.info("Overview data prepared for %s: node_count=%s, health_score=%s", report_id, result.get('node_count'), result.get('health_score'))
    return result


@api_router.post("/reports/{report_id}/rehydrate-diagnostics")
async def rehydrate_report_diagnostics(report_id: str, request: Request):
    """Re-build MV_EVENTS / CPU / network diagnostics from a bundle path."""
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        record_validation_failure("report_id", {"report_id": report_id})
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Rehydrate is only supported in local storage mode")

    try:
        body = await request.json()
    except Exception:
        body = {}

    resolved = _resolve_allowed_import_path((body.get("path") or "").strip())
    payload = await _load_payload(report_id)
    source = str(resolved)
    is_anonymized = bool((payload.get("privacy") or {}).get("anonymized"))
    # Re-parsing a raw bundle into an already-anonymized payload cannot reuse the
    # original stable NODE_* / DATABASE_* map (it was discarded after first pass).
    # A second anonymize_report() assigns fresh aliases and splits identity across
    # findings vs newly hydrated diagnostics. Refuse instead of corrupting.
    if is_anonymized:
        raise HTTPException(
            409,
            {
                "error": "anonymized_rehydrate_unsupported",
                "message": (
                    "Diagnostics rehydration is not supported for anonymized reports. "
                    "The original hostname/database alias map is discarded after anonymization, "
                    "so re-parsing a raw bundle would reassign NODE_* aliases and corrupt "
                    "identity across findings, logs, and diagnostics. Re-import the Cluster "
                    "Report with anonymize disabled if raw-path rehydration is required."
                ),
            },
        )
    payload["import_source_path"] = source
    payload.pop("diagnostics_hydration", None)
    all_logs = await _load_logs_for_hydration(report_id)
    dx = await asyncio.to_thread(
        hydrate_extended_diagnostics,
        payload,
        all_logs,
        None,
        source,
        payload.get("report_name"),
    )
    if dx.get("collector_availability"):
        payload["collector_availability"] = dx["collector_availability"]
    _remember_hydration(payload, source, dx)
    await store.write_report_payload(report_id, payload)

    return {
        "diagnostics_ready": _primary_diagnostics_populated(dx),
        "import_source_path": source,
        "extended_diagnostics": dx,
    }


@api_router.get("/reports/{report_id}/triage")
async def get_report_triage(report_id: str):
    """Triage view: prioritized action list derived from superchecker findings.

    Returns:
      - quick_wins:   low-effort, warning/critical findings (do these first)
      - act_now:      priority-1 findings (critical / data-at-risk / outage-risk)
      - act_soon:     priority-2 findings (warnings, medium effort)
      - backlog:      priority-3 findings (informational)
      - incident_clusters: grouped findings with root-cause candidates
      - summary:      counts + estimated total effort
    """
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        record_validation_failure("report_id", {"report_id": report_id})
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Triage endpoint is only supported in local storage mode")

    payload = await store.read_report_payload(report_id)
    if not payload:
        raise _report_not_found(report_id)
    payload = project_saved_findings(payload)

    recs = payload.get("recommendations", []) or []
    clusters = resolve_incident_clusters(payload)
    for cluster in clusters:
        if isinstance(cluster, dict):
            cluster["root_cause_title"] = normalize_finding_title(
                cluster.get("root_cause_title"),
                cluster.get("root_cause_checker_id") or "",
            )

    quick_wins = []
    act_now = []
    act_soon = []
    backlog = []

    for rec in recs:
        triage = rec.get("triage", {}) or {}
        priority = triage.get("priority", 3)
        checker_id = rec.get("checker_id") or ""
        entry = {
            "id": rec.get("id"),
            "checker_id": checker_id,
            "severity": rec.get("severity"),
            "category": rec.get("category"),
            "title": normalize_finding_title(rec.get("title"), checker_id),
            "impact": triage.get("impact", ""),
            "effort": triage.get("effort", ""),
            "blast_radius": triage.get("blast_radius", ""),
            "quick_win": triage.get("quick_win", False),
            "priority": priority,
            "recommended_action": triage.get("recommended_action", ""),
            "risk_score": rec.get("risk_score", 0),
            **({"historical_advice": True} if rec.get("historical_advice") else {}),
            **({"historical_note": rec["historical_note"]} if rec.get("historical_note") else {}),
            "cluster_id": triage.get("cluster_id"),
            "nodes": rec.get("nodes", []),
        }
        if priority == 1:
            act_now.append(entry)
        elif triage.get("quick_win"):
            quick_wins.append(entry)
        elif priority == 2:
            act_soon.append(entry)
        else:
            backlog.append(entry)

    # Sort each bucket by risk_score descending
    for bucket in (quick_wins, act_now, act_soon, backlog):
        bucket.sort(key=lambda x: -x.get("risk_score", 0))

    effort_counts = {"low": 0, "medium": 0, "high": 0}
    for rec in recs:
        effort_val = (rec.get("triage", {}) or {}).get("effort", "medium")
        effort_counts[effort_val] = effort_counts.get(effort_val, 0) + 1

    hs, hg, _crs = _resolve_health_metrics(payload)
    return {
        "report_id": report_id,
        "report_name": payload.get("report_name"),
        "assessment_status": report_assessment_status(payload),
        "coverage": _report_coverage(payload, hs),
        "health_score": hs,
        "health_grade": hg,
        "summary": {
            "total_findings": len(recs),
            "quick_wins": len(quick_wins),
            "act_now": len(act_now),
            "act_soon": len(act_soon),
            "backlog": len(backlog),
            "incident_clusters": len(clusters),
            "effort_breakdown": effort_counts,
        },
        "quick_wins": quick_wins,
        "act_now": act_now,
        "act_soon": act_soon,
        "backlog": backlog,
        "incident_clusters": clusters,
    }


def _compact_node_for_health(node: dict) -> dict:
    """Project only the lightweight metrics needed for node health and capacity views.

    Omits heavy collectors like information_schema_tables, database_status, ps,
    sysinfo, and dmesg to keep the endpoint sub-millisecond and payloads under 50KB.
    """
    if not isinstance(node, dict):
        return {}
    metrics = node.get("metrics") or {}
    return {
        "hostname": node.get("hostname"),
        "role": node.get("role"),
        "version": node.get("version"),
        "memsql_id": node.get("memsql_id"),
        "node_id": node.get("node_id"),
        "free": node.get("free") or metrics.get("memory") or {},
        "metrics": {
            "memory": metrics.get("memory") or {},
            "disk": metrics.get("disk") or [],
            "top": metrics.get("top") or {},
            "uptime": metrics.get("uptime") or {},
            "cpu_info": metrics.get("cpu_info") or {},
        },
    }


@api_router.get("/reports/{report_id}/nodes")
async def get_report_nodes(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Nodes endpoint is only supported in local storage mode")
    payload = await _load_payload(report_id)
    overview = resolve_cluster_overview(payload)
    raw_nodes = payload.get("nodes", []) or []
    compact_nodes = [_compact_node_for_health(n) for n in raw_nodes]
    dx = payload.get("extended_diagnostics") or {}
    cpu_health = dx.get("cpu_health")
    if not cpu_health or not cpu_health.get("per_node"):
        cpu_health = await asyncio.to_thread(extract_cpu_health, raw_nodes, overview)
    return {
        "nodes": compact_nodes,
        "cluster_overview": {"nodes_detail": overview.get("nodes_detail", [])},
        "cpu_health": cpu_health,
    }


@api_router.get("/reports/{report_id}/storage")
async def get_report_storage(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Storage endpoint is only supported in local storage mode")
    # _load_payload returns the shared cached dict. Work on a shallow copy and
    # never assign into the cached object: concurrent requests read it too.
    cached = await _load_payload(report_id)
    payload = dict(cached)
    disk_intelligence = await _hydrate_disk_intelligence(report_id, payload)
    table_storage = payload.get("table_storage") or {}
    if "tables" not in table_storage:
        merged_rows = []
        for node in _as_row_list(payload.get("nodes")):
            merged_rows.extend(_as_row_list(node.get("information_schema_tables")))
        if merged_rows:
            table_storage = extract_table_storage_inventory(merged_rows)
            payload["table_storage"] = table_storage
            # Hydration can promote TABLE_SCHEMA values that predate alias
            # registration; re-anonymize the copy before persisting when required.
            if bool((payload.get("privacy") or {}).get("anonymized")):
                payload, _privacy_manifest = anonymize_report(payload)
                table_storage = payload.get("table_storage") or table_storage
            await store.write_report_payload(report_id, payload)
    return {
        "databases": payload.get("databases", []),
        "storage": payload.get("storage", []),
        "table_storage": table_storage,
        "database_disk_usage": resolve_database_disk_usage(payload),
        "partitions": payload.get("partitions", {}),
        "cluster_overhead": payload.get("cluster_overhead", {}),
        "blobs_referenced_delta": payload.get("blobs_referenced_delta", {}),
        # Estimate flags (is_estimate / ha_adjusted) live on disk_intelligence.summary;
        # include them on the storage path so StorageDistribution can surface them.
        "disk_intelligence": disk_intelligence,
    }


async def _hydrate_disk_intelligence(report_id: str, payload: dict) -> dict:
    """Restore v1.1.0 reports from persisted normalized disk signals once."""
    disk_intelligence = payload.get("disk_intelligence") or {}
    if disk_intelligence.get("summary"):
        return disk_intelligence

    cluster_overhead = payload.get("cluster_overhead") or {}
    if not cluster_overhead:
        return {}

    disk_intelligence = build_disk_intelligence(
        cluster_overhead,
        payload.get("blobs_referenced_delta") or {},
    )
    payload["disk_intelligence"] = disk_intelligence
    try:
        await store.write_report_payload(report_id, payload)
    except Exception as exc:
        logger.warning(
            "Failed to persist hydrated disk intelligence for report %s: %s",
            report_id,
            exc,
        )
    return disk_intelligence


@api_router.get("/reports/{report_id}/disk-intelligence")
async def get_report_disk_intelligence(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Disk intelligence endpoint is only supported in local storage mode")
    payload = await _load_payload(report_id)
    disk_intelligence = await _hydrate_disk_intelligence(report_id, payload)
    return {
        "disk_intelligence": disk_intelligence,
        "cluster_overhead": payload.get("cluster_overhead", {}),
        "blobs_referenced_delta": payload.get("blobs_referenced_delta", {}),
    }


@api_router.get("/reports/{report_id}/queries")
async def get_report_queries(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Queries endpoint is only supported in local storage mode")
    payload = await _load_payload(report_id)
    overview = payload.get("cluster_overview", {}) or {}
    return {
        "queries": payload.get("queries", []),
        "workload_management": payload.get("workload_management", []),
        "resource_pools": payload.get("resource_pools", []),
        "alloc_memory": resolve_alloc_memory(payload),
        "cluster_overview": {
            "blocked_queries": overview.get("blocked_queries", []),
            "processlist": overview.get("processlist", []),
            "mv_processlist": overview.get("mv_processlist", []),
        },
        "query_analysis": payload.get("query_analysis", {}),
    }


@api_router.get("/reports/{report_id}/query-traces")
async def get_report_query_traces(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Query traces endpoint is only supported in local storage mode")

    payload = await _load_payload(report_id)
    candidates = list_query_trace_candidates(payload)
    return {
        "traces": candidates,
        "total": len(candidates),
    }


@api_router.get("/reports/{report_id}/query-traces/{trace_id}")
async def get_report_query_trace(report_id: str, trace_id: str):
    try:
        validate_report_id(report_id)
        validate_trace_id(trace_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Query traces endpoint is only supported in local storage mode")

    payload = await _load_payload(report_id)
    extracted_root = await store.get_extracted_path(report_id)
    trace = get_query_trace_by_id(payload, trace_id, extracted_root=extracted_root)
    if not trace:
        raise HTTPException(404, {"error": "trace_not_found", "message": "No trace matches trace_id"})
    return trace


@api_router.post("/reports/{report_id}/query-traces/resolve")
async def resolve_report_query_trace(report_id: str, request: Request):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Query traces endpoint is only supported in local storage mode")

    try:
        body = await request.json()
    except json.JSONDecodeError:
        raise HTTPException(400, {"error": "invalid_json", "message": "Request body must be valid JSON"})

    try:
        selector = validate_query_trace_selector(body if isinstance(body, dict) else None)
    except ValidationError as e:
        raise HTTPException(400, {"error": e.code, "message": e.message, "field": e.field})

    payload = await _load_payload(report_id)
    extracted_root = await store.get_extracted_path(report_id)
    return resolve_query_trace(payload, selector, extracted_root=extracted_root)


@api_router.get("/reports/{report_id}/logs")
async def get_report_logs(
    report_id: str,
    search: str | None = Query(None),
    severity: str | None = Query(None),
    node: str | None = Query(None),
    node_exact: bool = Query(False),
    node_role: str | None = Query(None, max_length=40),
    node_port: str | None = Query(None, max_length=8),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=10, le=500),
):
    start_time = time.time()

    try:
        validate_report_id(report_id)
    except ValidationError as e:
        record_validation_failure("log_search", {"report_id": report_id})
        raise HTTPException(400, e.message)

    sanitized_search = validate_search_query(search)
    sanitized_severity = validate_severity_filter(severity)
    sanitized_node = validate_node_filter(node) if node else None
    page, page_size = validate_pagination(page, page_size, MAX_PAGE_SIZE)
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Logs endpoint is only supported in local storage mode")
    exists = await store.get_report_fields(report_id, fields=["id"])
    if not exists:
        raise _report_not_found(report_id)
    result = await store.browse_report_logs(
        report_id, sanitized_search, sanitized_severity, sanitized_node, page, page_size,
        exact=node_exact, role=validate_node_filter(node_role), port=node_port,
    )
    total = result["total"]
    try:
        payload = await store.read_report_payload(report_id)
    except ValueError:
        payload = None
    payload = payload or {}
    for node_info in payload.get("nodes") or []:
        hostname = node_info.get("hostname") or ""
        role = node_info.get("role") or ""
        if hostname and not any(n["hostname"] == hostname and (n["role"] == role or role in ("NODE", "UNKNOWN", "")) for n in result["log_nodes"]):
            result["log_nodes"].append({"hostname": hostname, "role": role, "port": ""})
    result["log_summary"] = payload.get("log_summary") or {}
    duration_ms = (time.time() - start_time) * 1000
    perf.record_request("/reports/{id}/logs", duration_ms, 200)
    return {
        **result,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if total > 0 else 0,
    }


def _log_search_window(context_lines: int) -> int:
    """Largest ``offset + max_results`` a log search may buffer.

    Raw search keeps up to that many matches per node, each with
    ``2 * context_lines`` context lines, so wide context shrinks the window
    (never below the previous 2,000-match ceiling).
    """
    per_match_lines = 2 * max(0, context_lines) + 1
    return max(2000, min(MAX_LOG_SEARCH_WINDOW, MAX_LOG_SEARCH_WINDOW * 5 // per_match_lines))


@api_router.get(
    "/reports/{report_id}/logs/search",
    response_model=LogSearchResponse,
    response_model_exclude_unset=True,
    summary="Search retained tracelogs or parsed log records",
    responses={400: {"model": ApiError}, 404: {"model": ApiError}},
)
async def search_report_logs_raw(
    report_id: str,
    keyword: str = Query(..., min_length=1, max_length=500),
    regex: bool = Query(False),
    severity: str | None = Query(None),
    node: str | None = Query(None),
    case_sensitive: bool = Query(False),
    max_results: int = Query(200, ge=1, le=2000),
    start: datetime | None = Query(None),
    end: datetime | None = Query(None),
    context_lines: int = Query(2, ge=0, le=20),
    offset: int = Query(0, ge=0),
):
    """
    Ripgrep-style search across ALL parsed tracelogs.
    Searches across all nodes' logs with keyword/regex, severity filter, and context.

    Pages through matches with ``offset``/``max_results``. The scan buffers at
    most ``offset + max_results`` matches, capped at ``MAX_LOG_SEARCH_WINDOW``;
    ``total`` always reports the full match count.
    """
    start_time = time.time()

    max_window = _log_search_window(context_lines)
    if offset >= max_window:
        raise HTTPException(400, {
            "error": "offset_out_of_range",
            "message": f"offset must be less than {max_window}; narrow the search instead",
            "max_window": max_window,
        })
    requested_limit = max_results
    page_size = min(max_results, max_window - offset)
    window = offset + page_size

    start = _parse_api_timestamp(start)
    end = _parse_api_timestamp(end)
    if start and end and start > end:
        raise HTTPException(400, {"error": "invalid_time_range", "message": "start must not be after end"})

    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Log search is only supported in local storage mode")

    exists = await store.get_report_fields(report_id, fields=["id"])
    if not exists:
        raise _report_not_found(report_id)

    # Validate the keyword up front so an invalid, oversized, or unsafe pattern
    # 400s regardless of path. validate_search_query only screens for script/
    # handler injection; its result is discarded so the keyword is not altered.
    if regex and (len(keyword) > REGEX_KEYWORD_MAX_LENGTH or validate_search_query(keyword) is None):
        raise HTTPException(400, {"error": "invalid_regex", "message": "Invalid regex pattern"})
    try:
        compile_log_pattern(keyword, regex_mode=regex, case_sensitive=case_sensitive)
    except InvalidLogPattern:
        raise HTTPException(400, {"error": "invalid_regex", "message": "Invalid regex pattern"})

    # Prefer raw search over the persisted extracted report root: it scans the
    # full tracelogs (compressed + uncompressed) and returns context windows.
    # Falls back to the parsed-log storage search when no extracted root was
    # kept on disk (e.g. over the 2 GB persist cap or directory imports).
    extracted_root = await store.get_extracted_path(report_id)
    loop = asyncio.get_running_loop()

    if extracted_root:
        try:
            raw = await loop.run_in_executor(
                None,
                lambda: search_all_trace_logs(
                    extracted_root, keyword,
                    regex=regex, severity=severity,
                    case_sensitive=case_sensitive,
                    max_results=window,
                    context_lines=context_lines,
                    node_filter=node,
                    start_time=start,
                    end_time=end,
                ),
            )
        except RegexSearchTimeout:
            raise HTTPException(400, {"error": "regex_timeout", "message": REGEX_TIMEOUT_MESSAGE})
        raw_total = raw.get("total", 0)
        page = (raw.get("matches") or [])[offset:offset + page_size]
        duration_ms = (time.time() - start_time) * 1000
        perf.record_request("/reports/{id}/logs/search", duration_ms, 200)
        return {
            "matches": page,
            "total": raw_total,
            "nodes_searched": raw.get("nodes_searched", 0),
            "truncated": raw_total > offset + len(page),
            "search_mode": "raw",
            "search_params": {
                "keyword": keyword,
                "regex": regex,
                "severity": severity,
                "case_sensitive": case_sensitive,
            },
            "offset": offset,
            "limit": requested_limit,
            "max_window": max_window,
        }

    # Fallback: parsed-log storage search (no context windows).
    sev_list: list[str] | None = None
    if severity and severity.upper() != "ALL":
        sev = severity.strip().lower()
        if sev == "warning":
            sev = "warn"
        sev_list = [sev]

    try:
        matches, total, truncated = await store.search_report_logs(
            report_id=report_id,
            keyword=keyword,
            regex=regex,
            case_sensitive=case_sensitive,
            severities=sev_list,
            node_prefix=node,
            limit=window,
            start_time=start,
            end_time=end,
        )
    except ValueError as exc:
        if str(exc) == "invalid_regex":
            raise HTTPException(400, {"error": "invalid_regex", "message": "Invalid regex pattern"})
        raise
    except RegexSearchTimeout:
        raise HTTPException(400, {"error": "regex_timeout", "message": REGEX_TIMEOUT_MESSAGE})
    # nodes_searched = distinct nodes that actually contributed matches, not the
    # total cluster node count.
    nodes_with_matches = {m.get("hostname") for m in matches if m.get("hostname")}
    nodes_searched = len(nodes_with_matches)

    matches = matches[offset:offset + page_size]
    truncated = total > offset + len(matches)

    duration_ms = (time.time() - start_time) * 1000
    perf.record_request("/reports/{id}/logs/search", duration_ms, 200)

    return {
        "matches": matches,
        "total": total,
        "nodes_searched": nodes_searched,
        "truncated": truncated,
        "search_mode": "parsed",
        "search_params": {
            "keyword": keyword,
            "regex": regex,
            "severity": severity,
            "case_sensitive": case_sensitive,
        },
        "offset": offset,
        "limit": requested_limit,
        "max_window": max_window,
    }


@api_router.get("/reports/{report_id}/pipelines")
async def get_report_pipelines(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Pipelines endpoint is only supported in local storage mode")
    payload = await _load_payload(report_id)
    return {"pipelines": payload.get("pipelines", [])}


@api_router.get("/reports/{report_id}/recommendations")
async def get_report_recommendations(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Recommendations endpoint is only supported in local storage mode")
    payload = project_saved_findings(await _load_payload(report_id))
    recs = payload.get("recommendations", []) or []
    # Attach a derived (never persisted) log-search hint per finding so the UI
    # can deep-link "View in Logs" straight to the evidence in memsql.log.
    enriched = []
    for rec in recs:
        rec = dict(rec) if isinstance(rec, dict) else rec
        if isinstance(rec, dict):
            rec["title"] = normalize_finding_title(rec.get("title"), rec.get("checker_id") or "")
            rec["log_search"] = resolve_finding_log_search_terms(rec)
        enriched.append(rec)
    if payload.get("health_score") is None and not recs:
        health_score, health_grade, cluster_risk_score = None, None, None
    else:
        health_score, health_grade, cluster_risk_score = _resolve_health_metrics(payload)
    return {
        "recommendations": enriched,
        "assessment_status": report_assessment_status(payload),
        "health_score": health_score,
        "health_grade": health_grade,
        "cluster_risk_score": cluster_risk_score,
        "health_coverage": _health_coverage(payload),
        "coverage": _report_coverage(payload, health_score),
    }


@api_router.get("/reports/{report_id}/config")
async def get_report_config(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Config endpoint is only supported in local storage mode")
    payload = await _load_payload(report_id)
    nodes = payload.get("nodes", []) or []
    trimmed_nodes = []
    for n in nodes:
        trimmed_nodes.append({
            "hostname": n.get("hostname"),
            "role": n.get("role"),
            "show_variables": n.get("show_variables"),
            "os_checks": n.get("os_checks"),
            "config": {"process_limits": (n.get("config", {}) or {}).get("process_limits")},
            "license": n.get("license"),
        })
    return {
        "config_health": payload.get("config_health", {}),
        "backup_history": _as_row_list(payload.get("backup_history")),
        "backup_collector_status": collector_status(payload, "backup_history"),
        "users": payload.get("users", []),
        "version_history": payload.get("version_history", []),
        "nodes": trimmed_nodes,
    }


def _scrub_staged_upload(report_id: str) -> None:
    """Remove upload staging leftovers the analysis worker may never see.

    Uploads land at ``UPLOAD_DIR / f"{report_id}{ext}"``. The worker ``finally``
    unlinks that path, but DELETE while the job is still ``queued`` drops the
    ``analysis_jobs`` row via CASCADE so no worker ever claims/runs — leave the
    archive (up to 10 GB) on disk unless we scrub here. Never touch paths outside
    the resolved upload directory.
    """
    try:
        upload_root = UPLOAD_DIR.resolve()
    except OSError:
        return
    if not upload_root.is_dir():
        return
    for staged in upload_root.glob(f"{report_id}.*"):
        try:
            if not staged.is_file() or staged.is_symlink():
                continue
            if staged.resolve().parent != upload_root:
                continue
            staged.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "Failed to scrub staged upload %s for report %s: %s",
                staged.name,
                report_id,
                exc,
            )


@api_router.delete("/reports/{report_id}")
async def delete_report(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        record_validation_failure("delete", {"report_id": report_id})
        raise HTTPException(400, e.message)

    deleted = await store.delete_report(report_id)
    if not deleted:
        raise HTTPException(404, "Report not found")

    _scrub_staged_upload(report_id)

    audit.log(action="report_delete", resource="report", resource_id=report_id, result="success")
    return {"message": "Report deleted"}


@api_router.get("/reports/diff")
async def diff_reports(from_id: str = Query(...), to_id: str = Query(...)):
    try:
        validate_report_id(from_id)
        validate_report_id(to_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Diff endpoint is only supported in local storage mode")
    from_payload = project_saved_findings(await _load_payload(from_id))
    to_payload = project_saved_findings(await _load_payload(to_id))
    return compare_reports(from_payload, to_payload)


@api_router.get("/reports/{report_id}")
async def get_report(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)

    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Full report endpoint is only supported in local storage mode")
    payload = await _load_payload(report_id)
    return project_saved_findings(payload)


@api_router.get("/health/deep")
async def deep_health_check():
    # Verify DB connectivity
    db_status = "ok"
    try:
        status = await store.ping()
        if not status.ok:
            db_status = "error"
    except Exception:
        db_status = "error"
        
    # Verify S3 connectivity if configured
    s3_status = "not_configured"
    if os.getenv("S3_BUCKET_NAME"):
        try:
            from s3_client import get_s3_client
            client = get_s3_client()
            client.head_bucket(Bucket=os.getenv("S3_BUCKET_NAME"))
            s3_status = "ok"
        except Exception:
            s3_status = "error"

    overall = "healthy" if db_status == "ok" and s3_status in ("ok", "not_configured") else "unhealthy"
    return {"status": overall, "db": db_status, "s3": s3_status}

@api_router.get("/health")
async def health_check():
    health_result = health_service.run_all_checks()
    return {
        "status": "healthy" if health_result["healthy"] else "degraded",
        "storage": (await store.ping()).ok,
        "checks": health_result,
        "metrics": metrics.get_all_metrics(),
    }


@api_router.post("/shutdown")
async def shutdown_server(request: Request):
    """Graceful shutdown hook for the desktop shell (localhost only)."""
    if not _is_loopback_client(request):
        record_security_event("shutdown_denied", {"client": getattr(request.client, "host", "unknown")})
        raise HTTPException(403, {"error": "forbidden", "message": "Shutdown is only allowed from localhost"})

    logger.info("Graceful shutdown requested from %s", request.client.host if request.client else "unknown")

    async def _signal_exit() -> None:
        await asyncio.sleep(0.1)
        os.kill(os.getpid(), signal.SIGTERM)

    _track_background_task(_signal_exit())
    return {"status": "shutting_down"}


@api_router.get("/alerts")
async def get_alerts_endpoint():
    alert_summary = alerts.get_alert_summary()
    return {
        "summary": alert_summary,
        "active_alerts": [a.to_dict() for a in alerts.get_active_alerts()],
    }


@api_router.get("/metrics/performance")
async def get_performance_metrics():
    return perf.get_stats()


@api_router.get("/metrics/memory")
async def get_memory_metrics():
    """Process and cache memory counters. Numbers only; nothing is persisted."""
    return {
        "process": process_memory_stats(),
        "payload_cache": store.memory_stats() if isinstance(store, LocalReportStore) else {},
    }


@api_router.get("/settings/telemetry")
async def get_telemetry_settings():
    return telemetry.get_settings()


@api_router.get("/settings/local-ai/status")
async def get_local_ai_status():
    try:
        return LocalAiService().status()
    except ValueError as exc:
        raise HTTPException(400, {"error": "invalid_local_ai_config", "message": str(exc)})


@api_router.post("/reports/{report_id}/local-ai/incident-draft")
async def generate_local_ai_incident_draft(report_id: str, body: LocalAiRequest):
    try:
        validate_report_id(report_id)
    except ValidationError as exc:
        raise HTTPException(400, exc.message)
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Local AI requires local report storage")
    payload = await store.read_report_payload(report_id)
    if payload is None:
        raise HTTPException(404, "Report not found")
    payload = project_saved_findings(payload)
    template_path = None
    if body.template_id:
        template_path = store.base_dir / "prompt_templates" / f"{body.template_id}.txt"
        if not template_path.is_file():
            raise HTTPException(404, "Prompt template not found")
    try:
        result = await LocalAiService().generate(
            payload,
            audience=body.audience,
            incident_context=body.incident_context,
            template_path=template_path,
        )
    except LocalAiDisabled as exc:
        raise HTTPException(403, {"error": "local_ai_disabled", "message": str(exc)})
    except httpx.HTTPError as exc:
        raise HTTPException(503, {"error": "local_model_unavailable", "message": str(exc)[:200]})
    except ValueError as exc:
        raise HTTPException(422, {"error": "invalid_local_model_output", "message": str(exc)[:200]})
    return result.model_dump()


@api_router.get("/settings/auto-update")
async def get_auto_update_settings():
    return auto_update_settings.get_settings()


@api_router.put("/settings/auto-update")
async def update_auto_update_settings(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict) or "enabled" not in body or not isinstance(body.get("enabled"), bool):
        raise HTTPException(400, {"error": "enabled must be a boolean"})
    settings = auto_update_settings.update_settings(enabled=body["enabled"])
    audit.log(
        action="auto_update_settings_update",
        resource="settings",
        resource_id="auto-update",
        result="success",
        details={"enabled": settings["enabled"]},
    )
    return settings


@api_router.put("/settings/telemetry")
async def update_telemetry_settings(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    if "enabled" not in body or not isinstance(body.get("enabled"), bool):
        raise HTTPException(400, {"error": "enabled must be a boolean"})
    settings = telemetry.update_settings(enabled=body["enabled"])
    audit.log(
        action="telemetry_settings_update",
        resource="settings",
        resource_id="telemetry",
        result="success",
        details={"enabled": settings["enabled"], "external_delivery": False},
    )
    return settings


@api_router.get("/settings/telemetry/events")
async def get_local_telemetry_events(limit: int = Query(100, ge=1, le=1000)):
    """Inspect local allowlisted events. Nothing is uploaded externally."""
    return {"events": telemetry.read_events(limit), "external_delivery": False}


_GLEAN_BUDGET_SECONDS = 45.0
_GLEAN_RAW_TEXT_LIMIT = 16_000


def _glean_envelope(report_id: str, *, status: str, error: str | None, **extra: Any) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    body: dict[str, Any] = {
        "report_id": report_id,
        "mode": "anonymized",
        "cached": False,
        "fetched_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=15)).isoformat(),
        "status": status,
        "critical_flags": [],
        "summary": "",
        "zendesk": [],
        "slack": [],
        "parsed": False,
        "raw_text": "",
        "error": error,
    }
    body.update(extra)
    return body


async def _read_small_json(request: Request, limit: int = 8192) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > limit:
        raise HTTPException(400, {"error": "body_too_large", "message": "Request body is too large"})
    if not raw.strip():
        return {}
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(400, {"error": "invalid_json", "message": "Request body must be JSON"})
    if not isinstance(body, dict):
        raise HTTPException(400, {"error": "invalid_json", "message": "Request body must be a JSON object"})
    return body


def _open_glean_client(settings: dict[str, Any]) -> GleanMcpClient | StdioGleanMcpClient | None:
    """HTTP or fixed mcp-remote OAuth when enabled. Arbitrary stdio only from process env."""
    if settings.get("enabled") and settings.get("url"):
        if settings.get("auth_mode") == "oauth":
            command, args = oauth_stdio_invocation(str(settings["url"]))
            return StdioGleanMcpClient(command, args)
        return GleanMcpClient(str(settings["url"]))
    stdio = stdio_invocation_from_env()
    if stdio is None:
        return None
    command, args = stdio
    return StdioGleanMcpClient(command, args)


def _merge_glean_results(results: list[dict[str, Any]], *, had_error: bool = False) -> dict[str, Any]:
    if len(results) == 1 and not had_error:
        return results[0]
    blocks: list[Any] = []
    is_error = had_error
    for item in results:
        if item.get("isError"):
            is_error = True
        content = item.get("content")
        if isinstance(content, list):
            blocks.extend(content)
        elif isinstance(item.get("text"), str):
            blocks.append({"type": "text", "text": item["text"]})
    merged: dict[str, Any] = {"content": blocks}
    if is_error:
        merged["isError"] = True
    return merged


async def _run_glean_search(
    settings: dict[str, Any], fingerprint: dict[str, Any], case_id: str | None
) -> dict[str, Any]:
    client = _open_glean_client(settings)
    if client is None:
        raise GleanMcpError("not_configured", "Glean MCP is not configured")
    async with client:
        first = await client.call_search(
            lambda schema: build_tool_arguments(schema, fingerprint, case_id, app="zendesk")
        )
        props = client.search_schema.get("properties")
        if not isinstance(props, dict) or "app" not in props:
            return first
        try:
            second = await client.call_search(
                lambda schema: build_tool_arguments(schema, fingerprint, case_id, app="slack")
            )
        except GleanMcpAuthError:
            raise
        except GleanMcpError:
            return _merge_glean_results([first], had_error=True)
        return _merge_glean_results([first, second])


@api_router.get("/glean/status")
async def glean_status():
    """Configuration only. This route does not open a connection or return the URL."""
    return public_status(glean_settings.load())


@api_router.put("/glean/config")
async def update_glean_config(request: Request):
    body = await _read_small_json(request)
    try:
        saved = glean_settings.save(merge_config(glean_settings.load(), body))
    except GleanConfigError as exc:
        raise HTTPException(400, {"error": "invalid_glean_config", "message": str(exc)})
    audit.log(
        action="glean_config_update",
        resource="settings",
        resource_id="glean-mcp",
        result="success",
        details={"enabled": saved["enabled"], "auth_mode": saved.get("auth_mode", "bearer")},
    )
    return public_status(saved)


@api_router.put("/glean/token")
async def save_glean_token(request: Request):
    """Store a Glean MCP bearer token in macOS Keychain. Loopback only; never persisted to JSON."""
    if not _is_loopback_client(request):
        raise HTTPException(403, {"error": "loopback_only", "message": "Token management is loopback-only"})
    body = await _read_small_json(request, limit=16384)
    token = body.get("token")
    try:
        save_keychain_token(token)
    except GleanConfigError as exc:
        raise HTTPException(400, {"error": "invalid_glean_token", "message": str(exc)})
    audit.log(
        action="glean_token_save",
        resource="settings",
        resource_id="glean-mcp",
        result="success",
        details={"storage": "keychain"},
    )
    return public_status(glean_settings.load())


@api_router.delete("/glean/token")
async def clear_glean_token(request: Request):
    """Remove the Glean MCP bearer token from macOS Keychain. Loopback only."""
    if not _is_loopback_client(request):
        raise HTTPException(403, {"error": "loopback_only", "message": "Token management is loopback-only"})
    try:
        delete_keychain_token()
    except GleanConfigError as exc:
        raise HTTPException(400, {"error": "keychain_error", "message": str(exc)})
    audit.log(
        action="glean_token_clear",
        resource="settings",
        resource_id="glean-mcp",
        result="success",
        details={"storage": "keychain"},
    )
    return public_status(glean_settings.load())


_GLEAN_TEST_BUDGET_SECONDS = 15


@api_router.post("/glean/test")
async def test_glean_connection(request: Request):
    """Actively verify Glean MCP connectivity and search tool availability. Loopback only."""
    if not _is_loopback_client(request):
        raise HTTPException(403, {"error": "loopback_only", "message": "Connection test is loopback-only"})
    settings = glean_settings.load()
    auth_mode = settings.get("auth_mode", "bearer")
    if not (settings.get("enabled") and settings.get("url")) and stdio_invocation_from_env() is None:
        return {
            "ok": False,
            "state": "not_configured",
            "message": "Glean MCP is not enabled or configured.",
            "tools": [],
        }
    if settings.get("enabled") and settings.get("url") and auth_mode == "bearer" and not has_token():
        return {
            "ok": False,
            "state": "missing_token",
            "message": "Missing Keychain token. Save your Glean MCP token in Settings, or switch to Browser OAuth.",
            "tools": [],
        }
    try:
        client = _open_glean_client(settings)
    except (GleanConfigError, GleanMcpError) as exc:
        return {
            "ok": False,
            "state": "unreachable",
            "message": str(exc),
            "tools": [],
        }
    if client is None:
        return {
            "ok": False,
            "state": "not_configured",
            "message": "Glean MCP is not configured.",
            "tools": [],
        }

    async def _probe() -> list[str]:
        async with client:
            tools = await client.list_tools()
            return callable_tool_names(tools)

    try:
        tools = await asyncio.wait_for(_probe(), timeout=_GLEAN_TEST_BUDGET_SECONDS)
    except GleanMcpAuthError:
        msg = (
            "OAuth sign-in required. Complete sign-in in your browser and retry."
            if auth_mode == "oauth"
            else "Authentication failed (401). Check your Keychain token or switch to Browser OAuth."
        )
        return {"ok": False, "state": "auth_required", "message": msg, "tools": []}
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "state": "unreachable",
            "message": "Connection timed out while contacting Glean MCP.",
            "tools": [],
        }
    except GleanMcpError as exc:
        return {"ok": False, "state": "unreachable", "message": exc.message, "tools": []}

    if "search" in tools:
        return {
            "ok": True,
            "state": "connected",
            "message": "Connected (search ready).",
            "tools": ["search"],
        }
    return {
        "ok": False,
        "state": "tool_unavailable",
        "message": "Connected, but the Glean search tool is not available.",
        "tools": [],
    }


@api_router.post("/glean/reports/{report_id}/enrich")
async def enrich_report_with_glean(report_id: str, request: Request):
    """Read-only Glean lookup. The saved report and its health score stay untouched."""
    try:
        validate_report_id(report_id)
    except ValidationError as exc:
        raise HTTPException(400, exc.message)
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Glean enrichment requires local report storage")
    payload = await store.read_report_payload(report_id)
    if payload is None:
        raise _report_not_found(report_id)
    body = await _read_small_json(request)
    try:
        case_id = normalize_case_id(body.get("case_id"))
    except CaseIdError as exc:
        raise HTTPException(400, {"error": "invalid_case_id", "message": str(exc)})
    refresh = body.get("refresh") is True
    mode = body.get("mode")
    if mode not in (None, "", "anonymized"):
        raise HTTPException(400, {"error": "unsupported_mode", "message": "Only anonymized Glean checks are supported"})
    fingerprint = build_fingerprint(payload)
    key = make_cache_key(report_id, case_id, fingerprint_hash(fingerprint))
    if not refresh:
        cached = cache_get(key)
        if cached is not None:
            return {**cached, "cached": True}
    try:
        result = await asyncio.wait_for(
            _run_glean_search(glean_settings.load(), fingerprint, case_id),
            timeout=_GLEAN_BUDGET_SECONDS,
        )
    except GleanMcpAuthError:
        raise HTTPException(401, {"error": "auth_required", "message": "Glean sign-in is required"})
    except asyncio.TimeoutError:
        return _glean_envelope(report_id, status="unavailable", error="The Glean check timed out.")
    except GleanMcpError as exc:
        logger.info("Glean enrich unavailable (%s)", exc.code)
        return _glean_envelope(report_id, status="unavailable", error=exc.message)
    parsed = parse_mcp_output(result)
    grouped = correlate(
        parsed["items"],
        raw_text=parsed["raw_text"],
        fingerprint=fingerprint,
        case_id=case_id,
    )
    status = "partial" if result.get("isError") else "ok"
    envelope = _glean_envelope(
        report_id,
        status=status,
        error="The Glean response was incomplete." if status == "partial" else None,
        critical_flags=grouped["critical_flags"],
        summary=grouped["summary"],
        zendesk=grouped["zendesk"],
        slack=grouped["slack"],
        parsed=parsed["parsed"],
        raw_text=grouped["raw_text"][:_GLEAN_RAW_TEXT_LIMIT],
    )
    cache_put(report_id, key, envelope)
    audit.log(
        action="glean_enrich",
        resource="report",
        resource_id=report_id,
        result="success",
        details={"status": status},
    )
    return envelope


@api_router.get("/")
async def root():
    return {
        "message": "SingleStore Report Sniffer v1 API",
        "version": "1.0.0",
        "status": "ok",
        "docs": "/api/docs",
    }


@api_router.get("/reports/{report_id}/export/slack")
async def export_slack(report_id: str):
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Export endpoint is only supported in local storage mode")
    doc = project_saved_findings(await _load_payload(report_id))
    recs = doc.get("recommendations", []) or []
    top = sorted(recs, key=lambda r: ({"critical": 0, "warning": 1, "info": 2}.get(r.get("severity","info"),2), -int(r.get("risk_score",0))))[:8]
    lines = [f"- [{r.get('severity','info').upper()} | Risk {r.get('risk_score',0)} | Conf {int(float(r.get('confidence',0))*100)}%] {r.get('title','')}" for r in top]
    status = report_assessment_status(doc)
    severity_index = score_label(doc.get("health_score"), status)
    risk = score_label(doc.get("cluster_risk_score"), status, limited=False)
    summary = {
        "title": (
            f"Report {doc.get('report_name','')} - Finding Severity Index (Sniffer) {severity_index}, "
            f"finding risk {risk}"
        ),
        "uploaded_at": doc.get("uploaded_at",""),
        "top_findings": lines,
        "counts": {
            "critical": sum(1 for r in recs if r.get("severity")=="critical"),
            "warning": sum(1 for r in recs if r.get("severity")=="warning"),
            "info": sum(1 for r in recs if r.get("severity")=="info"),
        }
    }
    return summary


@api_router.get("/reports/{report_id}/export/markdown")
async def export_markdown(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as exc:
        raise HTTPException(400, exc.message)
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Export endpoint is only supported in local storage mode")
    doc = project_saved_findings(await _load_payload(report_id))
    content = build_markdown_export(doc)
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="s2-report-{report_id}.md"'},
    )


@api_router.get("/reports/{report_id}/export/html")
async def export_html(report_id: str):
    try:
        validate_report_id(report_id)
    except ValidationError as exc:
        raise HTTPException(400, exc.message)
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Export endpoint is only supported in local storage mode")
    doc = project_saved_findings(await _load_payload(report_id))
    html_doc = build_portable_html(doc)
    audit.log(
        action="report_export_html",
        resource="report",
        resource_id=report_id,
        result="success",
    )
    return Response(
        content=html_doc,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="s2-report-{report_id}.html"'},
    )


@api_router.get("/explainers")
async def list_explainers():
    """Guided-help catalog: KPI glossary plus per-checker grounding."""
    return build_explainers_catalog()


@api_router.get("/explainers/{explainer_id}")
async def get_explainer(explainer_id: str):
    """Look up one KPI or finding explainer. Unknown ids fail closed."""
    return resolve_explainer(explainer_id)


@api_router.get("/reports/{report_id}/export/glean")
async def export_glean_packet(report_id: str):
    """Return a whole-report Markdown incident packet for Glean Chat handoff."""
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Export endpoint is only supported in local storage mode")
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)
    doc = project_saved_findings(await _load_payload(report_id))
    packet = build_glean_packet(doc, report_id=report_id)
    audit.log(
        action="report_export_glean",
        resource="report",
        resource_id=report_id,
        result="success",
    )
    return JSONResponse(content=packet)


@api_router.get("/reports/{report_id}/export/json")
async def export_ai_json(report_id: str):
    """Return a structured, AI-ready JSON incident packet for LLM root-cause analysis."""
    if not isinstance(store, LocalReportStore):
        raise HTTPException(501, "Export endpoint is only supported in local storage mode")
    try:
        validate_report_id(report_id)
    except ValidationError as e:
        raise HTTPException(400, e.message)
    doc = project_saved_findings(await _load_payload(report_id))
    doc = {**doc, "cluster_layout": resolve_partition_layout(doc), "cluster_overview": resolve_cluster_overview(doc)}
    ai_json = build_ai_export_json(doc, report_id=report_id)
    audit.log(
        action="report_export_json",
        resource="report",
        resource_id=report_id,
        result="success",
    )
    short_id = report_id[:8] if len(report_id) >= 8 else report_id
    json_bytes = json.dumps(ai_json, indent=2, default=str).encode("utf-8")
    return Response(
        content=json_bytes,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="s2rs-ai-analysis-{short_id}.json"'},
    )


app.include_router(api_router)

_ui_dir = os.environ.get("S2RS_UI_DIR")
if _ui_dir:
    ui_path = Path(_ui_dir).expanduser().resolve()
else:
    ui_path = (ROOT_DIR.parent / "frontend" / "build").resolve()
if ui_path.exists() and ui_path.is_dir():
    static_dir = ui_path / "static"
    if static_dir.exists() and static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir), html=False), name="static")
        app.mount("/ui/static", StaticFiles(directory=str(static_dir), html=False), name="ui-static")


@app.get("/ui/")
async def ui_index():
    if not (ui_path.exists() and ui_path.is_dir()):
        raise HTTPException(404, "UI build not found")
    index_file = ui_path / "index.html"
    if not index_file.exists():
        raise HTTPException(404, "UI entrypoint not found")
    return FileResponse(str(index_file), media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/ui/{path:path}")
async def ui_spa(path: str):
    if not (ui_path.exists() and ui_path.is_dir()):
        raise HTTPException(404, "UI build not found")

    if ".." in path or path.startswith("/"):
        raise HTTPException(404, "Not found")

    safe_path = ui_path / path
    try:
        real_path = safe_path.resolve()
    except Exception:
        raise HTTPException(404, "Not found")

    ui_root = ui_path.resolve()
    if not (real_path == ui_root or real_path.is_relative_to(ui_root)):
        raise HTTPException(404, "Not found")

    if real_path.exists() and real_path.is_file():
        return FileResponse(str(real_path), headers={"Cache-Control": "no-store"})

    index_file = ui_path / "index.html"
    return FileResponse(str(index_file), media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/")
async def ui_redirect():
    if ui_path.exists() and ui_path.is_dir():
        return RedirectResponse(url="/ui/")
    return {"message": "SingleStore Report Sniffer v1 API", "docs": "/api/docs"}


@app.get("/@vite/client")
async def vite_client_stub():
    return Response(status_code=204)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=False,
    allow_origins=_get_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count"],
)
app.add_middleware(_RateLimitMiddleware)
app.add_middleware(_SecurityHeadersMiddleware)
app.add_middleware(_OriginCheckMiddleware)
app.add_middleware(_RequestIdMiddleware)
app.add_middleware(_NoCacheUiStaticMiddleware)
if os.environ.get("S2RS_DISABLE_GZIP", "").strip().lower() not in {"1", "true", "yes", "y"}:
    app.add_middleware(GZipMiddleware, minimum_size=1000)


def _log_routes(app: FastAPI) -> None:
    try:
        items: list[tuple[str, str, str]] = []
        for r in getattr(app, "routes", []) or []:
            methods = sorted(m for m in (getattr(r, "methods", None) or set()) if m)
            path = getattr(r, "path", None)
            name = getattr(r, "name", None)
            if not path:
                continue
            items.append(("|".join(methods) if methods else "", path, name or ""))

        items.sort(key=lambda x: (x[1], x[0]))
        logger.info("Registered routes (%d)", len(items))
        for item in items:
            methods_str, path, name = item
            if methods_str:
                logger.info("%s %s %s", methods_str, path, name)
            else:
                logger.info("%s %s", path, name)
    except Exception:
        logger.exception("Failed to list routes")
