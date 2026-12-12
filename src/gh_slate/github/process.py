from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from decimal import Decimal
from typing import BinaryIO, Protocol, cast
from urllib.parse import quote

from gh_slate.codec.errors import CodecError
from gh_slate.codec.json import JsonLimits, JsonValue, strict_loads
from gh_slate.errors import GhSlateError
from gh_slate.github.models import GitHubActor


@dataclass(frozen=True, slots=True)
class GhProcessLimits:
    timeout_seconds: float = 30.0
    max_stdout_bytes: int = 32 * 1024 * 1024
    max_stderr_bytes: int = 64 * 1024

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{item.name} must be a positive number")
        for name in ("max_stdout_bytes", "max_stderr_bytes"):
            if not isinstance(getattr(self, name), int):
                raise ValueError(f"{name} must be a positive integer")


DEFAULT_GH_PROCESS_LIMITS = GhProcessLimits()
_PROCESS_CLEANUP_TIMEOUT_SECONDS = 1.0
# Installation tokens (including Actions' GITHUB_TOKEN) have a viewer but cannot
# use GET /user. Keep this one query fixed, with no caller-supplied variables.
_VIEWER_QUERY = ("api", "graphql", "--raw-field", "query=query { viewer { login id: databaseId } }")


class _ProcessTree(Protocol):
    def terminate(self) -> None: ...

    def close(self) -> None: ...

    def launch_error(self, stderr: bytes) -> OSError | None: ...


class _ProcessHandoffInterrupted(OSError):
    """The gated command may have started before its runner took ownership."""

    def __init__(self, error_type: str, *, cleanup_error_type: str | None = None) -> None:
        super().__init__("managed process handoff was interrupted")
        self.error_type = error_type
        self.cleanup_error_type = cleanup_error_type


def _spawn_process(
    argv: tuple[str, ...],
    *,
    environment: Mapping[str, str] | None,
    stdin: int = subprocess.DEVNULL,
) -> tuple[subprocess.Popen[bytes], _ProcessTree | None]:
    if os.name == "nt":
        from gh_slate.github._windows_process import spawn_windows_process

        return spawn_windows_process(argv, environment=environment, stdin=stdin)
    return (
        subprocess.Popen(
            argv,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            env=environment,
            start_new_session=True,
            creationflags=0,
        ),
        None,
    )


def _kill_process_tree(
    process: subprocess.Popen[bytes],
    *,
    process_tree: _ProcessTree | None = None,
    platform: str = os.name,
) -> None:
    if process_tree is not None:
        process_tree.terminate()
    elif platform != "nt":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
    try:
        process.kill()
    except (OSError, ProcessLookupError):
        pass


@dataclass(frozen=True, slots=True)
class ProcessResult:
    returncode: int
    stdout: bytes
    stderr: bytes


class ProcessRunner(Protocol):
    def run(
        self,
        argv: tuple[str, ...],
        *,
        timeout: float,
        hostname: str | None,
        max_stdout_bytes: int,
        max_stderr_bytes: int,
    ) -> ProcessResult: ...


@dataclass(frozen=True, slots=True)
class SubprocessRunner:
    """Execute an argv directly while leaving authentication to ``gh``."""

    def run(
        self,
        argv: tuple[str, ...],
        *,
        timeout: float,
        hostname: str | None,
        max_stdout_bytes: int,
        max_stderr_bytes: int,
    ) -> ProcessResult:
        environment: dict[str, str] | None = None
        if hostname is not None:
            environment = os.environ.copy()
            environment["GH_HOST"] = hostname
        process, process_tree = _spawn_process(argv, environment=environment)
        deadline = time.monotonic() + timeout
        operation_failed = False
        try:
            if process.stdout is None or process.stderr is None:  # pragma: no cover
                _kill_process_tree(process, process_tree=process_tree)
                process.wait()
                raise OSError("GitHub CLI process pipes were not created")

            stdout = bytearray()
            stderr = bytearray()
            reader_errors: list[BaseException] = []
            kill_lock = threading.Lock()

            def kill() -> None:
                with kill_lock:
                    _kill_process_tree(process, process_tree=process_tree)

            def reap() -> None:
                try:
                    process.wait(timeout=_PROCESS_CLEANUP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    pass

            def join_readers(deadline: float) -> bool:
                for reader in readers:
                    reader.join(timeout=max(0.0, deadline - time.monotonic()))
                return not any(reader.is_alive() for reader in readers)

            def cleanup_after_failure() -> None:
                cleanup_deadline = time.monotonic() + _PROCESS_CLEANUP_TIMEOUT_SECONDS
                for cleanup in (
                    kill,
                    reap,
                    lambda: join_readers(cleanup_deadline),
                ):
                    try:
                        cleanup()
                    except BaseException:
                        # Cleanup must not replace the timeout or interruption
                        # that made the remote process outcome relevant.
                        pass

            def read_bounded(
                pipe: BinaryIO,
                buffer: bytearray,
                limit: int,
            ) -> None:
                try:
                    while True:
                        remaining = limit + 1 - len(buffer)
                        if remaining <= 0:
                            kill()
                            return
                        chunk = pipe.read(min(64 * 1024, remaining))
                        if not chunk:
                            return
                        buffer.extend(chunk)
                        if len(buffer) > limit:
                            kill()
                            return
                except BaseException as error:
                    reader_errors.append(error)
                    kill()
                finally:
                    pipe.close()

            readers = (
                threading.Thread(
                    target=read_bounded,
                    args=(process.stdout, stdout, max_stdout_bytes),
                    daemon=True,
                ),
                threading.Thread(
                    target=read_bounded,
                    args=(process.stderr, stderr, max_stderr_bytes),
                    daemon=True,
                ),
            )
            for reader in readers:
                reader.start()

            try:
                returncode = process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                cleanup_after_failure()
                raise
            except BaseException:
                cleanup_after_failure()
                raise
            try:
                readers_joined = join_readers(deadline)
            except BaseException:
                cleanup_after_failure()
                raise
            if not readers_joined:
                kill()
                reap()
                join_readers(time.monotonic() + _PROCESS_CLEANUP_TIMEOUT_SECONDS)
                raise subprocess.TimeoutExpired(cmd=argv, timeout=timeout)
            if reader_errors:
                raise OSError("failed while reading GitHub CLI output") from reader_errors[0]
            stderr_bytes = bytes(stderr)
            if process_tree is not None:
                launch_error = process_tree.launch_error(stderr_bytes)
                if launch_error is not None:
                    raise launch_error
            return ProcessResult(
                returncode=returncode,
                stdout=bytes(stdout),
                stderr=stderr_bytes,
            )
        except BaseException:
            operation_failed = True
            raise
        finally:
            if process_tree is not None:
                try:
                    process_tree.close()
                except BaseException:
                    # Teardown must not replace the timeout, interruption, or
                    # output failure that already made the outcome relevant.
                    if not operation_failed:
                        raise


def _error(message: str, *, code: str, **details: object) -> GhSlateError:
    return GhSlateError(message, code=code, details=details)


def _validate_hostname(hostname: str | None) -> str | None:
    if hostname is None:
        return None
    if (
        not isinstance(hostname, str)
        or not hostname
        or hostname.startswith("-")
        or any(character.isspace() or character in "/\\\0" for character in hostname)
    ):
        raise _error(
            "GitHub hostname must be a bare hostname",
            code="gh_hostname_invalid",
        )
    return hostname


def _validate_argument(value: object, *, subject: str) -> str:
    if not isinstance(value, str) or not value or "\0" in value:
        raise _error(
            f"{subject} must be non-empty text without NUL bytes",
            code="gh_argument_invalid",
            subject=subject,
        )
    return value


def _api_method(arguments: tuple[str, ...]) -> str:
    methods: list[str] = []
    endpoints = 0
    index = 1
    while index < len(arguments):
        argument = arguments[index]
        if argument in {"--method", "-X"}:
            if index + 1 >= len(arguments):
                raise _error(
                    "gh api method flag is missing its value",
                    code="gh_argument_invalid",
                )
            methods.append(arguments[index + 1])
            index += 2
            continue
        if argument.startswith("--method="):
            methods.append(argument.partition("=")[2])
            index += 1
            continue
        if argument.startswith("-X") and argument != "-X":
            methods.append(argument[2:])
            index += 1
            continue
        if argument == "--hostname":
            if index + 1 >= len(arguments):
                raise _error(
                    "gh api hostname flag is missing its value",
                    code="gh_argument_invalid",
                )
            _validate_hostname(arguments[index + 1])
            index += 2
            continue
        if argument.startswith("--hostname="):
            _validate_hostname(argument.partition("=")[2])
            index += 1
            continue
        if argument in {"--paginate", "--slurp"}:
            index += 1
            continue
        if argument.startswith("-"):
            raise _error(
                "gh api option is not allowed by the read-only adapter",
                code="gh_command_forbidden",
                option=argument.partition("=")[0],
            )
        endpoints += 1
        index += 1

    if endpoints != 1:
        raise _error(
            "gh api requires exactly one endpoint",
            code="gh_argument_invalid",
            endpoint_count=endpoints,
        )
    if len(methods) != 1:
        raise _error(
            "gh api must declare exactly one explicit GET method",
            code="gh_argument_invalid",
        )
    method = methods[0].upper()
    if method != "GET":
        raise _error(
            "the read-only GitHub adapter only permits GET requests",
            code="gh_api_method_forbidden",
            method=method,
        )
    return method


def _validate_read_only(arguments: tuple[str, ...]) -> None:
    if not arguments:
        raise _error("gh command must not be empty", code="gh_argument_invalid")

    if arguments == _VIEWER_QUERY:
        return

    if arguments[0] == "api":
        _api_method(arguments)
        return

    if len(arguments) >= 2 and arguments[:2] in {
        ("auth", "status"),
        ("pr", "view"),
        ("repo", "view"),
    }:
        if any(argument == "-w" or argument == "--web" or argument.startswith("--web=") for argument in arguments):
            raise _error(
                "browser-opening gh options are disabled",
                code="gh_command_forbidden",
            )
        exposes_token = arguments[:2] == ("auth", "status") and any(
            argument == "-t" or argument == "--show-token" or argument.startswith("--show-token=")
            for argument in arguments
        )
        if exposes_token:
            raise _error(
                "gh auth token output is disabled",
                code="gh_command_forbidden",
            )
        return

    raise _error(
        "gh command is not in the read-only allowlist",
        code="gh_command_forbidden",
        command=arguments[0],
    )


def _with_hostname(
    arguments: tuple[str, ...],
    hostname: str | None,
) -> tuple[str, ...]:
    validated = _validate_hostname(hostname)
    if validated is None:
        return arguments
    if arguments[0] == "api":
        return (arguments[0], "--hostname", validated, *arguments[1:])
    if arguments[:2] == ("auth", "status"):
        return (*arguments, "--hostname", validated)
    return arguments


def _qualify_repository(repository: str, hostname: str | None) -> str:
    value = _validate_argument(repository, subject="repository")
    if value.startswith("-"):
        raise _error(
            "repository must not start with a command-line option prefix",
            code="gh_argument_invalid",
            subject="repository",
        )
    parts = value.split("/")
    if len(parts) == 2:
        return value if hostname is None else f"{hostname}/{value}"
    if len(parts) == 3:
        if hostname is not None and parts[0] != hostname:
            raise _error(
                "repository hostname disagrees with the requested hostname",
                code="gh_hostname_mismatch",
            )
        return value
    raise _error(
        "repository must be OWNER/REPO or HOST/OWNER/REPO",
        code="gh_argument_invalid",
        subject="repository",
    )


def _actor(value: object) -> GitHubActor:
    if not isinstance(value, Mapping):
        raise _error(
            "GitHub user response must be an object",
            code="gh_response_invalid",
        )
    record = cast("Mapping[str, object]", value)
    login = record.get("login")
    if not isinstance(login, str) or not login:
        raise _error(
            "GitHub user response is missing login",
            code="gh_response_invalid",
        )
    identifier = record.get("id")
    if isinstance(identifier, Decimal):
        if not identifier.is_finite() or identifier != identifier.to_integral_value():
            identifier = None
        else:
            identifier = int(identifier)
    if isinstance(identifier, bool) or not isinstance(identifier, int):
        raise _error(
            "GitHub user response has an invalid id",
            code="gh_response_invalid",
        )
    try:
        return GitHubActor(id=identifier, login=login)
    except ValueError:
        raise _error(
            "GitHub user response has an invalid id",
            code="gh_response_invalid",
        ) from None


@dataclass(frozen=True, slots=True)
class GhProcess:
    runner: ProcessRunner = field(default_factory=SubprocessRunner)
    executable: str = "gh"
    limits: GhProcessLimits = DEFAULT_GH_PROCESS_LIMITS

    def __post_init__(self) -> None:
        _validate_argument(self.executable, subject="gh executable")

    def _invoke(
        self,
        arguments: tuple[str, ...],
        *,
        hostname: str | None,
    ) -> tuple[bytes, str]:
        argv = (self.executable, *arguments)
        try:
            completed = self.runner.run(
                argv,
                timeout=self.limits.timeout_seconds,
                hostname=hostname,
                max_stdout_bytes=self.limits.max_stdout_bytes,
                max_stderr_bytes=self.limits.max_stderr_bytes,
            )
        except subprocess.TimeoutExpired:
            raise _error(
                "GitHub CLI command timed out",
                code="gh_timeout",
                timeout_seconds=self.limits.timeout_seconds,
            ) from None
        except FileNotFoundError:
            raise _error(
                "GitHub CLI executable was not found",
                code="gh_not_found",
                executable=self.executable,
            ) from None
        except OSError as error:
            raise _error(
                "GitHub CLI process could not be started",
                code="gh_process_error",
                error_type=type(error).__name__,
            ) from None

        if (
            isinstance(completed.returncode, bool)
            or not isinstance(completed.returncode, int)
            or not isinstance(completed.stdout, bytes)
            or not isinstance(completed.stderr, bytes)
        ):
            raise _error(
                "GitHub CLI runner returned an invalid result",
                code="gh_runner_protocol",
            )
        if len(completed.stdout) > self.limits.max_stdout_bytes:
            raise _error(
                "GitHub CLI stdout exceeds the configured byte limit",
                code="gh_output_limit",
                stream="stdout",
                actual_bytes=len(completed.stdout),
                max_bytes=self.limits.max_stdout_bytes,
            )
        if len(completed.stderr) > self.limits.max_stderr_bytes:
            raise _error(
                "GitHub CLI stderr exceeds the configured byte limit",
                code="gh_output_limit",
                stream="stderr",
                actual_bytes=len(completed.stderr),
                max_bytes=self.limits.max_stderr_bytes,
            )
        try:
            stderr = completed.stderr.decode("utf-8", errors="strict")
            completed.stdout.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            stream = "stderr" if error.object is completed.stderr else "stdout"
            raise _error(
                "GitHub CLI output is not valid UTF-8",
                code="gh_output_invalid",
                stream=stream,
            ) from None

        if completed.returncode != 0:
            rendered_stderr = stderr.strip()
            stderr_truncated = len(rendered_stderr) > 4096
            raise _error(
                "GitHub CLI command failed",
                code="gh_command_failed",
                returncode=completed.returncode,
                stderr=rendered_stderr[:4096],
                stderr_truncated=stderr_truncated,
            )
        return completed.stdout, stderr

    def run_json(
        self,
        arguments: tuple[str, ...],
        *,
        hostname: str | None = None,
    ) -> JsonValue:
        normalized = tuple(_validate_argument(argument, subject="gh argument") for argument in arguments)
        _validate_read_only(normalized)
        normalized = _with_hostname(normalized, hostname)
        stdout, _stderr = self._invoke(normalized, hostname=hostname)
        try:
            return strict_loads(
                stdout,
                limits=JsonLimits(
                    max_input_bytes=self.limits.max_stdout_bytes,
                    max_depth=64,
                    max_nodes=1_000_000,
                    max_string_bytes=self.limits.max_stdout_bytes,
                    max_number_chars=1024,
                    max_key_bytes=64 * 1024,
                ),
            )
        except CodecError:
            raise _error(
                "GitHub CLI returned invalid JSON",
                code="gh_json_invalid",
            ) from None

    def api_get(
        self,
        endpoint: str,
        *,
        hostname: str | None = None,
        paginate: bool = False,
    ) -> JsonValue:
        value = _validate_argument(endpoint, subject="GitHub API endpoint")
        if value.startswith("-"):
            raise _error(
                "GitHub API endpoint must not start with an option prefix",
                code="gh_argument_invalid",
                subject="GitHub API endpoint",
            )
        if not isinstance(paginate, bool):
            raise _error(
                "paginate must be a boolean",
                code="gh_argument_invalid",
                subject="paginate",
            )
        pagination = ("--paginate", "--slurp") if paginate else ()
        return self.run_json(
            ("api", "--method", "GET", *pagination, value),
            hostname=hostname,
        )

    def current_actor(self, hostname: str | None = None) -> GitHubActor:
        response = self.run_json(_VIEWER_QUERY, hostname=hostname)
        if isinstance(response, Mapping) and not response.get("errors"):
            data = response.get("data")
            if isinstance(data, Mapping):
                return _actor(data.get("viewer"))
        raise _error("GitHub viewer query failed", code="gh_response_invalid")

    def resolve_actor(
        self,
        login: str,
        hostname: str | None = None,
    ) -> GitHubActor:
        value = _validate_argument(login, subject="controller login")
        return _actor(
            self.api_get(
                f"users/{quote(value, safe='')}",
                hostname=hostname,
            )
        )

    def repo_view(self, hostname: str | None = None) -> JsonValue:
        return self.run_json(
            (
                "repo",
                "view",
                "--json",
                "nameWithOwner,url,isPrivate",
            ),
            hostname=hostname,
        )

    def pr_view(
        self,
        repository: str | None = None,
        hostname: str | None = None,
    ) -> JsonValue:
        repository_arguments: tuple[str, ...] = ()
        if repository is not None:
            repository_arguments = (
                "--repo",
                _qualify_repository(repository, _validate_hostname(hostname)),
            )
        return self.run_json(
            (
                "pr",
                "view",
                *repository_arguments,
                "--json",
                "number,url,headRefName,headRefOid,baseRefName,baseRefOid,state",
            ),
            hostname=hostname,
        )

    def auth_status(self, hostname: str | None = None) -> None:
        arguments = tuple(
            _validate_argument(argument, subject="gh argument") for argument in ("auth", "status", "--active")
        )
        normalized = _with_hostname(arguments, hostname)
        _validate_read_only(normalized)
        self._invoke(normalized, hostname=hostname)

    def version(self) -> str:
        stdout, _stderr = self._invoke(("version",), hostname=None)
        try:
            value = stdout.decode("utf-8", errors="strict").strip()
        except UnicodeDecodeError:
            raise _error(
                "GitHub CLI output is not valid UTF-8",
                code="gh_output_invalid",
                stream="stdout",
            ) from None
        if not value:
            raise _error(
                "GitHub CLI returned an empty version",
                code="gh_output_invalid",
                stream="stdout",
            )
        return value


__all__ = [
    "DEFAULT_GH_PROCESS_LIMITS",
    "GhProcess",
    "GhProcessLimits",
    "ProcessResult",
    "ProcessRunner",
    "SubprocessRunner",
]
