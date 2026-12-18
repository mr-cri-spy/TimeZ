from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import ssl
import struct
import uuid
from dataclasses import asdict
from email.message import EmailMessage
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from time import perf_counter, time
from typing import Annotated
from urllib.parse import quote, urlsplit

import jwt
from cryptography.fernet import Fernet, InvalidToken
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import create_engine, delete, event, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from timez.estimator import Task, estimate
from timez.calibration import evaluate_calibration
from timez.api.models import (
    Actual, AuditEvent, AuthSession, Base, Forecast, LoginAttempt, Membership,
    EmailActionToken, MfaChallenge, MfaRecoveryCode, Project, RefreshToken,
    SecurityEvent, User, Workspace, WorkspaceInvite,
)


logger = logging.getLogger("timez.api")
logger.setLevel(logging.INFO)
logger.propagate = True
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())

bearer = HTTPBearer(auto_error=False)
password_hasher = PasswordHasher()
DUMMY_PASSWORD_HASH = password_hasher.hash(secrets.token_urlsafe(24))


class RegisterInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


class LoginInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class WorkspaceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ForecastTaskInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    optimistic_hours: float = Field(ge=0, allow_inf_nan=False)
    likely_hours: float = Field(ge=0, allow_inf_nan=False)
    pessimistic_hours: float = Field(ge=0, allow_inf_nan=False)
    risk: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    uncertainty: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    dependencies: list[str] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(extra="forbid")


class ForecastInput(BaseModel):
    tasks: list[ForecastTaskInput] = Field(min_length=1, max_length=500)


class TokenOutput(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_expires_in: int


class LoginOutput(BaseModel):
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None
    refresh_expires_in: int | None = None
    mfa_required: bool = False
    challenge_token: str | None = None


class MfaVerifyInput(BaseModel):
    challenge_token: str = Field(min_length=1, max_length=2048)
    code: str | None = Field(default=None, min_length=6, max_length=6)
    recovery_code: str | None = Field(default=None, min_length=8, max_length=32)


class MfaConfirmInput(BaseModel):
    code: str = Field(min_length=6, max_length=6)


class MfaDisableInput(BaseModel):
    password: str = Field(min_length=12, max_length=128)
    code: str | None = Field(default=None, min_length=6, max_length=6)
    recovery_code: str | None = Field(default=None, min_length=8, max_length=32)


class RefreshInput(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class EmailAddressInput(BaseModel):
    email: EmailStr


class EmailTokenInput(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class PasswordResetInput(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=12, max_length=128)


class InviteInput(BaseModel):
    email: EmailStr
    role: str = Field(default="member", pattern="^(admin|member)$")


class InviteAcceptInput(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class InviteOutput(BaseModel):
    id: str
    email: EmailStr
    role: str
    expires_at: datetime
    token: str | None = None


class SessionOutput(BaseModel):
    id: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    is_current: bool


class SecurityEventOutput(BaseModel):
    id: str
    event_type: str
    details: dict
    created_at: datetime


class MemberOutput(BaseModel):
    workspace_id: str
    user_id: str
    email: EmailStr
    role: str
    created_at: datetime


class RoleUpdateInput(BaseModel):
    role: str = Field(pattern="^(admin|member)$")


class UserOutput(BaseModel):
    id: str
    email: EmailStr
    email_verified: bool = False


class WorkspaceOutput(BaseModel):
    id: str
    name: str
    role: str


class ProjectOutput(BaseModel):
    id: str
    workspace_id: str
    name: str
    created_at: datetime


class ActualInput(BaseModel):
    task_name: str = Field(min_length=1, max_length=120)
    actual_hours: float = Field(ge=0, allow_inf_nan=False)
    evidence_ref: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)


class ActualOutput(BaseModel):
    id: str
    project_id: str
    forecast_id: str
    task_name: str
    actual_hours: float
    evidence_ref: str | None
    notes: str | None
    recorded_by: str
    recorded_at: datetime


class AuditEventOutput(BaseModel):
    id: str
    actor_user_id: str
    action: str
    resource_type: str
    resource_id: str
    details: dict
    created_at: datetime


class ForecastOutput(BaseModel):
    id: str
    project_id: str
    estimate: dict
    tasks: list[dict]
    created_at: datetime


def _session(request: Request):
    with request.app.state.session_factory() as db:
        yield db


def _secret(request: Request) -> str:
    secret = request.app.state.jwt_secret
    if not secret or len(secret) < 32:
        raise RuntimeError("TIMEZ_JWT_SECRET must contain at least 32 characters")
    return secret


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _hash_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _privacy_hash(value: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def _remaining_seconds(deadline: datetime, now: datetime) -> int:
    return max(0, int((_as_utc(deadline) - now).total_seconds()))


def _issue_access_token(
    user_id: str, session_id: str, secret: str, session_expires_at: datetime,
) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    expires = min(now + timedelta(minutes=15), _as_utc(session_expires_at))
    ttl = _remaining_seconds(expires, now)
    token = jwt.encode({
        "sub": user_id, "sid": session_id, "iat": now,
        "exp": expires, "iss": "timez-api",
    }, secret, algorithm="HS256")
    return token, ttl


def _new_refresh_token(
    session_id: str, session_expires_at: datetime,
) -> tuple[str, RefreshToken, int]:
    raw = secrets.token_urlsafe(48)
    now = datetime.now(timezone.utc)
    expires = min(now + timedelta(days=30), _as_utc(session_expires_at))
    ttl = _remaining_seconds(expires, now)
    record = RefreshToken(
        id=str(uuid.uuid4()), session_id=session_id, token_hash=_hash_token(raw),
        expires_at=expires,
    )
    return raw, record, ttl


def _token_pair(
    user_id: str, session: AuthSession, secret: str,
) -> tuple[TokenOutput, RefreshToken]:
    access_token, access_ttl = _issue_access_token(
        user_id, session.id, secret, session.expires_at
    )
    refresh_token, refresh_record, refresh_ttl = _new_refresh_token(
        session.id, session.expires_at
    )
    return TokenOutput(
        access_token=access_token, refresh_token=refresh_token,
        expires_in=access_ttl, refresh_expires_in=refresh_ttl,
    ), refresh_record


def _revoke_session(db: Session, session: AuthSession, now: datetime) -> None:
    session.revoked_at = now
    db.execute(
        update(RefreshToken).where(RefreshToken.session_id == session.id)
        .values(revoked_at=now)
    )


def _current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(_session)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer token required"
        )
    try:
        payload = jwt.decode(
            credentials.credentials, _secret(request), algorithms=["HS256"],
            issuer="timez-api", options={"require": ["exp", "iat", "sub", "sid", "iss"]},
        )
        user_id = payload.get("sub")
        session_id = payload.get("sid")
        if not isinstance(user_id, str) or not isinstance(session_id, str):
            raise ValueError("missing subject or session")
    except (jwt.InvalidTokenError, ValueError, RuntimeError):
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from None
    session = db.get(AuthSession, session_id)
    now = datetime.now(timezone.utc)
    if (
        session is None or session.user_id != user_id or session.revoked_at is not None
        or _as_utc(session.expires_at) <= now
    ):
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    request.state.session_id = session_id
    return user

def _send_email(recipient: str, subject: str, body: str) -> None:
    host = os.getenv("TIMEZ_SMTP_HOST")
    sender = os.getenv("TIMEZ_SMTP_FROM")
    if not host or not sender:
        raise RuntimeError("Email delivery is not configured")
    port = int(os.getenv("TIMEZ_SMTP_PORT", "587"))
    username = os.getenv("TIMEZ_SMTP_USERNAME")
    password = os.getenv("TIMEZ_SMTP_PASSWORD")
    use_ssl = os.getenv("TIMEZ_SMTP_USE_SSL") == "1"
    use_starttls = os.getenv("TIMEZ_SMTP_STARTTLS", "1") == "1"
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=10, context=context) as server:
            if username and password:
                server.login(username, password)
            server.send_message(message)
        return
    with smtplib.SMTP(host, port, timeout=10) as server:
        if use_starttls:
            server.starttls(context=context)
        if username and password:
            server.login(username, password)
        server.send_message(message)


def _issue_email_action_token(
    db: Session, user_id: str, purpose: str, lifetime: timedelta,
) -> str:
    now = datetime.now(timezone.utc)
    db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    db.execute(delete(EmailActionToken).where(
        EmailActionToken.expires_at < now - timedelta(days=7)
    ).execution_options(synchronize_session=False))
    db.execute(update(EmailActionToken).where(
        EmailActionToken.user_id == user_id,
        EmailActionToken.purpose == purpose,
        EmailActionToken.used_at.is_(None),
        EmailActionToken.revoked_at.is_(None),
    ).values(revoked_at=now).execution_options(synchronize_session=False))
    raw = secrets.token_urlsafe(32)
    db.add(EmailActionToken(
        id=str(uuid.uuid4()), user_id=user_id, purpose=purpose,
        token_hash=_hash_token(raw), expires_at=now + lifetime,
    ))
    return raw


def _email_link(token: str, action: str) -> str:
    base = os.getenv("TIMEZ_PUBLIC_URL", "").rstrip("/")
    return f"{base}/#{action}={quote(token, safe='')}"


def _email_action_allowed(
    db: Session, purpose: str, subject_hash: str, ip_hash: str, now: datetime,
) -> bool:
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    elif dialect == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": f"timez-email-action-ip:{ip_hash}"},
        )
    cutoff = now - timedelta(hours=1)
    pair_count = db.scalar(select(func.count(SecurityEvent.id)).where(
        SecurityEvent.event_type == purpose,
        SecurityEvent.subject_hash == subject_hash,
        SecurityEvent.ip_hash == ip_hash,
        SecurityEvent.created_at >= cutoff,
    )) or 0
    subject_count = db.scalar(select(func.count(SecurityEvent.id)).where(
        SecurityEvent.event_type == purpose,
        SecurityEvent.subject_hash == subject_hash,
        SecurityEvent.created_at >= cutoff,
    )) or 0
    ip_count = db.scalar(select(func.count(SecurityEvent.id)).where(
        SecurityEvent.event_type == purpose,
        SecurityEvent.ip_hash == ip_hash,
        SecurityEvent.created_at >= cutoff,
    )) or 0
    return pair_count < 3 and subject_count < 5 and ip_count < 30


def _mfa_fernet(request: Request) -> Fernet:
    configured = os.getenv("TIMEZ_MFA_ENCRYPTION_KEY")
    if configured:
        return Fernet(configured.encode("ascii"))
    if os.getenv("TIMEZ_ENV") == "production":
        raise RuntimeError("Production requires TIMEZ_MFA_ENCRYPTION_KEY")
    derived = hashlib.sha256(
        (_secret(request) + ":timez-mfa-development-key").encode("utf-8")
    ).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def _totp_code(secret: str, timestamp: float | None = None) -> str:
    padded = secret + ("=" * ((8 - len(secret) % 8) % 8))
    key = base64.b32decode(padded, casefold=True)
    counter = int((time() if timestamp is None else timestamp) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def _verify_totp(secret: str, code: str) -> bool:
    if not code.isdigit() or len(code) != 6:
        return False
    current = time()
    return any(
        hmac.compare_digest(_totp_code(secret, current + offset * 30), code)
        for offset in (-1, 0, 1)
    )


def _normalise_recovery_code(value: str) -> str:
    return "".join(character for character in value.upper() if character.isalnum())


def _new_mfa_challenge(
    db: Session, user_id: str, secret: str,
) -> str:
    now = datetime.now(timezone.utc)
    jti = secrets.token_urlsafe(32)
    token = jwt.encode({
        "sub": user_id, "purpose": "mfa_challenge", "jti": jti,
        "iat": now, "exp": now + timedelta(minutes=5), "iss": "timez-api",
    }, secret, algorithm="HS256")
    db.add(MfaChallenge(
        id=str(uuid.uuid4()), user_id=user_id, token_hash=_hash_token(jti),
        expires_at=now + timedelta(minutes=5),
    ))
    return token


def _record_security_event(
    db: Session,
    event_type: str,
    user_id: str | None = None,
    session_id: str | None = None,
    subject_hash: str | None = None,
    ip_hash: str | None = None,
    details: dict | None = None,
) -> None:
    db.add(SecurityEvent(
        id=str(uuid.uuid4()),
        user_id=user_id,
        session_id=session_id,
        event_type=event_type,
        subject_hash=subject_hash,
        ip_hash=ip_hash,
        details=details or {},
    ))


def _audit(db: Session, workspace_id: str, actor_user_id: str, action: str,
           resource_type: str, resource_id: str, details: dict | None = None) -> None:
    db.add(AuditEvent(
        id=str(uuid.uuid4()), workspace_id=workspace_id, actor_user_id=actor_user_id,
        action=action, resource_type=resource_type, resource_id=resource_id,
        details=details or {},
    ))


def _membership(db: Session, workspace_id: str, user_id: str) -> Membership:
    membership = db.get(Membership, (workspace_id, user_id))
    if membership is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return membership


def _require_roles(db: Session, workspace_id: str, user_id: str,
                   allowed_roles: set[str]) -> Membership:
    membership = _membership(db, workspace_id, user_id)
    if membership.role not in allowed_roles:
        raise HTTPException(status_code=403, detail="Insufficient workspace role")
    return membership


def create_app(database_url: str | None = None, jwt_secret: str | None = None,
               create_schema: bool | None = None) -> FastAPI:
    configured_url = database_url or os.getenv("TIMEZ_API_DATABASE_URL")
    if configured_url is None:
        data_dir = Path.home() / ".timez"
        data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(data_dir, 0o700)
        url = f"sqlite:///{data_dir / 'api.sqlite3'}"
    else:
        url = configured_url
    secret = jwt_secret if jwt_secret is not None else os.getenv("TIMEZ_JWT_SECRET")
    production = os.getenv("TIMEZ_ENV") == "production"
    if production and not url.startswith("postgresql+psycopg://"):
        raise RuntimeError("Production deployments require PostgreSQL via postgresql+psycopg://")
    if production and create_schema is True:
        raise RuntimeError("Production schema changes must be applied with Alembic")
    if production and (not secret or len(secret) < 32):
        raise RuntimeError("Production requires TIMEZ_JWT_SECRET with at least 32 characters")
    allowed_hosts = [
        host.strip() for host in os.getenv("TIMEZ_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    ]
    if production and not allowed_hosts:
        raise RuntimeError("Production requires TIMEZ_ALLOWED_HOSTS")
    public_url = os.getenv("TIMEZ_PUBLIC_URL", "")
    if production:
        if not os.getenv("TIMEZ_SMTP_HOST") or not os.getenv("TIMEZ_SMTP_FROM"):
            raise RuntimeError("Production requires TIMEZ_SMTP_HOST and TIMEZ_SMTP_FROM")
        parsed_public_url = urlsplit(public_url)
        if (
            parsed_public_url.scheme != "https" or not parsed_public_url.netloc
            or parsed_public_url.path not in {"", "/"}
            or parsed_public_url.query or parsed_public_url.fragment
            or parsed_public_url.username or parsed_public_url.password
        ):
            raise RuntimeError("Production requires TIMEZ_PUBLIC_URL as an HTTPS origin")
        public_host = parsed_public_url.hostname or ""
        host_allowed = any(
            allowed == public_host
            or (allowed.startswith("*.") and public_host.endswith(allowed[1:]))
            for allowed in allowed_hosts
        )
        if not host_allowed:
            raise RuntimeError("TIMEZ_PUBLIC_URL host must be included in TIMEZ_ALLOWED_HOSTS")
        try:
            smtp_port = int(os.getenv("TIMEZ_SMTP_PORT", "587"))
        except ValueError:
            raise RuntimeError("TIMEZ_SMTP_PORT must be a valid TCP port") from None
        if not 1 <= smtp_port <= 65535:
            raise RuntimeError("TIMEZ_SMTP_PORT must be between 1 and 65535")
        if bool(os.getenv("TIMEZ_SMTP_USERNAME")) != bool(os.getenv("TIMEZ_SMTP_PASSWORD")):
            raise RuntimeError("Configure both SMTP username and password, or neither")
        if (
            os.getenv("TIMEZ_SMTP_USE_SSL") != "1"
            and os.getenv("TIMEZ_SMTP_STARTTLS", "1") != "1"
        ):
            raise RuntimeError("Production email delivery requires SMTP TLS")
        mfa_key = os.getenv("TIMEZ_MFA_ENCRYPTION_KEY")
        if not mfa_key:
            raise RuntimeError("Production requires TIMEZ_MFA_ENCRYPTION_KEY")
        try:
            Fernet(mfa_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            raise RuntimeError("TIMEZ_MFA_ENCRYPTION_KEY must be a valid Fernet key") from None
    auto_schema = create_schema if create_schema is not None else not production
    is_sqlite_memory = url in {"sqlite://", "sqlite:///:memory:"}
    sqlite_file = None
    if url.startswith("sqlite:///") and not is_sqlite_memory:
        sqlite_file = Path(url.removeprefix("sqlite:///").split("?")[0]).expanduser()
        if not sqlite_file.is_absolute():
            sqlite_file = Path.cwd() / sqlite_file
    engine_options = {"pool_pre_ping": True}
    if url.startswith("sqlite:"):
        engine_options["connect_args"] = {"check_same_thread": False}
        if is_sqlite_memory:
            engine_options["poolclass"] = StaticPool
    engine = create_engine(url, **engine_options)
    if url.startswith("sqlite:"):
        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if auto_schema:
            Base.metadata.create_all(engine)
        if sqlite_file is not None and sqlite_file.exists():
            os.chmod(sqlite_file, 0o600)
        yield
        engine.dispose()

    app = FastAPI(
        title="TimeZ API", version="0.13.0", lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    if production:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        started = perf_counter()
        request_id = uuid.uuid4().hex
        request.state.request_id = request_id
        logger.disabled = False
        logger.setLevel(logging.INFO)
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                oversized = int(content_length) > 1_048_576
            except ValueError:
                response = JSONResponse(
                    status_code=400, content={"detail": "Invalid content length"}
                )
            else:
                response = (
                    JSONResponse(status_code=413, content={"detail": "Request body exceeds 1 MiB"})
                    if oversized else None
                )
        else:
            response = None
        try:
            if response is None:
                response = await call_next(request)
        except Exception as exc:
            route = request.scope.get("route")
            logger.error(json.dumps({
                "event": "http.request",
                "request_id": request_id,
                "method": request.method,
                "route": getattr(route, "path", "unmatched"),
                "status_code": 500,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
                "exception_type": type(exc).__name__,
            }, separators=(",", ":"), sort_keys=True))
            response = JSONResponse(
                status_code=500, content={"detail": "Internal server error"}
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if request.url.path not in {"/docs", "/redoc"}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
                "base-uri 'self'; frame-ancestors 'none'"
            )
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
        if production and os.getenv("TIMEZ_ENABLE_HSTS") == "1":
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        route = request.scope.get("route")
        logger.log(
            logging.WARNING if response.status_code >= 500 else logging.INFO,
            json.dumps({
                "event": "http.request",
                "request_id": request_id,
                "method": request.method,
                "route": getattr(route, "path", "unmatched"),
                "status_code": response.status_code,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            }, separators=(",", ":"), sort_keys=True),
        )
        return response
    app.state.session_factory = factory
    app.state.jwt_secret = secret
    app.state.engine = engine

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "timez-api", "version": "0.13.0"}

    @app.get("/ready")
    def readiness():
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception:
            raise HTTPException(status_code=503, detail="Service is not ready") from None
        return {"status": "ready", "service": "timez-api"}

    @app.post("/v1/auth/register", response_model=UserOutput, status_code=201)
    def register(
        data: RegisterInput, request: Request,
        db: Annotated[Session, Depends(_session)],
    ):
        production = os.getenv("TIMEZ_ENV") == "production"
        email = str(data.email).lower()
        secret = _secret(request)
        subject_hash = _privacy_hash(email, secret)
        client_ip = request.client.host if request.client else "unknown"
        ip_hash = _privacy_hash(client_ip, secret)
        now = datetime.now(timezone.utc)
        registration_allowed = _email_action_allowed(
            db, "account.registration.requested", subject_hash, ip_hash, now,
        )
        _record_security_event(
            db, "account.registration.requested",
            subject_hash=subject_hash, ip_hash=ip_hash,
            details={"reason": "registration_request"},
        )
        db.commit()
        if not registration_allowed:
            raise HTTPException(
                status_code=429, detail="Too many registration attempts; try again later",
                headers={"Retry-After": "3600"},
            )
        user = User(
            id=str(uuid.uuid4()),
            email=email,
            password_hash=password_hasher.hash(data.password),
            email_verified_at=None if production else datetime.now(timezone.utc),
        )
        raw_token = None
        db.add(user)
        try:
            db.flush()
            user_id = user.id
            _record_security_event(db, "account.registered", user_id=user_id)
            if production:
                raw_token = _issue_email_action_token(
                    db, user_id, "verify_email", timedelta(hours=24)
                )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="Email already registered") from None
        if raw_token is not None:
            try:
                _send_email(
                    email,
                    "Verify your TimeZ email",
                    "Verify your TimeZ account within 24 hours using this link:\n"
                    + _email_link(raw_token, "verify_email"),
                )
                with db.begin():
                    _record_security_event(
                        db, "email_verification.sent", user_id=user_id,
                    )
            except Exception:
                with db.begin():
                    _record_security_event(
                        db, "email_verification.delivery_failed", user_id=user_id,
                        details={"reason": "delivery_unavailable"},
                    )
        return UserOutput(
            id=user_id, email=email,
            email_verified=not production,
        )

    @app.post("/v1/auth/token", response_model=LoginOutput)
    def login(data: LoginInput, request: Request, db: Annotated[Session, Depends(_session)]):
        email = str(data.email).lower()
        client_ip = request.client.host if request.client else "unknown"
        privacy_secret = _secret(request)
        subject_hash = _privacy_hash(email, privacy_secret)
        ip_hash = _privacy_hash(client_ip, privacy_secret)
        now = datetime.now(timezone.utc)
        dialect = db.get_bind().dialect.name
        if dialect == "sqlite":
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        elif dialect == "postgresql":
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
                {"lock_key": f"timez-login-ip:{ip_hash}"},
            )
        db.execute(delete(LoginAttempt).where(
            LoginAttempt.created_at < now - timedelta(hours=24)
        ).execution_options(synchronize_session=False))
        db.execute(delete(AuthSession).where(
            AuthSession.expires_at < now - timedelta(days=7)
        ).execution_options(synchronize_session=False))
        db.execute(delete(SecurityEvent).where(
            SecurityEvent.created_at < now - timedelta(days=180)
        ).execution_options(synchronize_session=False))
        db.execute(delete(MfaChallenge).where(
            MfaChallenge.expires_at < now - timedelta(days=7)
        ).execution_options(synchronize_session=False))
        cutoff = now - timedelta(minutes=15)
        pair_attempts = db.scalar(select(func.count(LoginAttempt.id)).where(
            LoginAttempt.subject_hash == subject_hash,
            LoginAttempt.ip_hash == ip_hash,
            LoginAttempt.created_at >= cutoff,
        )) or 0
        ip_attempts = db.scalar(select(func.count(LoginAttempt.id)).where(
            LoginAttempt.ip_hash == ip_hash,
            LoginAttempt.created_at >= cutoff,
        )) or 0
        if pair_attempts >= 5 or ip_attempts >= 30:
            throttled_user_id = db.scalar(select(User.id).where(User.email == email))
            _record_security_event(
                db, "login.throttled", user_id=throttled_user_id,
                subject_hash=subject_hash, ip_hash=ip_hash,
                details={"reason": "rate_limit"},
            )
            db.commit()
            raise HTTPException(
                status_code=429, detail="Too many login attempts; try again later",
                headers={"Retry-After": "900"},
            )
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            try:
                password_hasher.verify(DUMMY_PASSWORD_HASH, data.password)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                pass
            valid = False
        else:
            try:
                valid = password_hasher.verify(user.password_hash, data.password)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                valid = False
        email_verified = user is not None and user.email_verified_at is not None
        if not valid or user is None or not email_verified:
            _record_security_event(
                db, "login.failed", user_id=user.id if user else None,
                subject_hash=subject_hash, ip_hash=ip_hash,
                details={
                    "reason": "email_not_verified" if valid and user else "invalid_credentials"
                },
            )
            db.add(LoginAttempt(
                id=str(uuid.uuid4()), subject_hash=subject_hash, ip_hash=ip_hash,
            ))
            db.commit()
            raise HTTPException(status_code=401, detail="Incorrect email or password")
        db.execute(delete(LoginAttempt).where(
            LoginAttempt.subject_hash == subject_hash,
            LoginAttempt.ip_hash == ip_hash,
        ))
        if user.mfa_enabled_at is not None:
            challenge_token = _new_mfa_challenge(db, user.id, _secret(request))
            _record_security_event(
                db, "mfa.challenge_created", user_id=user.id,
                details={"method": "password"},
            )
            db.commit()
            return LoginOutput(mfa_required=True, challenge_token=challenge_token)
        session = AuthSession(
            id=str(uuid.uuid4()), user_id=user.id,
            expires_at=now + timedelta(days=30),
        )
        db.add(session)
        db.flush()
        _record_security_event(
            db, "login.succeeded", user_id=user.id, session_id=session.id,
            subject_hash=subject_hash, ip_hash=ip_hash,
            details={"method": "password"},
        )
        token_pair, refresh_record = _token_pair(user.id, session, _secret(request))
        db.add(refresh_record)
        db.commit()
        return LoginOutput(
            access_token=token_pair.access_token,
            refresh_token=token_pair.refresh_token,
            expires_in=token_pair.expires_in,
            refresh_expires_in=token_pair.refresh_expires_in,
        )

    @app.post("/v1/auth/verify-email")
    def verify_email(data: EmailTokenInput, db: Annotated[Session, Depends(_session)]):
        record = db.scalar(select(EmailActionToken).where(
            EmailActionToken.token_hash == _hash_token(data.token),
            EmailActionToken.purpose == "verify_email",
        ).with_for_update())
        now = datetime.now(timezone.utc)
        if (
            record is None or record.used_at is not None or record.revoked_at is not None
            or _as_utc(record.expires_at) <= now
        ):
            raise HTTPException(status_code=400, detail="Verification link is invalid or expired")
        user = db.get(User, record.user_id)
        if user is None:
            raise HTTPException(status_code=400, detail="Verification link is invalid or expired")
        record.used_at = now
        if user.email_verified_at is None:
            user.email_verified_at = now
        db.execute(update(EmailActionToken).where(
            EmailActionToken.user_id == user.id,
            EmailActionToken.purpose == "verify_email",
            EmailActionToken.id != record.id,
            EmailActionToken.used_at.is_(None),
            EmailActionToken.revoked_at.is_(None),
        ).values(revoked_at=now).execution_options(synchronize_session=False))
        _record_security_event(
            db, "email.verified", user_id=user.id,
            details={"method": "email_link"},
        )
        db.commit()
        return {"status": "verified", "email_verified": True}

    @app.post("/v1/auth/resend-verification", status_code=202)
    def resend_verification(
        data: EmailAddressInput,
        request: Request,
        db: Annotated[Session, Depends(_session)],
    ):
        email = str(data.email).lower()
        secret = _secret(request)
        subject_hash = _privacy_hash(email, secret)
        client_ip = request.client.host if request.client else "unknown"
        ip_hash = _privacy_hash(client_ip, secret)
        now = datetime.now(timezone.utc)
        allowed = _email_action_allowed(
            db, "email_verification.requested", subject_hash, ip_hash, now,
        )
        user = db.scalar(select(User).where(User.email == email)) if allowed else None
        raw_token = None
        user_id = user.id if user and user.email_verified_at is None else None
        if user_id is not None:
            raw_token = _issue_email_action_token(
                db, user_id, "verify_email", timedelta(hours=24),
            )
        _record_security_event(
            db, "email_verification.requested", user_id=user_id,
            subject_hash=subject_hash, ip_hash=ip_hash,
            details={"reason": "resend_requested"},
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"status": "accepted"}
        if raw_token is not None:
            try:
                _send_email(
                    email,
                    "Verify your TimeZ email",
                    "Verify your TimeZ account within 24 hours using this link:\n"
                    + _email_link(raw_token, "verify_email"),
                )
                with db.begin():
                    _record_security_event(
                        db, "email_verification.sent", user_id=user_id,
                    )
            except Exception:
                with db.begin():
                    _record_security_event(
                        db, "email_verification.delivery_failed", user_id=user_id,
                        details={"reason": "delivery_unavailable"},
                    )
        return {"status": "accepted"}

    @app.post("/v1/auth/forgot-password", status_code=202)
    def forgot_password(
        data: EmailAddressInput,
        request: Request,
        db: Annotated[Session, Depends(_session)],
    ):
        email = str(data.email).lower()
        secret = _secret(request)
        subject_hash = _privacy_hash(email, secret)
        client_ip = request.client.host if request.client else "unknown"
        ip_hash = _privacy_hash(client_ip, secret)
        now = datetime.now(timezone.utc)
        allowed = _email_action_allowed(
            db, "password_reset.requested", subject_hash, ip_hash, now,
        )
        user = db.scalar(select(User).where(User.email == email)) if allowed else None
        raw_token = None
        user_id = user.id if user else None
        if user_id is not None:
            raw_token = _issue_email_action_token(
                db, user_id, "password_reset", timedelta(minutes=30),
            )
        _record_security_event(
            db, "password_reset.requested", user_id=user_id,
            subject_hash=subject_hash, ip_hash=ip_hash,
            details={"reason": "request_received"},
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"status": "accepted"}
        if raw_token is not None:
            try:
                _send_email(
                    email,
                    "Reset your TimeZ password",
                    "This password reset link expires in 30 minutes:\n"
                    + _email_link(raw_token, "reset_password"),
                )
                with db.begin():
                    _record_security_event(
                        db, "password_reset.sent", user_id=user_id,
                    )
            except Exception:
                with db.begin():
                    _record_security_event(
                        db, "password_reset.delivery_failed", user_id=user_id,
                        details={"reason": "delivery_unavailable"},
                    )
        return {"status": "accepted"}

    @app.post("/v1/auth/reset-password", status_code=204)
    def reset_password(
        data: PasswordResetInput,
        db: Annotated[Session, Depends(_session)],
    ):
        record = db.scalar(select(EmailActionToken).where(
            EmailActionToken.token_hash == _hash_token(data.token),
            EmailActionToken.purpose == "password_reset",
        ).with_for_update())
        now = datetime.now(timezone.utc)
        if (
            record is None or record.used_at is not None or record.revoked_at is not None
            or _as_utc(record.expires_at) <= now
        ):
            raise HTTPException(status_code=400, detail="Password reset link is invalid or expired")
        user = db.get(User, record.user_id)
        if user is None:
            raise HTTPException(status_code=400, detail="Password reset link is invalid or expired")
        record.used_at = now
        user.password_hash = password_hasher.hash(data.password)
        if user.email_verified_at is None:
            user.email_verified_at = now
        db.execute(update(EmailActionToken).where(
            EmailActionToken.user_id == user.id,
            EmailActionToken.id != record.id,
            EmailActionToken.used_at.is_(None),
            EmailActionToken.revoked_at.is_(None),
        ).values(revoked_at=now).execution_options(synchronize_session=False))
        sessions = db.scalars(select(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
        )).all()
        for session in sessions:
            _revoke_session(db, session, now)
        _record_security_event(
            db, "password_reset.completed", user_id=user.id,
            details={"sessions_revoked": len(sessions)},
        )
        db.commit()
        return Response(status_code=204)

    @app.post("/v1/auth/refresh", response_model=TokenOutput)
    def refresh(data: RefreshInput, request: Request,
                db: Annotated[Session, Depends(_session)]):
        record = db.scalar(select(RefreshToken).where(
            RefreshToken.token_hash == _hash_token(data.refresh_token)
        ))
        if record is None:
            raise HTTPException(status_code=401, detail="Invalid refresh token")
        session = db.get(AuthSession, record.session_id)
        now = datetime.now(timezone.utc)
        if record.used_at is not None or record.revoked_at is not None:
            _record_security_event(
                db, "session.refresh_reuse_detected",
                user_id=session.user_id if session else None,
                session_id=session.id if session else None,
                details={"reason": "used_or_revoked_refresh_token"},
            )
            if session is not None and session.revoked_at is None:
                _revoke_session(db, session, now)
                db.commit()
            raise HTTPException(status_code=401, detail="Refresh token reuse detected")
        if (
            session is None or session.revoked_at is not None
            or _as_utc(session.expires_at) <= now or _as_utc(record.expires_at) <= now
        ):
            _record_security_event(
                db, "session.refresh_rejected",
                user_id=session.user_id if session else None,
                session_id=session.id if session else None,
                details={"reason": "expired_or_revoked"},
            )
            if session is not None and session.revoked_at is None:
                _revoke_session(db, session, now)
                db.commit()
            raise HTTPException(status_code=401, detail="Expired or revoked refresh token")
        consumed = db.execute(update(RefreshToken).where(
            RefreshToken.id == record.id,
            RefreshToken.used_at.is_(None), RefreshToken.revoked_at.is_(None),
        ).values(used_at=now))
        if consumed.rowcount != 1:
            _record_security_event(
                db, "session.refresh_reuse_detected",
                user_id=session.user_id, session_id=session.id,
                details={"reason": "concurrent_refresh"},
            )
            _revoke_session(db, session, now)
            db.commit()
            raise HTTPException(status_code=401, detail="Refresh token reuse detected")
        user = db.get(User, session.user_id)
        if user is None:
            _revoke_session(db, session, now)
            db.commit()
            raise HTTPException(status_code=401, detail="Invalid refresh token")
        token_pair, next_refresh = _token_pair(user.id, session, _secret(request))
        db.add(next_refresh)
        _record_security_event(
            db, "session.refreshed", user_id=user.id, session_id=session.id,
        )
        db.commit()
        return token_pair

    @app.post("/v1/auth/logout", status_code=204)
    def logout(request: Request, user: Annotated[User, Depends(_current_user)],
               db: Annotated[Session, Depends(_session)]):
        session = db.get(AuthSession, request.state.session_id)
        if session is not None and session.revoked_at is None:
            _revoke_session(db, session, datetime.now(timezone.utc))
            _record_security_event(
                db, "session.revoked", user_id=user.id, session_id=session.id,
                details={"reason": "logout"},
            )
            db.commit()
        return Response(status_code=204)

    @app.get("/v1/me", response_model=UserOutput)
    def me(user: Annotated[User, Depends(_current_user)]):
        return UserOutput(
            id=user.id, email=user.email, email_verified=user.email_verified_at is not None,
        )

    @app.get("/v1/me/sessions", response_model=list[SessionOutput])
    def list_sessions(
        request: Request,
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        rows = db.scalars(
            select(AuthSession)
            .where(AuthSession.user_id == user.id)
            .order_by(AuthSession.created_at.desc())
            .limit(100)
        ).all()
        return [
            SessionOutput(
                id=row.id,
                created_at=row.created_at,
                expires_at=row.expires_at,
                revoked_at=row.revoked_at,
                is_current=row.id == request.state.session_id,
            )
            for row in rows
        ]

    @app.delete("/v1/me/sessions/{session_id}", status_code=204)
    def revoke_session(
        session_id: str,
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        session = db.get(AuthSession, session_id)
        if session is None or session.user_id != user.id:
            raise HTTPException(status_code=404, detail="Session not found")
        if session.revoked_at is not None:
            raise HTTPException(status_code=409, detail="Session is already revoked")
        _revoke_session(db, session, datetime.now(timezone.utc))
        _record_security_event(
            db, "session.revoked", user_id=user.id, session_id=session.id,
            details={"reason": "user_revoked"},
        )
        db.commit()
        return Response(status_code=204)

    @app.post("/v1/auth/logout-all", status_code=204)
    def logout_all(
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        sessions = db.scalars(select(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
        )).all()
        now = datetime.now(timezone.utc)
        for session in sessions:
            _revoke_session(db, session, now)
        _record_security_event(
            db, "sessions.revoked_all", user_id=user.id,
            details={"session_count": len(sessions)},
        )
        db.commit()
        return Response(status_code=204)

    @app.get("/v1/me/security-events", response_model=list[SecurityEventOutput])
    def list_security_events(
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        db.execute(delete(SecurityEvent).where(
            SecurityEvent.created_at < datetime.now(timezone.utc) - timedelta(days=180)
        ).execution_options(synchronize_session=False))
        db.commit()
        rows = db.scalars(
            select(SecurityEvent)
            .where(SecurityEvent.user_id == user.id)
            .order_by(SecurityEvent.created_at.desc())
            .limit(100)
        ).all()
        return [
            SecurityEventOutput(
                id=row.id, event_type=row.event_type,
                details=row.details, created_at=row.created_at,
            )
            for row in rows
        ]

    @app.get("/v1/me/mfa/status")
    def mfa_status(
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        remaining = db.scalar(select(func.count(MfaRecoveryCode.id)).where(
            MfaRecoveryCode.user_id == user.id,
            MfaRecoveryCode.used_at.is_(None),
        )) or 0
        return {
            "enabled": user.mfa_enabled_at is not None,
            "setup_pending": user.totp_secret_encrypted is not None
            and user.mfa_enabled_at is None,
            "recovery_codes_remaining": remaining,
        }

    @app.post("/v1/me/mfa/setup")
    def setup_mfa(
        request: Request,
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        if user.mfa_enabled_at is not None:
            raise HTTPException(status_code=409, detail="MFA is already enabled")
        secret = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
        user.totp_secret_encrypted = _mfa_fernet(request).encrypt(
            secret.encode("ascii")
        ).decode("ascii")
        _record_security_event(
            db, "mfa.setup_started", user_id=user.id,
        )
        db.commit()
        label = quote(f"TimeZ:{user.email}", safe="")
        issuer = quote("TimeZ", safe="")
        uri = (
            f"otpauth://totp/{label}?secret={secret}&issuer={issuer}"
            "&algorithm=SHA1&digits=6&period=30"
        )
        return {"secret": secret, "otpauth_url": uri}

    @app.post("/v1/me/mfa/confirm")
    def confirm_mfa(
        data: MfaConfirmInput,
        request: Request,
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        if user.mfa_enabled_at is not None:
            raise HTTPException(status_code=409, detail="MFA is already enabled")
        if not user.totp_secret_encrypted:
            raise HTTPException(status_code=409, detail="Start MFA setup first")
        try:
            secret = _mfa_fernet(request).decrypt(
                user.totp_secret_encrypted.encode("ascii")
            ).decode("ascii")
        except InvalidToken:
            raise HTTPException(status_code=500, detail="MFA secret cannot be decrypted") from None
        if not _verify_totp(secret, data.code):
            raise HTTPException(status_code=400, detail="Invalid authenticator code")
        now = datetime.now(timezone.utc)
        user.mfa_enabled_at = now
        db.execute(delete(MfaRecoveryCode).where(
            MfaRecoveryCode.user_id == user.id
        ).execution_options(synchronize_session=False))
        recovery_codes = [secrets.token_hex(12).upper() for _ in range(10)]
        for code in recovery_codes:
            db.add(MfaRecoveryCode(
                id=str(uuid.uuid4()), user_id=user.id,
                code_hash=_hash_token(code),
            ))
        _record_security_event(
            db, "mfa.enabled", user_id=user.id,
            details={"recovery_codes_issued": len(recovery_codes)},
        )
        db.commit()
        formatted = [f"{code[:6]}-{code[6:12]}-{code[12:18]}-{code[18:]}" for code in recovery_codes]
        return {"enabled": True, "recovery_codes": formatted}

    @app.post("/v1/auth/mfa/verify", response_model=LoginOutput)
    def verify_mfa(
        data: MfaVerifyInput,
        request: Request,
        db: Annotated[Session, Depends(_session)],
    ):
        if bool(data.code) == bool(data.recovery_code):
            raise HTTPException(
                status_code=422, detail="Provide exactly one authenticator or recovery code"
            )
        try:
            payload = jwt.decode(
                data.challenge_token, _secret(request), algorithms=["HS256"],
                issuer="timez-api",
                options={"require": ["exp", "iat", "sub", "jti", "purpose", "iss"]},
            )
            if payload.get("purpose") != "mfa_challenge":
                raise ValueError("wrong token purpose")
            user_id = payload.get("sub")
            jti = payload.get("jti")
            if not isinstance(user_id, str) or not isinstance(jti, str):
                raise ValueError("invalid challenge claims")
        except (jwt.InvalidTokenError, ValueError, RuntimeError):
            raise HTTPException(status_code=401, detail="MFA challenge is invalid or expired") from None
        challenge = db.scalar(select(MfaChallenge).where(
            MfaChallenge.token_hash == _hash_token(jti),
            MfaChallenge.user_id == user_id,
        ).with_for_update())
        now = datetime.now(timezone.utc)
        if (
            challenge is None or challenge.used_at is not None
            or _as_utc(challenge.expires_at) <= now or challenge.attempts >= 5
        ):
            raise HTTPException(status_code=401, detail="MFA challenge is invalid or expired")
        user = db.get(User, user_id)
        if user is None or user.mfa_enabled_at is None or not user.totp_secret_encrypted:
            raise HTTPException(status_code=401, detail="MFA challenge is invalid or expired")
        method = "totp"
        valid = False
        recovery = None
        if data.code:
            try:
                secret = _mfa_fernet(request).decrypt(
                    user.totp_secret_encrypted.encode("ascii")
                ).decode("ascii")
            except InvalidToken:
                raise HTTPException(status_code=500, detail="MFA secret cannot be decrypted") from None
            valid = _verify_totp(secret, data.code)
        else:
            method = "recovery_code"
            normalized = _normalise_recovery_code(data.recovery_code or "")
            recovery = db.scalar(select(MfaRecoveryCode).where(
                MfaRecoveryCode.user_id == user.id,
                MfaRecoveryCode.code_hash == _hash_token(normalized),
                MfaRecoveryCode.used_at.is_(None),
            ).with_for_update())
            valid = recovery is not None
        if not valid:
            challenge.attempts += 1
            if challenge.attempts >= 5:
                challenge.used_at = now
            _record_security_event(
                db, "mfa.challenge_failed", user_id=user.id,
                details={"attempts": challenge.attempts},
            )
            db.commit()
            raise HTTPException(status_code=401, detail="Invalid MFA code")
        challenge.used_at = now
        if recovery is not None:
            recovery.used_at = now
        session = AuthSession(
            id=str(uuid.uuid4()), user_id=user.id,
            expires_at=now + timedelta(days=30),
        )
        db.add(session)
        db.flush()
        token_pair, refresh_record = _token_pair(user.id, session, _secret(request))
        db.add(refresh_record)
        _record_security_event(
            db, "login.succeeded", user_id=user.id, session_id=session.id,
            details={"method": "password+mfa", "mfa_factor": method},
        )
        _record_security_event(
            db, "mfa.challenge_succeeded", user_id=user.id,
            session_id=session.id, details={"factor": method},
        )
        db.commit()
        return LoginOutput(
            access_token=token_pair.access_token,
            refresh_token=token_pair.refresh_token,
            expires_in=token_pair.expires_in,
            refresh_expires_in=token_pair.refresh_expires_in,
        )

    @app.post("/v1/me/mfa/disable", status_code=204)
    def disable_mfa(
        data: MfaDisableInput,
        request: Request,
        user: Annotated[User, Depends(_current_user)],
        db: Annotated[Session, Depends(_session)],
    ):
        if user.mfa_enabled_at is None or not user.totp_secret_encrypted:
            raise HTTPException(status_code=409, detail="MFA is not enabled")
        try:
            password_valid = password_hasher.verify(user.password_hash, data.password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            password_valid = False
        if not password_valid or bool(data.code) == bool(data.recovery_code):
            raise HTTPException(status_code=401, detail="MFA disable verification failed")
        try:
            secret = _mfa_fernet(request).decrypt(
                user.totp_secret_encrypted.encode("ascii")
            ).decode("ascii")
        except InvalidToken:
            raise HTTPException(status_code=500, detail="MFA secret cannot be decrypted") from None
        now = datetime.now(timezone.utc)
        if data.code:
            valid = _verify_totp(secret, data.code)
        else:
            normalized = _normalise_recovery_code(data.recovery_code or "")
            recovery = db.scalar(select(MfaRecoveryCode).where(
                MfaRecoveryCode.user_id == user.id,
                MfaRecoveryCode.code_hash == _hash_token(normalized),
                MfaRecoveryCode.used_at.is_(None),
            ).with_for_update())
            valid = recovery is not None
            if recovery is not None:
                recovery.used_at = now
        if not valid:
            raise HTTPException(status_code=401, detail="MFA disable verification failed")
        user.mfa_enabled_at = None
        user.totp_secret_encrypted = None
        db.execute(delete(MfaRecoveryCode).where(
            MfaRecoveryCode.user_id == user.id
        ).execution_options(synchronize_session=False))
        db.execute(delete(MfaChallenge).where(
            MfaChallenge.user_id == user.id
        ).execution_options(synchronize_session=False))
        sessions = db.scalars(select(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
        )).all()
        for session in sessions:
            _revoke_session(db, session, now)
        _record_security_event(
            db, "mfa.disabled", user_id=user.id,
            details={"sessions_revoked": len(sessions)},
        )
        db.commit()
        return Response(status_code=204)

    @app.post("/v1/workspaces", response_model=WorkspaceOutput, status_code=201)
    def create_workspace(data: WorkspaceInput, user: Annotated[User, Depends(_current_user)],
                         db: Annotated[Session, Depends(_session)]):
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="Workspace name must not be empty")
        workspace = Workspace(id=str(uuid.uuid4()), name=name, owner_user_id=user.id)
        db.add(workspace)
        db.flush()
        membership = Membership(workspace_id=workspace.id, user_id=user.id, role="owner")
        db.add(membership)
        _audit(db, workspace.id, user.id, "workspace.created", "workspace", workspace.id,
               {"name": workspace.name})
        db.commit()
        return WorkspaceOutput(id=workspace.id, name=workspace.name, role="owner")

    @app.get("/v1/workspaces", response_model=list[WorkspaceOutput])
    def list_workspaces(user: Annotated[User, Depends(_current_user)],
                        db: Annotated[Session, Depends(_session)]):
        rows = db.execute(select(Workspace, Membership.role).join(
            Membership, Membership.workspace_id == Workspace.id
        ).where(Membership.user_id == user.id)).all()
        return [WorkspaceOutput(id=w.id, name=w.name, role=role) for w, role in rows]

    @app.post("/v1/workspaces/{workspace_id}/invites",
              response_model=InviteOutput, status_code=201)
    def create_invite(workspace_id: str, data: InviteInput,
                      user: Annotated[User, Depends(_current_user)],
                      db: Annotated[Session, Depends(_session)]):
        membership = _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        if data.role == "admin" and membership.role != "owner":
            raise HTTPException(status_code=403, detail="Only owners can invite admins")
        workspace = db.scalar(
            select(Workspace).where(Workspace.id == workspace_id).with_for_update()
        )
        if workspace is None:
            raise HTTPException(status_code=404, detail="Workspace not found")
        email = str(data.email).lower()
        existing_member = db.execute(
            select(Membership).join(User, User.id == Membership.user_id)
            .where(Membership.workspace_id == workspace_id, User.email == email)
        ).scalar_one_or_none()
        if existing_member is not None:
            raise HTTPException(status_code=409, detail="User is already a workspace member")
        now = datetime.now(timezone.utc)
        db.execute(update(WorkspaceInvite).where(
            WorkspaceInvite.workspace_id == workspace_id,
            WorkspaceInvite.email == email,
            WorkspaceInvite.accepted_at.is_(None),
            WorkspaceInvite.revoked_at.is_(None),
            WorkspaceInvite.expires_at <= now,
        ).values(revoked_at=now).execution_options(synchronize_session=False))
        active_invite = db.scalar(select(WorkspaceInvite).where(
            WorkspaceInvite.workspace_id == workspace_id,
            WorkspaceInvite.email == email,
            WorkspaceInvite.accepted_at.is_(None),
            WorkspaceInvite.revoked_at.is_(None),
            WorkspaceInvite.expires_at > now,
        ))
        if active_invite is not None:
            raise HTTPException(status_code=409, detail="An active invite already exists")
        raw_token = secrets.token_urlsafe(32)
        invite = WorkspaceInvite(
            id=str(uuid.uuid4()), workspace_id=workspace_id, email=email,
            role=data.role, token_hash=_hash_token(raw_token), invited_by=user.id,
            expires_at=now + timedelta(days=7),
        )
        db.add(invite)
        _audit(db, workspace_id, user.id, "invite.created", "invite", invite.id,
               {"email": email, "role": data.role})
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="An active invite already exists") from None
        return InviteOutput(
            id=invite.id, email=invite.email, role=invite.role,
            expires_at=invite.expires_at, token=raw_token,
        )

    @app.get("/v1/workspaces/{workspace_id}/members",
             response_model=list[MemberOutput])
    def list_members(workspace_id: str,
                     user: Annotated[User, Depends(_current_user)],
                     db: Annotated[Session, Depends(_session)]):
        _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        rows = db.execute(
            select(Membership, User).join(User, User.id == Membership.user_id)
            .where(Membership.workspace_id == workspace_id).order_by(User.email)
        ).all()
        return [MemberOutput(
            workspace_id=workspace_id, user_id=member.user_id, email=person.email, role=member.role,
            created_at=member.created_at,
        ) for member, person in rows]

    @app.get("/v1/workspaces/{workspace_id}/invites",
             response_model=list[InviteOutput])
    def list_invites(workspace_id: str,
                     user: Annotated[User, Depends(_current_user)],
                     db: Annotated[Session, Depends(_session)]):
        _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        rows = db.scalars(select(WorkspaceInvite).where(
            WorkspaceInvite.workspace_id == workspace_id,
            WorkspaceInvite.revoked_at.is_(None),
            WorkspaceInvite.accepted_at.is_(None),
            WorkspaceInvite.expires_at > datetime.now(timezone.utc),
        ).order_by(WorkspaceInvite.created_at.desc())).all()
        return [InviteOutput(
            id=row.id, email=row.email, role=row.role, expires_at=row.expires_at,
        ) for row in rows]

    @app.post("/v1/invites/accept", response_model=MemberOutput)
    def accept_invite(data: InviteAcceptInput,
                      user: Annotated[User, Depends(_current_user)],
                      db: Annotated[Session, Depends(_session)]):
        invite = db.scalar(select(WorkspaceInvite).where(
            WorkspaceInvite.token_hash == _hash_token(data.token)
        ))
        if invite is None:
            raise HTTPException(status_code=404, detail="Invite not found")
        now = datetime.now(timezone.utc)
        if invite.revoked_at is not None or invite.accepted_at is not None:
            raise HTTPException(status_code=409, detail="Invite is no longer active")
        if _as_utc(invite.expires_at) <= now:
            raise HTTPException(status_code=410, detail="Invite has expired")
        if invite.email != user.email:
            raise HTTPException(
                status_code=403, detail="Invite email does not match signed-in user"
            )
        if db.get(Membership, (invite.workspace_id, user.id)) is not None:
            raise HTTPException(status_code=409, detail="User is already a workspace member")
        claimed = db.execute(update(WorkspaceInvite).where(
            WorkspaceInvite.id == invite.id,
            WorkspaceInvite.accepted_at.is_(None),
            WorkspaceInvite.revoked_at.is_(None),
            WorkspaceInvite.expires_at > now,
        ).values(accepted_at=now).execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            raise HTTPException(status_code=409, detail="Invite is no longer active")
        membership = Membership(
            workspace_id=invite.workspace_id, user_id=user.id, role=invite.role,
        )
        db.add(membership)
        _audit(db, invite.workspace_id, user.id, "invite.accepted", "invite", invite.id,
               {"role": invite.role})
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="Invite was already accepted") from None
        return MemberOutput(
            workspace_id=invite.workspace_id, user_id=user.id,
            email=user.email, role=membership.role,
            created_at=membership.created_at,
        )

    @app.patch("/v1/workspaces/{workspace_id}/members/{member_user_id}",
               response_model=MemberOutput)
    def change_member_role(workspace_id: str, member_user_id: str, data: RoleUpdateInput,
                           user: Annotated[User, Depends(_current_user)],
                           db: Annotated[Session, Depends(_session)]):
        _require_roles(db, workspace_id, user.id, {"owner"})
        membership = db.get(Membership, (workspace_id, member_user_id))
        if membership is None:
            raise HTTPException(status_code=404, detail="Workspace member not found")
        workspace = db.get(Workspace, workspace_id)
        if workspace is None or workspace.owner_user_id == member_user_id:
            raise HTTPException(status_code=409, detail="Workspace owner role cannot be changed")
        previous_role = membership.role
        membership.role = data.role
        _audit(db, workspace_id, user.id, "member.role_changed", "membership", member_user_id,
               {"from": previous_role, "to": data.role})
        db.commit()
        person = db.get(User, member_user_id)
        return MemberOutput(
            workspace_id=workspace_id, user_id=member_user_id,
            email=person.email, role=membership.role,
            created_at=membership.created_at,
        )

    @app.delete("/v1/workspaces/{workspace_id}/members/{member_user_id}", status_code=204)
    def remove_member(workspace_id: str, member_user_id: str,
                      user: Annotated[User, Depends(_current_user)],
                      db: Annotated[Session, Depends(_session)]):
        actor = _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        membership = db.get(Membership, (workspace_id, member_user_id))
        if membership is None:
            raise HTTPException(status_code=404, detail="Workspace member not found")
        workspace = db.get(Workspace, workspace_id)
        if workspace is None or workspace.owner_user_id == member_user_id:
            raise HTTPException(status_code=409, detail="Workspace owner cannot be removed")
        if actor.role == "admin" and membership.role != "member":
            raise HTTPException(status_code=403, detail="Admins can remove members only")
        _audit(db, workspace_id, user.id, "member.removed", "membership", member_user_id,
               {"role": membership.role})
        db.delete(membership)
        db.commit()
        return Response(status_code=204)

    @app.delete("/v1/workspaces/{workspace_id}/invites/{invite_id}", status_code=204)
    def revoke_invite(workspace_id: str, invite_id: str,
                      user: Annotated[User, Depends(_current_user)],
                      db: Annotated[Session, Depends(_session)]):
        _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        invite = db.scalar(select(WorkspaceInvite).where(
            WorkspaceInvite.id == invite_id, WorkspaceInvite.workspace_id == workspace_id
        ))
        if invite is None:
            raise HTTPException(status_code=404, detail="Invite not found")
        if invite.accepted_at is not None or invite.revoked_at is not None:
            raise HTTPException(status_code=409, detail="Invite is no longer active")
        now = datetime.now(timezone.utc)
        revoked = db.execute(update(WorkspaceInvite).where(
            WorkspaceInvite.id == invite.id,
            WorkspaceInvite.accepted_at.is_(None),
            WorkspaceInvite.revoked_at.is_(None),
        ).values(revoked_at=now).execution_options(synchronize_session=False))
        if revoked.rowcount != 1:
            raise HTTPException(status_code=409, detail="Invite is no longer active")
        _audit(db, workspace_id, user.id, "invite.revoked", "invite", invite.id,
               {"email": invite.email})
        db.commit()
        return Response(status_code=204)

    @app.post(
        "/v1/workspaces/{workspace_id}/projects",
        response_model=ProjectOutput, status_code=201,
    )
    def create_project(workspace_id: str, data: ProjectInput,
                       user: Annotated[User, Depends(_current_user)],
                       db: Annotated[Session, Depends(_session)]):
        _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="Project name must not be empty")
        project = Project(id=str(uuid.uuid4()), workspace_id=workspace_id, name=name)
        db.add(project)
        _audit(db, workspace_id, user.id, "project.created", "project", project.id,
               {"name": project.name})
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=409, detail="Project name already exists in workspace"
            ) from None
        return ProjectOutput(
            id=project.id, workspace_id=project.workspace_id,
            name=project.name, created_at=project.created_at,
        )

    @app.get("/v1/workspaces/{workspace_id}/projects", response_model=list[ProjectOutput])
    def list_projects(workspace_id: str, user: Annotated[User, Depends(_current_user)],
                      db: Annotated[Session, Depends(_session)]):
        _membership(db, workspace_id, user.id)
        rows = db.scalars(
            select(Project).where(Project.workspace_id == workspace_id)
            .order_by(Project.created_at)
        ).all()
        return [
            ProjectOutput(
                id=p.id, workspace_id=p.workspace_id,
                name=p.name, created_at=p.created_at,
            ) for p in rows
        ]

    @app.get("/v1/workspaces/{workspace_id}/audit-events",
             response_model=list[AuditEventOutput])
    def list_audit_events(workspace_id: str,
                          user: Annotated[User, Depends(_current_user)],
                          db: Annotated[Session, Depends(_session)]):
        membership = _membership(db, workspace_id, user.id)
        if membership.role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Workspace admin role required")
        rows = db.scalars(
            select(AuditEvent).where(AuditEvent.workspace_id == workspace_id)
            .order_by(AuditEvent.created_at.desc()).limit(100)
        ).all()
        return [AuditEventOutput(
            id=row.id, actor_user_id=row.actor_user_id, action=row.action,
            resource_type=row.resource_type, resource_id=row.resource_id,
            details=row.details, created_at=row.created_at,
        ) for row in rows]

    @app.post("/v1/workspaces/{workspace_id}/projects/{project_id}/forecasts",
              response_model=ForecastOutput, status_code=201)
    def create_forecast(workspace_id: str, project_id: str, data: ForecastInput,
                        user: Annotated[User, Depends(_current_user)],
                        db: Annotated[Session, Depends(_session)]):
        _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        project = db.scalar(select(Project).where(
            Project.id == project_id, Project.workspace_id == workspace_id
        ))
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            task_data = [item.model_dump() for item in data.tasks]
            for item in task_data:
                item["name"] = item["name"].strip()
                if not item["name"]:
                    raise ValueError("Task name must not be empty")
                item["dependencies"] = tuple(item["dependencies"])
            tasks = [Task(**item) for item in task_data]
            result = estimate(tasks)
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        task_data = [asdict(task) for task in tasks]
        forecast = Forecast(id=str(uuid.uuid4()), workspace_id=workspace_id,
                            project_id=project_id, tasks=task_data,
                            estimate=result.to_dict(), created_by=user.id)
        db.add(forecast)
        _audit(db, workspace_id, user.id, "forecast.created", "forecast", forecast.id,
               {"project_id": project_id, "task_count": len(tasks)})
        db.commit()
        return ForecastOutput(id=forecast.id, project_id=project_id,
                              estimate=forecast.estimate, tasks=forecast.tasks,
                              created_at=forecast.created_at)

    @app.post(
        "/v1/workspaces/{workspace_id}/projects/{project_id}/forecasts/{forecast_id}/actuals",
        response_model=ActualOutput, status_code=201,
    )
    def create_actual(workspace_id: str, project_id: str, forecast_id: str,
                      data: ActualInput,
                      user: Annotated[User, Depends(_current_user)],
                      db: Annotated[Session, Depends(_session)]):
        _require_roles(db, workspace_id, user.id, {"owner", "admin"})
        forecast = db.scalar(select(Forecast).where(
            Forecast.id == forecast_id, Forecast.project_id == project_id,
            Forecast.workspace_id == workspace_id,
        ))
        if forecast is None:
            raise HTTPException(status_code=404, detail="Forecast not found")
        task_names = {task.get("name") for task in forecast.tasks}
        task_name = data.task_name.strip()
        if task_name not in task_names:
            raise HTTPException(status_code=422, detail="task_name must exist in the forecast")
        actual = Actual(
            id=str(uuid.uuid4()), workspace_id=workspace_id, project_id=project_id,
            forecast_id=forecast_id, task_name=task_name, actual_hours=data.actual_hours,
            evidence_ref=data.evidence_ref.strip() if data.evidence_ref else None,
            notes=data.notes.strip() if data.notes else None, recorded_by=user.id,
        )
        db.add(actual)
        _audit(db, workspace_id, user.id, "actual.recorded", "actual", actual.id,
               {"forecast_id": forecast_id, "task_name": task_name})
        db.commit()
        return ActualOutput(
            id=actual.id, project_id=project_id, forecast_id=forecast_id,
            task_name=task_name, actual_hours=actual.actual_hours,
            evidence_ref=actual.evidence_ref, notes=actual.notes,
            recorded_by=actual.recorded_by, recorded_at=actual.recorded_at,
        )

    @app.get(
        "/v1/workspaces/{workspace_id}/projects/{project_id}/forecasts/{forecast_id}/actuals",
        response_model=list[ActualOutput],
    )
    def list_actuals(workspace_id: str, project_id: str, forecast_id: str,
                     user: Annotated[User, Depends(_current_user)],
                     db: Annotated[Session, Depends(_session)]):
        _membership(db, workspace_id, user.id)
        forecast_exists = db.scalar(select(Forecast.id).where(
            Forecast.id == forecast_id, Forecast.project_id == project_id,
            Forecast.workspace_id == workspace_id,
        ))
        if forecast_exists is None:
            raise HTTPException(status_code=404, detail="Forecast not found")
        rows = db.scalars(select(Actual).where(
            Actual.workspace_id == workspace_id, Actual.project_id == project_id,
            Actual.forecast_id == forecast_id,
        ).order_by(Actual.recorded_at.desc())).all()
        return [ActualOutput(
            id=row.id, project_id=row.project_id, forecast_id=row.forecast_id,
            task_name=row.task_name, actual_hours=row.actual_hours,
            evidence_ref=row.evidence_ref, notes=row.notes,
            recorded_by=row.recorded_by, recorded_at=row.recorded_at,
        ) for row in rows]

    @app.get("/v1/workspaces/{workspace_id}/calibration")
    def calibration_report(workspace_id: str,
                           user: Annotated[User, Depends(_current_user)],
                           db: Annotated[Session, Depends(_session)]):
        _membership(db, workspace_id, user.id)
        rows = db.execute(
            select(Actual, Forecast).join(
                Forecast, Forecast.id == Actual.forecast_id
            ).where(Actual.workspace_id == workspace_id)
            .order_by(Actual.recorded_at.desc())
        ).all()
        samples = []
        seen_tasks = set()
        for actual, forecast in rows:
            sample_key = (forecast.id, actual.task_name)
            if sample_key in seen_tasks:
                continue
            seen_tasks.add(sample_key)
            task_data = next(
                (task for task in forecast.tasks if task.get("name") == actual.task_name), None
            )
            if task_data is None:
                continue
            independent_task = {**task_data, "dependencies": ()}
            task_estimate = estimate([Task(**independent_task)])
            samples.append({
                "forecast_hours": task_estimate.expected_hours,
                "interval_low_hours": task_estimate.confidence_low_hours,
                "interval_high_hours": task_estimate.confidence_high_hours,
                "actual_hours": actual.actual_hours,
                "evidence_ref_count": int(bool(actual.evidence_ref)),
                "notes_count": int(bool(actual.notes)),
            })
        return evaluate_calibration(samples)

    @app.get("/v1/workspaces/{workspace_id}/projects/{project_id}/forecasts",
             response_model=list[ForecastOutput])
    def list_forecasts(workspace_id: str, project_id: str,
                       user: Annotated[User, Depends(_current_user)],
                       db: Annotated[Session, Depends(_session)]):
        _membership(db, workspace_id, user.id)
        rows = db.scalars(select(Forecast).where(
            Forecast.workspace_id == workspace_id, Forecast.project_id == project_id
        ).order_by(Forecast.created_at.desc())).all()
        if db.scalar(select(Project.id).where(
            Project.id == project_id, Project.workspace_id == workspace_id
        )) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return [ForecastOutput(id=f.id, project_id=f.project_id, estimate=f.estimate,
                               tasks=f.tasks, created_at=f.created_at) for f in rows]

    dashboard_dir = Path(__file__).resolve().parents[2] / "dashboard"
    if dashboard_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(dashboard_dir), html=True), name="dashboard")
    return app


app = create_app()
