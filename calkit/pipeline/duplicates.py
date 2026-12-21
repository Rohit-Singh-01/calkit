"""Checks across a whole compiled pipeline, not one stage at a time."""

from __future__ import annotations

import itertools
import posixpath
from typing import Any


def _stage_output_paths(stage: dict) -> list[str]:
    """The concrete paths a compiled DVC stage writes, one per matrix item.

    A matrix stage's outputs are templates, e.g. ``out-${item.name}.txt``,
    so they're expanded here the way DVC expands them. A path that still
    holds a placeholder after that is left out, since it isn't knowable
    from the pipeline alone.
    """
    wdir = stage.get("wdir") or ""
    paths: list[str] = []
    for out in stage.get("outs") or []:
        if isinstance(out, dict):
            out = out.get("path") or next(iter(out), None)
        if isinstance(out, str):
            paths.append(out)
    matrix = stage.get("matrix")
    items: list[dict[str, Any]] = [{}]
    if isinstance(matrix, dict) and matrix:
        keys = list(matrix)
        items = [
            dict(zip(keys, combo))
            for combo in itertools.product(*[matrix[key] for key in keys])
        ]
    expanded: list[str] = []
    for item in items:
        for path in paths:
            filled = path
            for key, value in item.items():
                if isinstance(value, dict):
                    for sub, sub_value in value.items():
                        filled = filled.replace(
                            f"${{item.{key}.{sub}}}", str(sub_value)
                        )
                else:
                    filled = filled.replace(f"${{item.{key}}}", str(value))
            if "${" in filled:
                continue
            expanded.append(posixpath.normpath(posixpath.join(wdir, filled)))
    return expanded


def check_duplicate_outputs(dvc_stages: dict[str, dict]) -> None:
    """Raise if two stages write the same output path.

    DVC catches this for plain stages, but it only sees the template for a
    matrix stage, so an iterated stage that writes another stage's file
    goes unreported and the pipeline runs. Expanding the templates here
    means the clash is found when the pipeline is compiled instead.
    """
    written: dict[str, list[str]] = {}
    iterated: set[str] = set()
    for name, stage in dvc_stages.items():
        if not isinstance(stage, dict):
            continue
        if stage.get("matrix") or stage.get("foreach"):
            iterated.add(name)
        for path in _stage_output_paths(stage):
            names = written.setdefault(path, [])
            if name not in names:
                names.append(name)
    # Only the cases DVC can't see: it reports the others itself, and a
    # pipeline that lists two alternative ways to make the same file is a
    # choice for the project to make, not a clash to refuse here
    clashes = {
        path: names
        for path, names in written.items()
        if len(names) > 1 and iterated.intersection(names)
    }
    if not clashes:
        return
    lines = [
        f"output '{path}' is specified in: " + ", ".join(names)
        for path, names in sorted(clashes.items())
    ]
    raise ValueError("Duplicate pipeline outputs:\n" + "\n".join(lines))
