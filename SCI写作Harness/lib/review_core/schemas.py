"""JSON Schema 校验（Draft 2020-12，跨文件 `$ref` 走本地 registry，不联网）。

`assets/schemas/` 下全部 schema 按 `$id` 装进一个 registry；任意 schema 文件（含不在该目录的，
如 2C 传给 `call()` 的画图结果 schema）都能引用它们。结果只返回错误描述，不抛异常——
「不合 schema」对调用器是一种失败分类（`schema_invalid`），不是程序错误。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core import paths

__all__ = ["schema_errors", "schema_errors_by_name", "load_schema"]


def _load(path: Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _registry(schemas_dir: str):
    """每次现装（十几个小文件，毫秒级）：不缓存，免得测试或迁移改了 schema 还用旧的。"""
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    resources = []
    for f in sorted(Path(schemas_dir).glob("*.schema.json")):
        contents = _load(f)
        if "$id" in contents:
            resources.append(
                (contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012))
            )
    return Registry().with_resources(resources)


def load_schema(path: Path) -> dict[str, Any]:
    return _load(path)


def schema_errors(instance: Any, schema_path: Path, *, limit: int = 8) -> list[str]:
    """`instance` 过 `schema_path` 的错误描述（空 = 过了）。"""
    from jsonschema import Draft202012Validator

    contents = _load(schema_path)
    registry = _registry(str(paths.schemas_dir()))
    schema: dict[str, Any] = {"$ref": contents["$id"]} if "$id" in contents else contents
    if "$id" in contents:
        # 不在 assets/schemas/ 的 schema：把它自己也挂进 registry，免得 $ref 解析不到
        from referencing import Resource
        from referencing.jsonschema import DRAFT202012

        registry = registry.with_resource(
            contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012)
        )
    validator = Draft202012Validator(schema, registry=registry)
    errors = sorted(validator.iter_errors(instance), key=lambda e: [str(p) for p in e.path])
    return [f"{'/'.join(str(p) for p in e.path) or '(顶层)'}: {e.message}" for e in errors[:limit]]


def schema_errors_by_name(instance: Any, name: str, *, limit: int = 8) -> list[str]:
    """按 `assets/schemas/<name>` 校验。"""
    return schema_errors(instance, paths.schemas_dir() / name, limit=limit)
