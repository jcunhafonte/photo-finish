from pathlib import Path


def validate_candidate(original: Path, candidate: Path, sources: set[str]) -> None:
    from sandbox import safe_source

    for rel in sources:
        safe_source(original, rel)
        safe_source(candidate, rel)
