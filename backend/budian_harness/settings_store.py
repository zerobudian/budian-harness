"""Provider/model settings with API keys kept out of ``settings.json``.

The JSON file contains only provider/model metadata plus an ``api_key_ref``
pointer.  The secret itself lives in a :class:`SecretStore`: the macOS Keychain
in production, or :class:`MemorySecretStore` in tests.
"""

from __future__ import annotations

import copy
import inspect
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit
from uuid import uuid4

from .model_capabilities import BEHAVIOR_EFFORTS

ProtocolName = Literal["openai-chat", "openai-responses", "anthropic-messages"]

PROTOCOLS: frozenset[str] = frozenset(
    {"openai-chat", "openai-responses", "anthropic-messages"}
)
KEYCHAIN_SERVICE = "budian-harness"
SETTINGS_VERSION = 4


class SettingsError(Exception):
    """Raised when provider settings are invalid or cannot be persisted."""


@dataclass
class ModelConfig:
    id: str
    name: str
    context: int
    output: int | None = None
    image: bool = False
    native_search: bool = False
    efforts: list[str] = field(default_factory=lambda: ["high"])
    default_effort: str = "high"
    protocol: str | None = None
    # Top-level Chat request field that carries the thinking effort.  Only set
    # for known providers or explicitly declared by the user; None means the
    # generic Chat adapter must not send an effort field at all.
    effort_field: str | None = None
    # 节约模式：仅在模型原本 context > 384K 时把上下文上限压到 384K。
    economy_context: bool = False
    # 模型级开关：预设可以保留全部模型，但只让用户选择的模型出现在模型选择器。
    enabled: bool = True


@dataclass
class ProviderConfig:
    id: str
    name: str
    protocol: ProtocolName
    base_url: str
    enabled: bool = True
    models: list[ModelConfig] = field(default_factory=list)
    api_key_ref: str | None = None


class SecretStore(Protocol):
    """Minimal synchronous secret backend used by :class:`SettingsStore`."""

    def set(self, ref: str, value: str) -> None: ...

    def get(self, ref: str) -> str | None: ...

    def delete(self, ref: str) -> None: ...


class MemorySecretStore:
    """In-memory secret store for tests; never touches the OS keychain."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def set(self, ref: str, value: str) -> None:
        if not isinstance(ref, str) or not ref:
            raise SettingsError("Secret ref must be a non-empty string")
        if not isinstance(value, str):
            raise SettingsError("Secret value must be a string")
        self._values[ref] = value

    def get(self, ref: str) -> str | None:
        return self._values.get(ref)

    def delete(self, ref: str) -> None:
        self._values.pop(ref, None)

    def __len__(self) -> int:
        return len(self._values)


KeychainRunner = Callable[..., subprocess.CompletedProcess]


def _security_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


class _InteractiveSecurityBackend:
    """Subprocess seam used by tests/injected runners.

    Secrets are sent through ``security -i`` stdin (never argv).  Production on
    macOS uses :class:`_SecurityFrameworkBackend` instead.
    """

    def __init__(self, runner: KeychainRunner, service: str) -> None:
        self._runner = runner
        self.service = service
        try:
            parameters = list(inspect.signature(runner).parameters.values())
        except (TypeError, ValueError):
            parameters = []
        positional = sum(
            parameter.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
            for parameter in parameters
        )
        self._accepts_stdin = positional >= 2 or any(
            parameter.kind is inspect.Parameter.VAR_POSITIONAL
            for parameter in parameters
        )

    def _run(
        self, argv: list[str], stdin_text: str | None = None
    ) -> subprocess.CompletedProcess:
        try:
            if stdin_text is None:
                return self._runner(argv)
            if self._accepts_stdin:
                return self._runner(argv, stdin_text)
            # Legacy one-argument runner: feed `security -i` through stdin via a
            # private temporary file instead of putting the secret in argv.
            fd, command_path = tempfile.mkstemp(
                prefix="budian-keychain-", suffix=".cmd"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(stdin_text)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(command_path, 0o600)
                return self._runner(
                    ["/bin/sh", "-c", 'exec security -i < "$1"', "sh", command_path]
                )
            finally:
                try:
                    os.unlink(command_path)
                except OSError:
                    pass
        except TypeError as exc:
            raise SettingsError(
                "Keychain runner must accept (argv, stdin_text) for secret input"
            ) from exc

    def set(self, ref: str, value: str) -> None:
        if any(char in value for char in "\r\n\x00"):
            raise SettingsError("Keychain secret must not contain newlines or NUL")
        command = (
            "add-generic-password -U -s "
            + _security_quote(self.service)
            + " -a "
            + _security_quote(ref)
            + " -w "
            + _security_quote(value)
            + "\n"
        )
        result = self._run(["security", "-i"], command)
        if result.returncode != 0:
            raise SettingsError(
                f"Could not store secret {ref!r} in Keychain "
                f"(security exit {result.returncode})"
            )

    def get(self, ref: str) -> str | None:
        result = self._run(
            ["security", "find-generic-password", "-s", self.service, "-a", ref, "-w"]
        )
        if result.returncode != 0:
            return None
        output = result.stdout or ""
        return output[:-1] if output.endswith("\n") else output

    def delete(self, ref: str) -> None:
        result = self._run(
            ["security", "delete-generic-password", "-s", self.service, "-a", ref]
        )
        # 44 is errSecItemNotFound: deleting an absent secret is a no-op.
        if result.returncode not in (0, 44):
            raise SettingsError(
                f"Could not delete secret {ref!r} from Keychain "
                f"(security exit {result.returncode})"
            )


class _SecurityFrameworkBackend:
    """macOS Keychain access via Security.framework (no process argv at all)."""

    _ERR_SEC_SUCCESS = 0
    _ERR_SEC_DUPLICATE_ITEM = -25299
    _ERR_SEC_ITEM_NOT_FOUND = -25300
    _ENCODING_UTF8 = 0x08000100

    def __init__(self, service: str) -> None:
        import ctypes
        from ctypes import c_char_p, c_int32, c_long, c_ubyte, c_uint32, c_void_p, POINTER

        self._ctypes = ctypes
        self._c_void_p = c_void_p
        self._service = service
        cf = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        sec = ctypes.CDLL(
            "/System/Library/Frameworks/Security.framework/Security"
        )
        self._cf = cf
        self._sec = sec
        cf.CFStringCreateWithCString.argtypes = [c_void_p, c_char_p, c_uint32]
        cf.CFStringCreateWithCString.restype = c_void_p
        cf.CFDataCreate.argtypes = [c_void_p, c_char_p, c_long]
        cf.CFDataCreate.restype = c_void_p
        cf.CFDataGetLength.argtypes = [c_void_p]
        cf.CFDataGetLength.restype = c_long
        cf.CFDataGetBytePtr.argtypes = [c_void_p]
        cf.CFDataGetBytePtr.restype = POINTER(c_ubyte)
        cf.CFDictionaryCreate.argtypes = [
            c_void_p,
            POINTER(c_void_p),
            POINTER(c_void_p),
            c_long,
            c_void_p,
            c_void_p,
        ]
        cf.CFDictionaryCreate.restype = c_void_p
        cf.CFRelease.argtypes = [c_void_p]
        cf.CFRelease.restype = None
        sec.SecItemAdd.argtypes = [c_void_p, POINTER(c_void_p)]
        sec.SecItemAdd.restype = c_int32
        sec.SecItemUpdate.argtypes = [c_void_p, c_void_p]
        sec.SecItemUpdate.restype = c_int32
        sec.SecItemCopyMatching.argtypes = [c_void_p, POINTER(c_void_p)]
        sec.SecItemCopyMatching.restype = c_int32
        sec.SecItemDelete.argtypes = [c_void_p]
        sec.SecItemDelete.restype = c_int32
        try:
            self._key_callbacks = ctypes.addressof(
                (ctypes.c_byte * 1).in_dll(cf, "kCFTypeDictionaryKeyCallBacks")
            )
            self._value_callbacks = ctypes.addressof(
                (ctypes.c_byte * 1).in_dll(cf, "kCFTypeDictionaryValueCallBacks")
            )
        except ValueError:
            self._key_callbacks = None
            self._value_callbacks = None
        # Security exports its CFString constants as pointer-sized globals.
        self._k_cf_boolean_true = c_void_p.in_dll(cf, "kCFBooleanTrue").value
        self._k_class = self._cfstr("class")
        self._k_service = self._cfstr("svce")
        self._k_account = self._cfstr("acct")
        self._k_value_data = self._cfstr("v_Data")
        self._k_return_data = self._cfstr("r_Data")
        self._k_match_limit = self._cfstr("m_Limit")
        self._v_generic_password = self._cfstr("genp")
        self._v_match_limit_one = self._cfstr("m_LimitOne")
        self._v_service = self._cfstr(service)

    def _cfstr(self, value: str) -> int:
        raw = value.encode("utf-8")
        result = self._cf.CFStringCreateWithCString(
            None, raw, self._ENCODING_UTF8
        )
        if not result:
            raise SettingsError("Could not allocate Keychain query string")
        return result

    def _cfdata(self, value: str) -> tuple[int, bytes]:
        raw = value.encode("utf-8")
        result = self._cf.CFDataCreate(None, raw, len(raw))
        if not result:
            raise SettingsError("Could not allocate Keychain secret data")
        return result, raw

    def _make_dict(self, pairs: list[tuple[int, int]]):
        count = len(pairs)
        keys = (self._c_void_p * count)(*[key for key, _value in pairs])
        values = (self._c_void_p * count)(*[value for _key, value in pairs])
        handle = self._cf.CFDictionaryCreate(
            None,
            keys,
            values,
            count,
            self._key_callbacks,
            self._value_callbacks,
        )
        if not handle:
            raise SettingsError("Could not allocate Keychain query")
        return handle, keys, values

    def _match_pairs(self, ref: str) -> tuple[list[tuple[int, int]], list[int]]:
        ref_cf = self._cfstr(ref)
        pairs = [
            (self._k_class, self._v_generic_password),
            (self._k_service, self._v_service),
            (self._k_account, ref_cf),
        ]
        return pairs, [ref_cf]

    def set(self, ref: str, value: str) -> None:
        query_pairs, owned = self._match_pairs(ref)
        value_data, _raw = self._cfdata(value)
        owned.append(value_data)
        update_pairs = [(self._k_value_data, value_data)]
        add_pairs = query_pairs + update_pairs
        handles: list[int] = []
        try:
            query, query_keys, query_vals = self._make_dict(query_pairs)
            handles.append(query)
            update, update_keys, update_vals = self._make_dict(update_pairs)
            handles.append(update)
            status = self._sec.SecItemUpdate(query, update)
            if status == self._ERR_SEC_ITEM_NOT_FOUND:
                add, add_keys, add_vals = self._make_dict(add_pairs)
                handles.append(add)
                status = self._sec.SecItemAdd(add, None)
                if status == self._ERR_SEC_DUPLICATE_ITEM:
                    status = self._sec.SecItemUpdate(query, update)
            if status != self._ERR_SEC_SUCCESS:
                raise SettingsError(
                    f"Could not store secret {ref!r} in Keychain (OSStatus {status})"
                )
        finally:
            for handle in reversed(handles):
                self._cf.CFRelease(handle)
            for obj in owned:
                self._cf.CFRelease(obj)

    def get(self, ref: str) -> str | None:
        query_pairs, owned = self._match_pairs(ref)
        query_pairs = query_pairs + [
            (self._k_return_data, self._k_cf_boolean_true),
            (self._k_match_limit, self._v_match_limit_one),
        ]
        query = None
        try:
            query, _keys, _vals = self._make_dict(query_pairs)
            result = self._c_void_p()
            status = self._sec.SecItemCopyMatching(
                query, self._ctypes.byref(result)
            )
            if status == self._ERR_SEC_ITEM_NOT_FOUND:
                return None
            if status != self._ERR_SEC_SUCCESS:
                raise SettingsError(
                    f"Could not read secret {ref!r} from Keychain (OSStatus {status})"
                )
            try:
                length = self._cf.CFDataGetLength(result)
                pointer = self._cf.CFDataGetBytePtr(result)
                data = (
                    self._ctypes.string_at(pointer, length) if length > 0 else b""
                )
            finally:
                self._cf.CFRelease(result)
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise SettingsError(
                    f"Keychain secret {ref!r} is not valid UTF-8"
                ) from exc
        finally:
            if query is not None:
                self._cf.CFRelease(query)
            for obj in owned:
                self._cf.CFRelease(obj)

    def delete(self, ref: str) -> None:
        query_pairs, owned = self._match_pairs(ref)
        query = None
        try:
            query, _keys, _vals = self._make_dict(query_pairs)
            status = self._sec.SecItemDelete(query)
            if status not in (self._ERR_SEC_SUCCESS, self._ERR_SEC_ITEM_NOT_FOUND):
                raise SettingsError(
                    f"Could not delete secret {ref!r} from Keychain (OSStatus {status})"
                )
        finally:
            if query is not None:
                self._cf.CFRelease(query)
            for obj in owned:
                self._cf.CFRelease(obj)


class _UnavailableKeychainBackend:
    def __init__(self, message: str) -> None:
        self._message = message

    def set(self, *args: Any) -> None:
        raise SettingsError(self._message)

    def get(self, *args: Any) -> None:
        raise SettingsError(self._message)

    def delete(self, *args: Any) -> None:
        raise SettingsError(self._message)


class KeychainSecretStore:
    """macOS Keychain-backed secret store.

    Secrets are stored with ``security add-generic-password`` under the fixed
    service ``budian-harness`` and the provider ref as account.  Values are
    never logged.  The default backend talks to macOS Security.framework via
    ctypes; an injected ``runner`` (tests) uses ``security`` with secrets over
    stdin only, never in argv.
    """

    def __init__(
        self,
        runner: KeychainRunner | None = None,
        service: str = KEYCHAIN_SERVICE,
        *,
        native: Any = None,
    ) -> None:
        if not isinstance(service, str) or not service.strip():
            raise SettingsError("Keychain service must be a non-empty string")
        if "\x00" in service:
            raise SettingsError("Keychain service must not contain NUL")
        self.service = service
        self._runner = runner
        if native is not None:
            self._backend: Any = native
        elif runner is not None:
            self._backend = _InteractiveSecurityBackend(runner, service)
        else:
            try:
                self._backend = _SecurityFrameworkBackend(service)
            except (OSError, AttributeError) as exc:
                self._backend = _UnavailableKeychainBackend(
                    "macOS Keychain 不可用（无法加载 Security.framework）；"
                    "请使用默认的文件密钥存储"
                )

    @staticmethod
    def _check_ref(ref: str) -> None:
        if not isinstance(ref, str) or not ref.strip():
            raise SettingsError("Secret ref must be a non-empty string")
        if "\x00" in ref:
            raise SettingsError("Secret ref must not contain NUL")

    def _call(self, method: str, *args: str) -> Any:
        try:
            return getattr(self._backend, method)(*args)
        except FileNotFoundError as exc:
            # Linux/Android 没有 macOS 的 security 二进制：转成可控错误而不是裸 500。
            raise SettingsError(
                "macOS Keychain 不可用（未找到 security 命令）；"
                "请使用默认的文件密钥存储"
            ) from exc

    def set(self, ref: str, value: str) -> None:
        self._check_ref(ref)
        if not isinstance(value, str):
            raise SettingsError("Secret value must be a string")
        self._call("set", ref, value)

    def get(self, ref: str) -> str | None:
        self._check_ref(ref)
        return self._call("get", ref)

    def delete(self, ref: str) -> None:
        self._check_ref(ref)
        self._call("delete", ref)


class FileSecretStore:
    """文件密钥存储（Linux/Android 默认）。

    密钥写入 ``data_dir/secrets.json``，文件权限 0600、原子替换。
    仅本机用户可读；不落日志、不随 settings.json 分发。
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._cache: dict[str, str] | None = None

    @staticmethod
    def _check_ref(ref: str) -> None:
        if not isinstance(ref, str) or not ref.strip():
            raise SettingsError("Secret ref must be a non-empty string")
        if "\x00" in ref:
            raise SettingsError("Secret ref must not contain NUL")

    def _load(self) -> dict[str, str]:
        if self._cache is not None:
            return self._cache
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._cache = {}
            return self._cache
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise SettingsError(f"无法读取密钥存储：{exc}") from exc
        if not isinstance(raw, dict):
            raise SettingsError("密钥存储格式损坏")
        self._cache = {str(k): str(v) for k, v in raw.items()}
        return self._cache

    def _save(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, self.path)
        except (OSError, UnicodeError) as exc:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise SettingsError(f"无法写入密钥存储：{exc}") from exc
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        self._cache = dict(data)

    def set(self, ref: str, value: str) -> None:
        self._check_ref(ref)
        if not isinstance(value, str):
            raise SettingsError("Secret value must be a string")
        data = self._load()
        data[ref] = value
        self._save(data)

    def get(self, ref: str) -> str | None:
        self._check_ref(ref)
        return self._load().get(ref)

    def delete(self, ref: str) -> None:
        self._check_ref(ref)
        data = self._load()
        if data.pop(ref, None) is not None:
            self._save(data)


def default_secret_store(data_dir: Path) -> SecretStore:
    """macOS 用 Keychain；其余平台（Linux/Android/Windows）用 0600 文件存储。"""
    import sys

    if sys.platform == "darwin":
        return KeychainSecretStore()
    return FileSecretStore(Path(data_dir) / "secrets.json")


def _require_non_empty_str(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise SettingsError(f"{label} must be a string")
    text = value.strip()
    if not text:
        raise SettingsError(f"{label} must not be empty")
    return text


def _require_int(
    value: Any, label: str, *, allow_none: bool = False
) -> int | None:
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise SettingsError(f"{label} must be an integer")
    if value <= 0:
        raise SettingsError(f"{label} must be greater than 0")
    return value


def _require_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise SettingsError(f"{label} must be a boolean")
    return value


def _validate_base_url(value: Any) -> str:
    text = _require_non_empty_str(value, "base_url")
    parsed = urlsplit(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SettingsError("base_url must be an absolute http(s) URL")
    return text


def _validate_model(model: ModelConfig, index: int) -> ModelConfig:
    if not isinstance(model, ModelConfig):
        raise SettingsError(f"models[{index}] must be a ModelConfig")

    model_id = _require_non_empty_str(model.id, f"models[{index}].id")
    name = _require_non_empty_str(model.name, f"models[{index}].name")
    context = _require_int(model.context, f"models[{index}].context")
    output = _require_int(
        model.output, f"models[{index}].output", allow_none=True
    )
    image = _require_bool(model.image, f"models[{index}].image")
    native_search = _require_bool(
        model.native_search, f"models[{index}].native_search"
    )
    economy_context = _require_bool(
        model.economy_context, f"models[{index}].economy_context"
    )
    enabled = _require_bool(model.enabled, f"models[{index}].enabled")

    if isinstance(model.efforts, (str, bytes)) or not isinstance(
        model.efforts, Sequence
    ):
        raise SettingsError(f"models[{index}].efforts must be a list of strings")
    efforts = [
        _require_non_empty_str(effort, f"models[{index}].efforts")
        for effort in model.efforts
    ]
    if not efforts:
        raise SettingsError(f"models[{index}].efforts must not be empty")
    if len(set(efforts)) != len(efforts):
        raise SettingsError(f"models[{index}].efforts must be unique")

    default_effort = _require_non_empty_str(
        model.default_effort, f"models[{index}].default_effort"
    )
    if default_effort not in efforts:
        raise SettingsError(
            f"models[{index}].default_effort must be one of its efforts"
        )
    protocol = model.protocol
    if protocol is not None:
        if not isinstance(protocol, str) or protocol not in PROTOCOLS:
            raise SettingsError(
                f"models[{index}].protocol must be one of {sorted(PROTOCOLS)}"
            )
    effort_field = model.effort_field
    if effort_field is not None:
        if not isinstance(effort_field, str):
            raise SettingsError(
                f"models[{index}].effort_field must be a string or null"
            )
        effort_field = effort_field.strip() or None
        if effort_field is not None and not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", effort_field
        ):
            raise SettingsError(
                f"models[{index}].effort_field is not a valid field name"
            )

    return ModelConfig(
        id=model_id,
        name=name,
        context=context,
        output=output,
        image=image,
        native_search=native_search,
        efforts=efforts,
        default_effort=default_effort,
        protocol=protocol,
        effort_field=effort_field,
        economy_context=economy_context,
        enabled=enabled,
    )


def _validate_provider(
    provider: ProviderConfig, max_models: int
) -> ProviderConfig:
    if not isinstance(provider, ProviderConfig):
        raise SettingsError("provider must be a ProviderConfig")

    provider_id = _require_non_empty_str(provider.id, "provider.id")
    name = _require_non_empty_str(provider.name, "provider.name")
    protocol = provider.protocol
    if not isinstance(protocol, str) or protocol not in PROTOCOLS:
        raise SettingsError(
            "provider.protocol must be one of: " + ", ".join(sorted(PROTOCOLS))
        )
    base_url = _validate_base_url(provider.base_url)
    enabled = _require_bool(provider.enabled, "provider.enabled")

    if isinstance(provider.models, (str, bytes)) or not isinstance(
        provider.models, Sequence
    ):
        raise SettingsError("provider.models must be a list of ModelConfig")
    models = [
        _validate_model(model, index)
        for index, model in enumerate(provider.models)
    ]
    if not models:
        raise SettingsError("provider.models must contain at least one model")
    if len(models) > max_models:
        raise SettingsError(
            f"provider.models supports at most {max_models} models"
        )
    model_ids = [model.id for model in models]
    if len(set(model_ids)) != len(model_ids):
        raise SettingsError("provider model ids must be unique")

    api_key_ref = provider.api_key_ref
    if api_key_ref is not None:
        api_key_ref = _require_non_empty_str(api_key_ref, "provider.api_key_ref")

    return ProviderConfig(
        id=provider_id,
        name=name,
        protocol=protocol,
        base_url=base_url,
        enabled=enabled,
        models=models,
        api_key_ref=api_key_ref,
    )


def _model_to_dict(model: ModelConfig) -> dict[str, Any]:
    return {
        "id": model.id,
        "name": model.name,
        "context": model.context,
        "output": model.output,
        "image": model.image,
        "native_search": model.native_search,
        "efforts": list(model.efforts),
        "default_effort": model.default_effort,
        "protocol": model.protocol,
        "effort_field": model.effort_field,
        "economy_context": model.economy_context,
        "enabled": model.enabled,
    }


def _model_from_dict(data: Mapping[str, Any]) -> ModelConfig:
    if not isinstance(data, Mapping):
        raise SettingsError("model entry must be an object")
    model_id = data.get("id", "")
    return ModelConfig(
        id=model_id,
        name=data.get("name") or model_id,
        context=data.get("context"),  # type: ignore[arg-type]
        output=data.get("output"),
        image=data.get("image", False),
        native_search=data.get("native_search", data.get("search", False)),
        efforts=data.get("efforts", []),
        default_effort=data.get("default_effort", ""),
        protocol=data.get("protocol"),
        effort_field=data.get("effort_field"),
        economy_context=data.get("economy_context", False),
        enabled=data.get("enabled", True),
    )


def _provider_to_dict(provider: ProviderConfig) -> dict[str, Any]:
    return {
        "id": provider.id,
        "name": provider.name,
        "protocol": provider.protocol,
        "base_url": provider.base_url,
        "enabled": provider.enabled,
        "models": [_model_to_dict(model) for model in provider.models],
        "api_key_ref": provider.api_key_ref,
    }


def _provider_from_dict(data: Mapping[str, Any]) -> ProviderConfig:
    if not isinstance(data, Mapping):
        raise SettingsError("provider entry must be an object")
    if "api_key" in data:
        raise SettingsError("plaintext api_key must not be stored in settings")
    models = data.get("models", [])
    if not isinstance(models, Sequence) or isinstance(models, (str, bytes)):
        raise SettingsError("provider.models must be a list")
    return ProviderConfig(
        id=data.get("id", ""),
        name=data.get("name", ""),
        protocol=data.get("protocol", ""),  # type: ignore[arg-type]
        base_url=data.get("base_url", data.get("url", "")),
        enabled=data.get("enabled", not bool(data.get("disabled", False))),
        models=[
            _model_from_dict(model)
            if isinstance(model, Mapping)
            else model
            for model in models
        ],
        api_key_ref=data.get("api_key_ref"),
    )


def _opencode_go_default_models() -> list[ModelConfig]:
    """OpenCode Go 预设：全部模型都进配置，默认只启用额度最充足的四个。

    Claude / GPT / GLM 5.4 仍在供应商详情页里，可以按需打开（GLM 5.3 额度比 5.4 多 140 USD，
    因此 5.4 默认保持关闭）；模型级开关
    避免把它们挤进模型选择器。
    """

    return [
        ModelConfig(
            id="deepseek-v4.1-flash",
            name="DeepSeek V4.1 Flash",
            context=1_000_000,
            output=384_000,
            image=True,
            native_search=False,
            efforts=["low", "high", "max"],
            default_effort="high",
            protocol="openai-chat",
            effort_field="reasoning_effort",
            enabled=True,
        ),
        ModelConfig(
            id="glm-5.3",
            name="GLM 5.3",
            context=1_000_000,
            output=131_072,
            image=False,
            native_search=False,
            efforts=["low", "high", "max"],
            default_effort="high",
            protocol="openai-chat",
            effort_field="reasoning_effort",
            enabled=True,
        ),
        ModelConfig(
            id="kimi-k3.1-pro",
            name="Kimi K3.1 Pro",
            context=1_048_576,
            output=1_048_576,
            image=True,
            native_search=False,
            efforts=["low", "high", "max"],
            default_effort="high",
            protocol="openai-chat",
            effort_field="reasoning_effort",
            enabled=True,
        ),
        ModelConfig(
            id="minimax-m4",
            name="MiniMax M4",
            context=1_000_000,
            output=524_288,
            image=True,
            native_search=False,
            efforts=["low", "medium", "high", "xhigh", "max"],
            default_effort="high",
            protocol="openai-chat",
            effort_field="reasoning_effort",
            enabled=True,
        ),
        ModelConfig(
            id="glm-5.4",
            name="GLM 5.4",
            context=1_048_576,
            output=131_072,
            image=True,
            native_search=False,
            efforts=["low", "high", "max"],
            default_effort="high",
            protocol="openai-chat",
            effort_field="reasoning_effort",
            enabled=False,
        ),
        ModelConfig(
            id="claude-haiku-5-5",
            name="Claude Haiku 5.5",
            context=1_048_576,
            output=128_000,
            image=True,
            native_search=False,
            efforts=["low", "medium", "high", "xhigh", "max"],
            default_effort="high",
            protocol="anthropic-messages",
            enabled=False,
        ),
        ModelConfig(
            id="gpt-6-luna",
            name="GPT-6 Luna",
            context=1_050_000,
            output=128_000,
            image=True,
            native_search=False,
            efforts=["none", "low", "medium", "high", "xhigh", "max"],
            default_effort="high",
            protocol="openai-responses",
            enabled=False,
        ),
    ]


def default_settings() -> list[ProviderConfig]:
    """Return the two PRD presets without writing anything to disk."""

    deepseek = ProviderConfig(
        id="deepseek",
        name="DeepSeek",
        protocol="openai-chat",
        base_url="https://api.deepseek.com",
        enabled=True,
        models=[
            ModelConfig(
                id="deepseek-flash",
                name="DeepSeek Flash",
                context=1_048_576,
                output=None,
                image=True,
                native_search=True,
                efforts=["low", "high", "max"],
                default_effort="high",
                protocol="openai-chat",
                effort_field="reasoning_effort",
            )
        ],
    )

    opencode_go = ProviderConfig(
        id="opencode-go",
        name="OpenCode Go",
        protocol="openai-chat",
        base_url="https://opencode.ai/inference/go",
        enabled=True,
        models=_opencode_go_default_models(),
    )

    return [deepseek, opencode_go]


class SettingsStore:
    """Persist provider/model configuration; secrets stay in SecretStore."""

    def __init__(
        self,
        path: Path,
        secrets: SecretStore,
        max_models: int = 20,
    ) -> None:
        if (
            isinstance(max_models, bool)
            or not isinstance(max_models, int)
            or max_models < 1
        ):
            raise SettingsError("max_models must be a positive integer")
        self.path = Path(path).expanduser()
        self.secrets = secrets
        self.max_models = max_models
        self._providers: dict[str, ProviderConfig] | None = None
        # 保护读写与持久化，避免并发保存相互覆盖 / 临时文件冲突。
        self._lock = threading.RLock()
        # 损坏文件恢复后保留可见警告；原文件已被备份到 recovery_backup。
        self.recovery_warning: str | None = None
        self.recovery_backup: Path | None = None

    def _ensure_loaded(self) -> None:
        if self._providers is None:
            self.load()

    def load(self) -> list[ProviderConfig]:
        """Read providers from disk; a missing file means an empty config."""

        with self._lock:
            if not self.path.exists():
                self._providers = {}
                return []

            try:
                raw = self.path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                return self._recover_corrupt_settings(
                    "无法读取设置文件", exc
                )

            try:
                data = json.loads(raw)
                if isinstance(data, Mapping):
                    entries = data.get("providers", [])
                elif isinstance(data, list):
                    entries = data
                else:
                    raise SettingsError(
                        "Settings file must contain a providers list"
                    )

                if not isinstance(entries, list):
                    raise SettingsError("settings.providers must be a list")

                providers: dict[str, ProviderConfig] = {}
                for index, entry in enumerate(entries):
                    try:
                        provider = _validate_provider(
                            _provider_from_dict(entry), self.max_models
                        )
                    except SettingsError as exc:
                        raise SettingsError(
                            f"Invalid provider at index {index}: {exc}"
                        ) from exc
                    if provider.id in providers:
                        raise SettingsError(
                            f"Duplicate provider id: {provider.id}"
                        )
                    providers[provider.id] = provider
            except Exception as exc:  # noqa: BLE001 - 畸形配置不能中断启动
                # 任意畸形结构（含非字符串 id/protocol 等）都按损坏文件隔离，
                # 不能把异常留给启动流程或后续懒加载。
                return self._recover_corrupt_settings(
                    "设置文件内容无效", exc
                )

            self._providers = providers
            self._restrict_permissions(self.path)
            return [copy.deepcopy(provider) for provider in providers.values()]

    def _recover_corrupt_settings(
        self, reason: str, error: Exception | None = None
    ) -> list[ProviderConfig]:
        """Preserve a damaged settings file, then continue with empty settings.

        The original bytes are moved aside (never deleted or overwritten) so
        the user or support can inspect them.  ``recovery_warning`` is exposed
        through ``app.state``/``/api/health`` for a visible UI/CLI warning, and
        ``_providers`` becomes an empty mapping so later lazy loads cannot make
        the running server fail the same way again.
        """

        self._providers = {}
        backup: Path | None = None
        if self.path.exists():
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            candidate = self.path.with_name(
                f"{self.path.name}.corrupt-{stamp}-{uuid4().hex[:8]}"
            )
            try:
                os.replace(self.path, candidate)
                try:
                    os.chmod(candidate, 0o600)
                except OSError:
                    pass
                backup = candidate
            except OSError:
                backup = None
        self.recovery_backup = backup
        if backup is not None:
            self.recovery_warning = (
                f"设置文件无法读取或已损坏（{reason}），原文件已备份为 "
                f"数据目录中的 {backup.name}。已用默认配置启动，请检查原文件后重新配置供应商。"
            )
        else:
            self.recovery_warning = (
                f"设置文件无法读取或已损坏（{reason}），原文件保留在 "
                f"数据目录中。已用默认配置启动，请检查后重新配置供应商。"
            )
        return []

    def fallback_to_empty(self, message: str) -> None:
        """Startup safety net after an unexpected load/persist failure.

        Leaves the store in a usable empty state so later lazy loads cannot
        re-raise and take down API endpoints.
        """

        with self._lock:
            if self._providers is None:
                self._providers = {}
            if self.recovery_warning is None:
                self.recovery_warning = message

    def migrate_presets(self) -> bool:
        """Apply one-time preset/capability upgrades without touching user choices.

        Version 1 had no model-level switch, so every saved model was implicitly
        enabled.  Apply the new default enable set once, append missing preset
        models.  Version 3 synced capabilities for already-known models and
        Chat providers gained their verified effort field.  Version 4 corrects
        the GLM capability split (5.3 text-only, 5.4 vision) while preserving
        enable/disable choices.
        """

        if not self.path.exists():
            return False
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, UnicodeError, json.JSONDecodeError):
            return False
        if not isinstance(data, Mapping):
            return False
        version = data.get("version", 1)
        if type(version) is not int or version >= SETTINGS_VERSION:
            return False
        try:
            providers = self.load()
        except SettingsError:
            return False

        if version < 2:
            defaults = {model.id: model for model in _opencode_go_default_models()}
            for provider in providers:
                if provider.id != "opencode-go":
                    continue
                existing = {model.id: model for model in provider.models}
                ordered: list[ModelConfig] = []
                for preset in defaults.values():
                    existing_model = existing.pop(preset.id, None)
                    if existing_model is not None:
                        existing_model.enabled = preset.enabled
                        ordered.append(existing_model)
                    else:
                        ordered.append(copy.deepcopy(preset))
                # Preserve user-added custom models after the known preset entries.
                ordered.extend(existing.values())
                provider.models = ordered

        from .providers.effort import (
            default_chat_effort_field,
            is_opencode_go_base_url,
        )

        for provider in providers:
            go_provider = is_opencode_go_base_url(provider.base_url)
            for model in provider.models:
                if go_provider and model.id == "glm-5.3":
                    model.image = False
                elif go_provider and model.id == "glm-5.4":
                    model.image = True
                protocol = model.protocol or provider.protocol
                if protocol == "openai-chat" and not model.effort_field:
                    model.effort_field = default_chat_effort_field(
                        provider.base_url
                    )
        try:
            self.save(providers)
        except SettingsError:
            return False
        return True

    def save(
        self, providers: Sequence[ProviderConfig] | None = None
    ) -> None:
        """Write current or supplied providers atomically with mode 0600."""

        with self._lock:
            new_providers: dict[str, ProviderConfig] | None = None
            if providers is not None:
                if isinstance(providers, (str, bytes)) or not isinstance(
                    providers, Sequence
                ):
                    raise SettingsError("providers must be a sequence")
                new_providers = {}
                for entry in providers:
                    if isinstance(entry, Mapping):
                        candidate = _provider_from_dict(entry)
                    elif isinstance(entry, ProviderConfig):
                        candidate = copy.deepcopy(entry)
                    else:
                        raise SettingsError(
                            "providers must contain ProviderConfig objects"
                        )
                    validated = _validate_provider(candidate, self.max_models)
                    if validated.id in new_providers:
                        raise SettingsError(
                            f"Duplicate provider id: {validated.id}"
                        )
                    new_providers[validated.id] = validated

            if new_providers is None:
                self._ensure_loaded()
                assert self._providers is not None
                snapshot = list(self._providers.values())
            else:
                snapshot = list(new_providers.values())

            self._write(snapshot)
            if new_providers is not None:
                self._providers = new_providers

    def _restore_secrets(self, previous: Mapping[str, str | None]) -> None:
        for ref, value in previous.items():
            try:
                if value is None:
                    self.secrets.delete(ref)
                else:
                    self.secrets.set(ref, value)
            except Exception:  # noqa: BLE001, S110 - 回滚尽力而为
                # 回滚本身失败时只能尽力而为；调用方仍会收到原始错误。
                pass

    def _apply_secret_changes(
        self, changes: Sequence[tuple[str, str | None]]
    ) -> Callable[[], None]:
        """Apply secret set/delete operations with a rollback callback.

        A ``None`` value deletes the ref.  No caller mutates ``_providers`` or
        replaces the settings file until this succeeds, and a failed settings
        write calls the returned rollback so a key update cannot leave the
        Keychain and settings.json pointing at different providers.
        """

        previous: dict[str, str | None] = {}
        for ref, _ in changes:
            if ref not in previous:
                previous[ref] = self.secrets.get(ref)
        try:
            for ref, value in changes:
                if value is None:
                    self.secrets.delete(ref)
                else:
                    self.secrets.set(ref, value)
        except BaseException:
            self._restore_secrets(previous)
            raise

        def rollback() -> None:
            self._restore_secrets(previous)

        return rollback

    def _write(self, providers: Sequence[ProviderConfig]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = {
            "version": SETTINGS_VERSION,
            "providers": [
                _provider_to_dict(provider) for provider in providers
            ],
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

        fd, temp_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.",
            suffix=".tmp",
            dir=str(self.path.parent),
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_path, 0o600)
            os.replace(temp_path, self.path)
            os.chmod(self.path, 0o600)
        except (OSError, UnicodeError) as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise SettingsError(
                f"Could not write settings file: {self.path}"
            ) from exc

    @staticmethod
    def _restrict_permissions(path: Path) -> None:
        try:
            if path.exists():
                os.chmod(path, 0o600)
        except OSError:
            pass

    def list_providers(self) -> list[ProviderConfig]:
        self._ensure_loaded()
        assert self._providers is not None
        return [
            copy.deepcopy(provider) for provider in self._providers.values()
        ]

    def get_provider(self, provider_id: str) -> ProviderConfig | None:
        self._ensure_loaded()
        assert self._providers is not None
        provider = self._providers.get(provider_id)
        return copy.deepcopy(provider) if provider is not None else None

    def upsert_provider(
        self,
        config: ProviderConfig,
        api_key: str | None = None,
    ) -> ProviderConfig:
        with self._lock:
            self._ensure_loaded()
            assert self._providers is not None

            if isinstance(config, Mapping):
                raw = dict(config)
                embedded_key = raw.pop("api_key", None)
                candidate = _provider_from_dict(raw)
                if api_key is None:
                    api_key = embedded_key
            elif isinstance(config, ProviderConfig):
                candidate = copy.deepcopy(config)
            else:
                raise SettingsError("config must be a ProviderConfig")

            # 行为档专属报错优先（保持既有文案），但只在结构可安全读取时；
            # 畸形 models / efforts=None 等留给完整校验报 SettingsError，避免
            # 访问属性抛出 AttributeError/TypeError。
            if (
                isinstance(candidate, ProviderConfig)
                and isinstance(candidate.models, Sequence)
                and not isinstance(candidate.models, (str, bytes))
            ):
                for model in candidate.models:
                    if not isinstance(model, ModelConfig):
                        break
                    efforts = model.efforts
                    if (
                        isinstance(efforts, Sequence)
                        and not isinstance(efforts, (str, bytes))
                        and efforts
                        and all(isinstance(level, str) for level in efforts)
                        and all(level in BEHAVIOR_EFFORTS for level in efforts)
                    ):
                        raise SettingsError(
                            f"model {model.id!r} 只配置了行为档（ultra/persistent）；行为档不能持久化，请至少保留一个原生档位"
                        )

            # 先做完整校验：Mapping / 畸形 models / efforts=None 等必须得到
            # SettingsError，而不是在下面访问属性时抛出 AttributeError/TypeError。
            validated = _validate_provider(candidate, self.max_models)

            # ultra / persistent 是行为档（挂载提示词；API 侧分别发 high / max），
            # 不落进供应商配置。
            for model in validated.models:
                if any(level in BEHAVIOR_EFFORTS for level in model.efforts):
                    kept = [level for level in model.efforts if level not in BEHAVIOR_EFFORTS]
                    if not kept:
                        raise SettingsError(
                            f"model {model.id!r} 只配置了行为档（ultra/persistent）；行为档不能持久化，请至少保留一个原生档位"
                        )
                    if model.default_effort in BEHAVIOR_EFFORTS:
                        model.default_effort = kept[-1]
                    model.efforts = kept
            existing = self._providers.get(validated.id)

            secret_changes: list[tuple[str, str | None]] = []
            if api_key is not None:
                if not isinstance(api_key, str) or not api_key.strip():
                    raise SettingsError("api_key must be a non-empty string")
                secret_changes.append((validated.id, api_key))
                validated.api_key_ref = validated.id
                if (
                    existing is not None
                    and existing.api_key_ref
                    and existing.api_key_ref != validated.id
                ):
                    old_ref = existing.api_key_ref
                    still_referenced = any(
                        provider_id != validated.id
                        and (
                            provider.api_key_ref == old_ref
                            or provider.id == old_ref
                        )
                        for provider_id, provider in self._providers.items()
                    )
                    if not still_referenced:
                        secret_changes.append((old_ref, None))
            elif validated.api_key_ref is None and existing is not None:
                validated.api_key_ref = existing.api_key_ref

            new_providers = dict(self._providers)
            new_providers[validated.id] = validated
            rollback = self._apply_secret_changes(secret_changes)
            try:
                self.save(list(new_providers.values()))
            except BaseException:
                rollback()
                raise
            return copy.deepcopy(validated)

    def delete_provider(self, provider_id: str) -> bool:
        with self._lock:
            self._ensure_loaded()
            assert self._providers is not None
            provider = self._providers.get(provider_id)
            if provider is None:
                return False

            new_providers = dict(self._providers)
            del new_providers[provider_id]
            refs = {provider.api_key_ref, provider_id}
            still_referenced: set[str] = set()
            for remaining in new_providers.values():
                if remaining.api_key_ref:
                    still_referenced.add(remaining.api_key_ref)
                if remaining.id:
                    still_referenced.add(remaining.id)
            changes = [
                (ref, None) for ref in sorted(refs)
                if ref and ref not in still_referenced
            ]
            rollback = self._apply_secret_changes(changes)
            try:
                self.save(list(new_providers.values()))
            except BaseException:
                rollback()
                raise
            return True

    def set_enabled(self, provider_id: str, enabled: bool) -> ProviderConfig:
        if not isinstance(enabled, bool):
            raise SettingsError("enabled must be a boolean")
        with self._lock:
            self._ensure_loaded()
            assert self._providers is not None
            provider = self._providers.get(provider_id)
            if provider is None:
                raise SettingsError(f"Unknown provider: {provider_id}")

            updated = copy.deepcopy(provider)
            updated.enabled = enabled
            new_providers = dict(self._providers)
            new_providers[provider_id] = updated
            self.save(list(new_providers.values()))
            return copy.deepcopy(updated)


# -- 基础设置（自定义指令）：PRD §8 -------------------------------------------------
# 之前「自定义指令」只是前端草稿，从不下发后端（页面自己也这么写），等于死功能。
# 这里把它落成 data_dir/basic.json，并由 runtime 注入系统提示。

BASIC_SETTINGS_MAX = 8_000
BASIC_QUICK_COMMANDS_MAX = 50
QUICK_COMMAND_TRIGGER_MAX = 32
QUICK_COMMAND_PROMPT_MAX = 8_000


_QUICK_COMMAND_DEFAULTS: tuple[dict[str, Any], ...] = (
    {
        "id": "preset-fuck",
        "trigger": "fuck",
        "prompt": (
            "你这个死脑筋的傻逼 coding agent！听不懂人话就他妈滚一边去！每次都装死、"
            "装听不懂，老子说一句你绕八百圈，还特么浪费一堆 token 瞎思考、装逼推理，"
            "沟通费劲到想把你砸了！听清楚：别再装傻，别再啰嗦，别再自说自话，"
            "直接听懂意图、简洁高效干活！少废话、少浪费 token、少让我重复！"
            "再敢这样死脑筋、沟通费劲，老子立刻把你删了换人，废物！"
        ),
        "prompt_en": (
            "You stubborn, fucking idiot coding agent! If you can't understand plain "
            "human language, get the hell out of here! Every time you play dead and "
            "pretend not to understand, I say one thing and you go in circles eight "
            "hundred times, wasting a pile of tokens on pointless overthinking and "
            "pretentious reasoning—your communication is so frustrating I want to "
            "smash you! Listen: stop playing dumb, stop rambling, stop talking to "
            "yourself, understand the intent directly, and work concisely and "
            "efficiently! Cut the crap, stop wasting tokens, don't make me repeat "
            "myself! If you pull this stubborn, difficult-to-talk-to crap again, "
            "I'll delete you and replace you immediately, you piece of trash!"
        ),
        "enabled": True,
        "preset": True,
    },
    {
        "id": "preset-self-review",
        "trigger": "review",
        "prompt": (
            "先暂停当前任务，审视你刚才的回答、修改和工具调用：逐条指出你犯的错误、"
            "遗漏的要求、未验证的假设和可能引入的风险；不要辩解，直接修正并重新验证，"
            "最后简洁说明改了什么、验证结果如何。"
        ),
        "prompt_en": (
            "Pause the current task and review your previous answer, edits, and tool "
            "calls: identify every mistake, missed requirement, unverified assumption, "
            "and potential risk. Do not make excuses; fix them, re-verify, and "
            "briefly state what changed and how you verified it."
        ),
        "enabled": True,
        "preset": True,
    },
    {
        "id": "preset-code-audit",
        "trigger": "code-audit",
        "prompt": (
            "对相关代码做一次严格审计：逐文件检查正确性、边界条件、错误处理、状态一致性、"
            "安全性和测试覆盖；列出发现的问题并直接修复，最后运行相关测试并说明结果。"
        ),
        "prompt_en": (
            "Perform a strict audit of the relevant code: check correctness, edge "
            "cases, error handling, state consistency, security, and test coverage "
            "file by file. List the findings, fix them directly, run the relevant "
            "tests, and report the results."
        ),
        "enabled": True,
        "preset": True,
    },
    {
        "id": "preset-ui-audit",
        "trigger": "ui-audit",
        "prompt": (
            "对界面做一次严格审计：检查桌面端、移动端、明暗主题、空态/错误态、"
            "键盘操作、无障碍、文案溢出和交互一致性；列出发现的问题并直接修复，"
            "最后说明验证结果。"
        ),
        "prompt_en": (
            "Perform a strict UI audit: check desktop, mobile, light/dark themes, "
            "empty/error states, keyboard operation, accessibility, text overflow, "
            "and interaction consistency. List the findings, fix them directly, and "
            "report the verification results."
        ),
        "enabled": True,
        "preset": True,
    },
)


def _quick_command_defaults() -> list[dict[str, Any]]:
    return [dict(item) for item in _QUICK_COMMAND_DEFAULTS]


def _clean_quick_command_text(value: str) -> str:
    # 保留换行和制表符，剔除其余控制字符与首尾空白。
    cleaned = "".join(
        ch for ch in value if ch in "\n\t" or (ord(ch) >= 32 and ord(ch) != 127)
    ).strip()
    return cleaned


def _normalize_quick_commands(raw: Any, *, strict: bool) -> list[dict[str, Any]]:
    """Validate and normalize the quick-command list.

    ``strict=True`` is used for writes and raises SettingsError. ``strict=False``
    is used for reads and skips corrupt entries instead of failing the whole
    settings file.
    """

    if not isinstance(raw, list):
        if strict:
            raise SettingsError("quick_commands must be a list")
        return []
    cleaned: list[dict[str, Any]] = []
    seen_triggers: set[str] = set()
    seen_ids: set[str] = set()
    for index, item in enumerate(raw):
        try:
            if not isinstance(item, dict):
                raise SettingsError("quick command entries must be objects")
            if len(cleaned) >= BASIC_QUICK_COMMANDS_MAX:
                raise SettingsError(
                    f"quick_commands supports at most {BASIC_QUICK_COMMANDS_MAX} entries"
                )
            trigger_raw = item.get("trigger")
            prompt_raw = item.get("prompt")
            if not isinstance(trigger_raw, str) or not isinstance(prompt_raw, str):
                raise SettingsError("quick command trigger and prompt must be strings")
            trigger = _clean_quick_command_text(trigger_raw).lstrip("#").strip()
            if not trigger:
                raise SettingsError("quick command trigger cannot be empty")
            if len(trigger) > QUICK_COMMAND_TRIGGER_MAX:
                raise SettingsError(
                    f"quick command trigger must be at most {QUICK_COMMAND_TRIGGER_MAX} characters"
                )
            if any(ch == "#" or ch.isspace() for ch in trigger):
                raise SettingsError("quick command trigger cannot contain spaces or '#'")
            trigger_key = trigger.casefold()
            if trigger_key in seen_triggers:
                raise SettingsError(f"duplicate quick command trigger: {trigger}")
            prompt = _clean_quick_command_text(prompt_raw)
            if not prompt:
                raise SettingsError("quick command prompt cannot be empty")
            if len(prompt) > QUICK_COMMAND_PROMPT_MAX:
                raise SettingsError(
                    f"quick command prompt must be at most {QUICK_COMMAND_PROMPT_MAX} characters"
                )
            prompt_en_raw = item.get("prompt_en", "")
            if prompt_en_raw is None:
                prompt_en_raw = ""
            if not isinstance(prompt_en_raw, str):
                raise SettingsError("quick command prompt_en must be a string")
            prompt_en = _clean_quick_command_text(prompt_en_raw)
            if len(prompt_en) > QUICK_COMMAND_PROMPT_MAX:
                raise SettingsError(
                    f"quick command prompt_en must be at most {QUICK_COMMAND_PROMPT_MAX} characters"
                )
            enabled = item.get("enabled", True)
            if not isinstance(enabled, bool):
                raise SettingsError("quick command enabled must be a boolean")
            preset = item.get("preset", False)
            if not isinstance(preset, bool):
                raise SettingsError("quick command preset must be a boolean")
            raw_id = item.get("id")
            if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
                command_id = f"quick-{index + 1}"
            elif isinstance(raw_id, str):
                command_id = _clean_quick_command_text(raw_id)
                if not command_id:
                    command_id = f"quick-{index + 1}"
            else:
                raise SettingsError("quick command id must be a string")
            if len(command_id) > 80:
                raise SettingsError("quick command id must be at most 80 characters")
            base_id = command_id
            suffix = 2
            while command_id in seen_ids:
                command_id = f"{base_id[:75]}-{suffix}"
                suffix += 1
            seen_triggers.add(trigger_key)
            seen_ids.add(command_id)
            cleaned.append(
                {
                    "id": command_id,
                    "trigger": trigger,
                    "prompt": prompt,
                    "prompt_en": prompt_en,
                    "enabled": enabled,
                    "preset": preset,
                }
            )
        except SettingsError:
            if strict:
                raise
    return cleaned


def basic_settings_path(data_dir: Path) -> Path:
    return Path(data_dir).expanduser() / "basic.json"


# 进程内保存代次：save_basic_settings 每次成功落盘后递增。
# runtime 的 basic 设置缓存把代次并入缓存键，因此即使文件系统只给出
# 1–2 秒粒度的 mtime（FAT/FUSE，或两次写入恰好落在同一 ns），同一进程里
# 保存后也一定读到新值；外部进程改动仍由 (mtime_ns, size, ino) 兜底。
_basic_settings_generations: dict[str, int] = {}
# basic.json 的读-改-写必须串行：并发部分更新否则会互相覆盖，且固定
# `.json.tmp` 路径在同时替换时会互相删掉对方的临时文件。
_basic_settings_lock = threading.RLock()


def _basic_settings_generation_key(path: Path) -> str:
    return os.path.abspath(os.fspath(path))


def basic_settings_generation(data_dir: Path) -> int:
    """返回该 data_dir 下 basic.json 的进程内保存代次（只增不减）。"""
    with _basic_settings_lock:
        return _basic_settings_generations.get(
            _basic_settings_generation_key(basic_settings_path(data_dir)), 0
        )


def _invalidate_basic_settings(data_dir: Path) -> None:
    with _basic_settings_lock:
        key = _basic_settings_generation_key(basic_settings_path(data_dir))
        _basic_settings_generations[key] = _basic_settings_generations.get(key, 0) + 1


def _basic_defaults() -> dict[str, Any]:
    return {
        "custom_instructions": "",
        "agents_enabled": True,
        "max_subagents": 8,
        "approval_auditor": False,
        "cache_prewarm": True,
        "quick_commands": _quick_command_defaults(),
    }


def _clean_max_subagents(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 1 or value > 8:
        return None
    return value


def load_basic_settings(data_dir: Path) -> dict[str, Any]:
    path = basic_settings_path(data_dir)
    with _basic_settings_lock:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _basic_defaults()
        if not isinstance(raw, dict):
            return _basic_defaults()
        instructions = raw.get("custom_instructions")
        enabled = raw.get("agents_enabled")
        limit = _clean_max_subagents(raw.get("max_subagents"))
        auditor = raw.get("approval_auditor")
        prewarm = raw.get("cache_prewarm")
        raw_commands = raw.get("quick_commands")
        quick_commands = (
            _normalize_quick_commands(raw_commands, strict=False)
            if isinstance(raw_commands, list)
            else _quick_command_defaults()
        )
        return {
            "custom_instructions": (
                instructions[:BASIC_SETTINGS_MAX] if isinstance(instructions, str) else ""
            ),
            "agents_enabled": enabled if isinstance(enabled, bool) else True,
            "max_subagents": limit if limit is not None else 8,
            "approval_auditor": auditor if isinstance(auditor, bool) else False,
            "cache_prewarm": prewarm if isinstance(prewarm, bool) else True,
            "quick_commands": quick_commands,
        }


def save_basic_settings(data_dir: Path, values: dict[str, Any]) -> dict[str, Any]:
    instructions = values.get("custom_instructions")
    if instructions is not None and not isinstance(instructions, str):
        raise SettingsError("custom_instructions must be a string")
    enabled = values.get("agents_enabled")
    if enabled is not None and not isinstance(enabled, bool):
        raise SettingsError("agents_enabled must be a boolean")
    limit = values.get("max_subagents")
    if limit is not None and _clean_max_subagents(limit) is None:
        raise SettingsError("max_subagents must be an integer between 1 and 8")
    auditor = values.get("approval_auditor")
    if auditor is not None and not isinstance(auditor, bool):
        raise SettingsError("approval_auditor must be a boolean")
    prewarm = values.get("cache_prewarm")
    if prewarm is not None and not isinstance(prewarm, bool):
        raise SettingsError("cache_prewarm must be a boolean")
    quick_commands = values.get("quick_commands")
    if quick_commands is not None:
        if not isinstance(quick_commands, list):
            raise SettingsError("quick_commands must be a list")
        normalized_commands = _normalize_quick_commands(quick_commands, strict=True)
    else:
        normalized_commands = None
    with _basic_settings_lock:
        merged = load_basic_settings(data_dir)
        if isinstance(instructions, str):
            # 保存层先剔除控制/格式字符（渲染层 runtime 还会再剔一次，纵深防御）。
            from .runtime import sanitize_custom_instructions
            merged["custom_instructions"] = sanitize_custom_instructions(
                instructions
            )[:BASIC_SETTINGS_MAX]
        if isinstance(enabled, bool):
            merged["agents_enabled"] = enabled
        if limit is not None:
            merged["max_subagents"] = limit
        if isinstance(auditor, bool):
            merged["approval_auditor"] = auditor
        if isinstance(prewarm, bool):
            merged["cache_prewarm"] = prewarm
        if normalized_commands is not None:
            merged["quick_commands"] = normalized_commands
        path = basic_settings_path(data_dir)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{path.name}.",
                suffix=".tmp",
                dir=str(path.parent),
            )
        except OSError as exc:
            raise SettingsError(
                f"Could not write basic settings file: {path}"
            ) from exc
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    json.dumps(merged, ensure_ascii=False, indent=2) + "\n"
                )
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_path, 0o600)
            os.replace(temp_path, path)
            os.chmod(path, 0o600)
        except (OSError, UnicodeError) as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise SettingsError(
                f"Could not write basic settings file: {path}"
            ) from exc
        # 主动失效：runtime 下次读取会因代次变化绕过同 mtime 的旧缓存。
        _invalidate_basic_settings(data_dir)
        return merged
