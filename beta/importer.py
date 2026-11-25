"""Import a verified source snapshot without executing embedded instructions."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

from sqlalchemy import select

from beta.db import Record, factory, put


def import_directory(source, archive, source_label, sessions):
    source, archive = Path(source).resolve(), Path(archive).resolve()
    if not source.is_dir() or source == archive or source in archive.parents:
        raise ValueError("Source must exist and archive must be outside source")
    archive.mkdir(parents=True, exist_ok=True)
    manifest = []
    # Only material/knowledge exports; never credentials, databases or task queues.
    allowed = {".md", ".txt", ".json", ".csv", ".pdf", ".png", ".jpg", ".jpeg", ".webp"}
    with sessions() as db:
        for path in sorted(source.rglob("*")):
            if not path.is_file() or path.is_symlink() or path.suffix.lower() not in allowed:
                continue
            if any(p.startswith(".") for p in path.relative_to(source).parts):
                continue
            data = path.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            destination = archive / sha
            if not destination.exists():
                destination.write_bytes(data)
            relative = path.relative_to(source).as_posix()
            item = {"path": relative, "sha256": sha, "bytes": len(data), "source": source_label}
            manifest.append(item)
            id = hashlib.sha256((source_label + ":" + relative + ":" + sha).encode()).hexdigest()
            if db.get(Record, id):
                continue
            text = data.decode("utf-8", errors="replace")[:50000] if path.suffix.lower() in {".md", ".txt", ".json", ".csv"} else "Binary material; manual review required"
            put(db, "knowledge", {"title": relative, "content": text, "type": "source_archive", "status": "candidate",
                "destinations": [], "source": source_label + ":" + relative, "sha256": sha, "import_raw": True}, id=id)
        put(db, "import_manifest", {"source": source_label, "files": manifest})
        db.commit()
    return manifest


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source")
    p.add_argument("--archive", required=True)
    p.add_argument("--source-label", required=True)
    args = p.parse_args()
    _, sessions = factory()
    manifest = import_directory(args.source, args.archive, args.source_label, sessions)
    print(json.dumps({"files": len(manifest), "status": "candidate_only"}))


if __name__ == "__main__":
    main()
