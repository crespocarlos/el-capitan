"""The layer map: its validation (hunk ids, one hunk in exactly one layer) and the reports over it.

A hunk nobody was asked to read is a coverage hole no persona output reveals, so a missing or
duplicated id is an error. The same check serves `review-dispatch` and the persist gate; this module
also checks that findings cite hunks and reports what each layer yielded.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from crew.core.replies import Layer, LayerMap, ReplyError, build, parse
from crew.core.review.review_models import Finding
from crew.core.review.review_render import COVERAGE_HEADING, label_with_score
from crew.core.review.review_vocabulary import ABSENT, ACTED_LABELS, LAYERS
from crew.lib.files import atomic_write, read_json_object
from crew.lib.markdown import Section, render_round_trip

MAX_LAYERS = 8
STALE_FIELDS = ("reviewFocus", "hunkNotes")  # keys only an outdated reviewer-layers agent writes
UPGRADE = "the installed reviewer-layers agent predates this version: run install.sh, restart the crew servers (/mcp), then prepare the review again"


def upgrade_hint(error: ReplyError) -> ReplyError:
    """`error`, with the upgrade step added when the field it refuses is one an outdated reviewer-layers agent writes."""
    if not any(f"no field {name!r}" in str(error) for name in STALE_FIELDS):
        return error
    return ReplyError("invalid", f"{str(error).partition(': ')[2]}; {UPGRADE}")


def hunk_ids(path: Path) -> list[str]:
    """Every hunk id in an index, refusing a missing or duplicated one."""
    entries = read_json_object(path, "hunks")["hunks"]
    if not all(isinstance(entry, dict) for entry in entries):
        raise ValueError(f"{path}: every hunk must be an object")
    known = [entry.get("id") for entry in entries]
    if not all(isinstance(hunk_id, str) and hunk_id for hunk_id in known):
        raise ValueError(f"{path}: every hunk needs a string id")
    duplicated = sorted({hunk_id for hunk_id in known if known.count(hunk_id) > 1})
    if duplicated:
        raise ValueError(f"{path}: duplicate hunk ids: {', '.join(duplicated)}")
    return known


def read_layers(path: Path) -> list[Layer]:
    """The layers of a `layers.json`, typed as the `reviewer-layers` block is; ValueError (`ReplyError`) else."""
    try:
        layer_map: LayerMap = build(LayerMap, read_json_object(path, "layers"), str(path))  # type: ignore[assignment]
    except ReplyError as error:
        raise upgrade_hint(error) from error
    return layer_map.layers


def layer_hunk_errors(layer: Layer, where: str, known_set: set[str], seen: dict[str, str]) -> list[str]:
    """The errors in one layer's hunk assignment and its notes, recording each id in `seen`."""
    if not layer.hunks:
        return [f"{where}.hunks must be a non-empty list of hunk ids"]
    errors: list[str] = []
    for hunk_id in layer.hunks:
        if hunk_id not in known_set:
            errors.append(f"{where} references unknown hunk {hunk_id!r}")
        elif hunk_id in seen:
            errors.append(f"hunk {hunk_id} is in both {seen[hunk_id]} and {where}; each hunk belongs to exactly one layer")
        else:
            seen[hunk_id] = where
    errors += [f"{where}.hunk_notes has a note for {note_id}, which is not in its hunks" for note_id in layer.hunk_notes if note_id not in layer.hunks]
    return errors


def check_layers(known: list[str], layers: list[Layer]) -> list[str]:
    """Every hunk id lands in exactly one layer, no layer invents an id, and no two layers share one."""
    if not layers:
        return ["layers must be a non-empty array of layer objects"]
    errors: list[str] = []
    known_set, seen, layer_ids = set(known), {}, set()
    for index, layer in enumerate(layers):
        where = f"layers[{index}]"
        if layer.id in layer_ids:
            errors.append(f"{where}.id {layer.id!r} is duplicated")
        layer_ids.add(layer.id)
        errors.extend(layer_hunk_errors(layer, where, known_set, seen))
    missing = [hunk_id for hunk_id in known if hunk_id not in seen]
    if missing:
        errors.append(f"{len(missing)} hunk(s) in no layer: {', '.join(missing)}")
    if len(layers) > MAX_LAYERS:
        errors.append(f"{len(layers)} layers exceeds the maximum of {MAX_LAYERS}")
    return errors


def check_coverage(hunks_path: Path, layers_path: Path) -> list[Layer]:
    """The map's layers when every hunk id lands in exactly one layer and no layer invents one; else ValueError."""
    layers = read_layers(layers_path)
    errors = check_layers(hunk_ids(hunks_path), layers)
    if errors:
        raise ValueError("; ".join(errors))
    return layers


def write_map(review_dir: Path) -> None:
    """`layers.json` from `layers.out.md` (reviewer-layers' captured reply), written only once it covers `hunks.json`;
    without a reply nothing, unless a diff across files has no map yet: ValueError, as for a bad map."""
    reply = review_dir / f"{LAYERS}.out.md"
    if not reply.is_file():
        index = review_dir / "hunks.json"
        if index.is_file() and len(read_json_object(index, "hunks")["files"]) > 1 and not (review_dir / "layers.json").is_file():
            raise ValueError("a diff across files has no layer map: reviewer-layers has not replied (no layers.out.md)")
    else:
        try:
            layer_map: LayerMap = parse(reply.read_text(encoding="utf-8"), LAYERS)
        except ReplyError as error:
            raise upgrade_hint(error) from error
        errors = check_layers(hunk_ids(review_dir / "hunks.json"), layer_map.layers)
        if errors:
            raise ValueError("; ".join(errors))
        write_layers(review_dir, layer_map)


def write_layers(review_dir: Path, layer_map: LayerMap) -> None:
    atomic_write(review_dir / "layers.json", json.dumps(dataclasses.asdict(layer_map), indent=2) + "\n")


def write_one_layer(review_dir: Path, file: str) -> None:
    """`layers.json` for a one-file diff: one layer holding every hunk, so coverage stays enforced without a map pass."""
    layer = Layer("change", "core", file, f"The whole change, in {file}.", "- the change as a whole", hunk_ids(review_dir / "hunks.json"))
    write_layers(review_dir, LayerMap([layer]))


def check_hunk_refs(findings: list[Finding], known: list[str]) -> None:
    """Emitted findings name the hunks whose change causes them, and only real ones.

    A blocking or attention finding that no hunk caused is about code the change did not
    touch, which consolidation routes to `defer`; a nit may stay unanchored.
    """
    known_set = set(known)
    for f in findings:
        if not f.is_emitted():
            continue
        refs = [] if f.hunks is ABSENT else f.hunks
        if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
            raise ValueError(f"finding {f.title!r}: hunks must be a list of hunk ids")
        unknown = [ref for ref in refs if ref not in known_set]
        if unknown:
            raise ValueError(f"finding {f.title!r} cites unknown hunk(s): {', '.join(unknown)}")
        if f.label in ACTED_LABELS and not refs and not f.outside_diff:
            raise ValueError(f"{f.label} finding {f.title!r} cites no hunk; name the hunk(s) whose change causes it, or route it to defer")


def layer_coverage(layers: list[Layer], findings: list[Finding]) -> str:
    """The per-layer table a persisted report appends, with any unmapped finding named."""
    emitted = [f for f in findings if f.is_emitted()]
    rows = []
    for layer in layers:
        assigned = set(layer.hunks)
        hits = [f for f in emitted if assigned & set([] if f.hunks is ABSENT else f.hunks)]
        result = "; ".join(f"{label_with_score(f)} {f.title}" for f in hits) or "no findings"
        rows.append(f"- {layer.title} ({', '.join(layer.hunks)}): {result}")
    unmapped = [f for f in emitted if not (f.hunks is not ABSENT and f.hunks)]
    if unmapped:
        rows.append("- outside the map: " + "; ".join(f"{label_with_score(f)} {f.title}" for f in unmapped))
    return render_round_trip([Section(COVERAGE_HEADING, "".join(f"{row}\n" for row in rows))])
