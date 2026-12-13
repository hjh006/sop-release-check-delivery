"""Offline reference adapter backed by fixture files."""
import json
from pathlib import Path
from typing import Protocol


class InputError(ValueError):
    """The input cannot be interpreted safely."""


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError("JSON 对象含有重复键")
        result[key] = value
    return result


def _reject_constant(token: str) -> None:
    raise InputError("JSON 含有非标准数值")


def read_json(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as source:
            value = json.load(
                source, object_pairs_hook=_unique_keys, parse_constant=_reject_constant
            )
    except json.JSONDecodeError as error:
        raise InputError(f"{path.name}: JSON 无效（第 {error.lineno} 行，第 {error.colno} 列）") from error
    except UnicodeError as error:
        raise InputError(f"{path.name}: 需要 UTF-8 文本") from error
    except OSError as error:
        raise InputError(f"{path.name}: 无法读取文件") from error
    if not isinstance(value, dict):
        raise InputError(f"{path.name}: JSON 根必须为对象")
    return value


class StatusLookup(Protocol):
    """Return the status for an ID, or None for an absent ID."""

    def article_status(self, article_id: str) -> str | None: ...

    def proposal_status(self, proposal_id: str) -> str | None: ...


class LocalStatusLookup:
    """Replace this adapter to provide a different status source."""

    def __init__(self, path: Path):
        data = read_json(path)
        self._articles = self._read_map(data.get("articles"), "articles")
        self._proposals = self._read_map(data.get("proposals"), "proposals")

    @staticmethod
    def _read_map(value: object, name: str) -> dict[str, str]:
        if not isinstance(value, dict):
            raise InputError(f"接口桩 {name} 必须为 ID 到状态的对象映射")
        for item_id, status in value.items():
            if not item_id or item_id != item_id.strip():
                raise InputError(f"接口桩 {name} 含有无效 ID")
            if not isinstance(status, str) or not status.strip():
                raise InputError(f"接口桩 {name} 含有无效状态")
        return dict(value)

    def article_status(self, article_id: str) -> str | None:
        return self._articles.get(article_id)

    def proposal_status(self, proposal_id: str) -> str | None:
        return self._proposals.get(proposal_id)
