"""Crash-safe per-chunk resume cache stored under XDG state directory."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from metatranscribe.config import cache_dir
from metatranscribe.formats import atomic_write_text
from metatranscribe.models import Segment

_SAMPLE_BYTES = 65536


def fingerprint_file(path: Path) -> dict[str, Any]:
    """Compute a fast, collision-resistant fingerprint without reading multi-GB media fully."""
    stat = path.stat()
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        head = handle.read(_SAMPLE_BYTES)
        hasher.update(head)
        if stat.st_size > _SAMPLE_BYTES:
            handle.seek(max(0, stat.st_size - _SAMPLE_BYTES))
            hasher.update(handle.read(_SAMPLE_BYTES))
    return {
        "name": path.name,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "edge_sha256": hasher.hexdigest(),
    }


def compute_job_key(source: Path, params: dict[str, Any]) -> str:
    """Return a deterministic cache directory name for one file + configuration."""
    payload = {
        "version": 1,
        "source": fingerprint_file(source),
        "params": params,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


class ChunkCache:
    """Stores completed chunk segment lists atomically so interrupted runs can resume."""

    def __init__(self, job_key: str, *, root: Path | None = None) -> None:
        self.job_key = job_key
        self.root = root or cache_dir()
        self.job_dir = self.root / job_key
        self.manifest_path = self.job_dir / "manifest.json"

    def _chunk_path(self, index: int) -> Path:
        return self.job_dir / f"chunk-{index:04d}.json"

    def prepare(self, boundaries: list[tuple[float, float]]) -> bool:
        """Ensure cache manifest matches the planned chunk boundaries.

        Returns True if existing cached chunks are valid for reuse, False if reset.
        """
        rounded = [[round(s, 3), round(e, 3)] for s, e in boundaries]
        if self.manifest_path.is_file():
            try:
                existing = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                if existing.get("boundaries") == rounded:
                    return True
            except (OSError, json.JSONDecodeError):
                pass
            self.clear()

        self.job_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            self.manifest_path,
            json.dumps({"job_key": self.job_key, "boundaries": rounded}, indent=2) + "\n",
        )
        return False

    def load_chunk(self, index: int) -> list[Segment] | None:
        """Load cached segments for chunk index, or None if missing/corrupt."""
        path = self._chunk_path(index)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            raw_segments = data.get("segments")
            if not isinstance(raw_segments, list):
                return None
            return [
                Segment(
                    start=float(item["start"]),
                    end=float(item["end"]),
                    text=str(item["text"]),
                    no_speech_prob=item.get("no_speech_prob"),
                    avg_logprob=item.get("avg_logprob"),
                    compression_ratio=item.get("compression_ratio"),
                    chunk_index=int(item.get("chunk_index", index)),
                )
                for item in raw_segments
            ]
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None

    def save_chunk(self, index: int, segments: list[Segment]) -> Path:
        """Persist a completed chunk's segments atomically."""
        self.job_dir.mkdir(parents=True, exist_ok=True)
        path = self._chunk_path(index)
        payload = {
            "index": index,
            "segments": [seg.to_dict() for seg in segments],
        }
        atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return path

    def clear(self) -> None:
        """Remove cached files for this job."""
        if self.job_dir.exists():
            shutil.rmtree(self.job_dir, ignore_errors=True)
