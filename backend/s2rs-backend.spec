# -*- mode: python ; coding: utf-8 -*-
import os
import platform
import sys
from pathlib import Path

block_cipher = None
_SOURCE_DIR = Path(SPEC).resolve().parent
_RUNTIME_SOURCE_FILES = (
    'api_models.py',
    'archive_security.py',
    'bounded_cache.py',
    'search_guard.py',
    'glean_mcp_client.py',
    'glean_query_builder.py',
    'glean_correlator.py',
    'desktop_entry.py',
    'desktop_runtime_lock.py',
    'disk_reclamation.py',
    'explainers.py',
    'finding_presentation.py',
    'grounding.py',
    'health_scoring.py',
    'gunicorn_conf.py',
    'investigation.py',
    'investigation_flows.py',
    'log_timeline.py',
    'migrations_runner.py',
    'monitoring.py',
    'parsers.py',
    'processing_lifecycle.py',
    'product_features.py',
    'query_tracer.py',
    'report_coverage.py',
    'rollback_runner.py',
    's3_client.py',
    'server.py',
    'storage.py',
    'storage_retention.py',
    'superchecker.py',
    'units.py',
    'validators.py',
)
_MIGRATION_SOURCE_FILES = (
    '001_add_recommendations_metadata.py',
)


def _resolve_target_arch():
    """Pin the macOS build to one explicit architecture.

    ``S2RS_TARGET_ARCH`` (arm64 or x86_64) defaults to the interpreter that is
    running PyInstaller. PyInstaller cannot cross-compile, so the request must
    match that interpreter: an x86_64 Python (for example under Rosetta 2) can
    never produce an arm64 bundle. Non-macOS builds are left at the PyInstaller
    default.
    """
    if sys.platform != 'darwin':
        return None
    aliases = {'arm64': 'arm64', 'aarch64': 'arm64', 'x86_64': 'x86_64', 'x64': 'x86_64', 'amd64': 'x86_64'}
    host = aliases.get(platform.machine().lower())
    requested = aliases.get(os.environ.get('S2RS_TARGET_ARCH', host or '').strip().lower())
    if host is None or requested is None:
        raise SystemExit(
            f"Unsupported macOS architecture: interpreter={platform.machine()!r} "
            f"S2RS_TARGET_ARCH={os.environ.get('S2RS_TARGET_ARCH')!r} (use arm64 or x86_64)"
        )
    if requested != host:
        raise SystemExit(
            f"S2RS_TARGET_ARCH={requested} but this Python is {host}. PyInstaller cannot cross-compile; "
            f"run a native {requested} Python (not under Rosetta 2)."
        )
    return requested


_TARGET_ARCH = _resolve_target_arch()


def _collect_backend_datas():
    datas = []
    for filename in _RUNTIME_SOURCE_FILES:
        path = _SOURCE_DIR / filename
        if path.is_file():
            datas.append((str(path), 'backend'))

    migrations_dir = _SOURCE_DIR / 'migrations'
    for filename in _MIGRATION_SOURCE_FILES:
        path = migrations_dir / filename
        if path.is_file():
            datas.append((str(path), 'backend/migrations'))

    for package_name in ('services', 'local_ai'):
        package_dir = _SOURCE_DIR / package_name
        for path in sorted(package_dir.glob('*.py')):
            datas.append((str(path), f'backend/{package_name}'))

    return datas


a = Analysis(
    ['desktop_entry.py'],
    pathex=[str(_SOURCE_DIR)],
    binaries=[],
    datas=_collect_backend_datas(),
    hiddenimports=[
        'desktop_runtime_lock',
        'fastapi',
        'starlette',
        'starlette.middleware.cors',
        'starlette.middleware.base',
        'starlette.staticfiles',
        'pydantic',
        'pydantic_core',
        'aiofiles',
        'uvicorn',
        'uvicorn.importer',
        'uvicorn.config',
        'httpx',
        'slowapi',
        'slowapi.middleware',
        'python_multipart',
        'tenacity',
        'requests',
        'rich',
        'rich.console',
        'rich.table',
        'rich.progress',
        'rich.logging',
        'importlib_metadata',
        'multidict',
        'anyio',
        'h11',
        'click',
        'jsonschema',
        'email_validator',
        'annotated_doc',
        'annotated_types',
        'aiohappyeyeballs',
        'aiosignal',
        'attrs',
        'packaging',
        'rpds',
        'propcache',
        'yarl',
        'typing_extensions',
        'tzdata',
        'zipp',
        'referencing',
        'jsonschema_specifications',
        'uritemplate',
        'mdurl',
        'pygments',
        'jinja2',
        'markupsafe',
        'distro',
        'certifi',
        'idna',
        'charset_normalizer',
        'urllib3',
        'frozenlist',
        'pathlib',
        'contextvars',
        'dataclasses',
        'pydantic.fields',
        'pydantic.main',
        'pydantic.config',
        'starlette.routing',
        'starlette.responses',
        'starlette.requests',
        'starlette.middleware',
        'starlette.applications',
        'starlette.convertors',
        'fastapi.applications',
        'fastapi.routing',
        'fastapi.responses',
        'fastapi.encoders',
        'fastapi.utils',
        'uvicorn.protocols',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan',
        'fastapi.openapi',
        'fastapi.openapi.utils',
        'fastapi.openapi.docs',
        'product_features',
        'log_timeline',
        'api_models',
        'archive_security',
        'bounded_cache',
        'search_guard',
        'glean_mcp_client',
        'glean_query_builder',
        'glean_correlator',
        'services.analysis_jobs',
        'services.isolated_parser',
        'local_ai.service',
        'local_ai.models',
        'local_ai.prompts',
        'local_ai.providers',
        'disk_reclamation',
        'storage_retention',
        'units',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pandas',
        'numpy',
        'boto3',
        'botocore',
        's3transfer',
        'PIL',
        'fsspec',
        'gunicorn',
        'tqdm',
        'typer',
        'pytest',
        'unittest',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# One-directory layout: the interpreter, extension modules and data stay on disk
# next to the executable (dist/backend/s2rs-backend + dist/backend/_internal)
# instead of being unpacked into a temp directory on every launch.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='s2rs-backend',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=_TARGET_ARCH,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='s2rs-backend',
)
