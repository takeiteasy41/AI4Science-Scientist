from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any


def _resolve_path(value: Any) -> Path:
    return Path(value).resolve()


def _build_atomic_tmp_path(destination: Path) -> Path:
    return destination.with_name(
        f"{destination.name}.{uuid.uuid4().hex}.tmp"
    )


def atomic_replace(source: Any, destination: Any) -> str:
    source_path = _resolve_path(source)
    destination_path = _resolve_path(destination)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    os.replace(source_path, destination_path)
    return str(destination_path)


def atomic_write_text(
    path: Any,
    text: str,
    *,
    encoding: str = "utf-8",
    newline: str | None = None,
) -> str:
    destination = _resolve_path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = _build_atomic_tmp_path(destination)
    try:
        with tmp_path.open("w", encoding=encoding, newline=newline) as handle:
            handle.write(str(text))
            handle.flush()
        return atomic_replace(tmp_path, destination)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def atomic_write_json(
    path: Any,
    payload: Any,
    *,
    encoding: str = "utf-8",
    ensure_ascii: bool = False,
    indent: int = 2,
    sort_keys: bool = False,
) -> str:
    serialized = json.dumps(
        payload,
        ensure_ascii=ensure_ascii,
        indent=indent,
        sort_keys=sort_keys,
    )
    return atomic_write_text(
        path,
        serialized,
        encoding=encoding,
        newline="\n",
    )

