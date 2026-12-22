"""Read a whole folder: python -m docassistant input_folder output_folder"""
from __future__ import annotations

import argparse
import hashlib
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from . import ai, checks, export, extraction, reading
from .models import Record


def _one(path: str, use_ai: bool, cache: str) -> tuple[str, str | None]:
    """Read one file and keep the result, so an interrupted run can go on later."""
    source = Path(path)
    try:
        record = extraction.extract(reading.read_file(source), ai.connect() if use_ai else None)
    except reading.ReadingError as error:
        return path, str(error)
    except Exception as error:
        return path, f"Could not be read ({type(error).__name__})"
    if not any("Read without AI" in p for p in record.reading_problems):
        Path(cache).write_text(record.model_dump_json(), encoding="utf8")
        return path, None
    Path(cache).with_suffix(".part").write_text(record.model_dump_json(), encoding="utf8")
    return path, None


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8", errors="replace")
    parser = argparse.ArgumentParser(prog="docassistant", description="Read a folder of documents into Excel.")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sample", type=int, metavar="N", help="read only the first N files, to approve the result first")
    parser.add_argument("--no-ai", action="store_true", help="keep everything on this computer")
    args = parser.parse_args()
    if not args.input.is_dir():
        parser.error(f"{args.input} is not a folder")
    use_ai = not args.no_ai and ai.connect() is not None
    print("AI is on. Document content is sent to the AI provider." if use_ai else "AI is off. Everything stays on this computer.")
    out = args.output.resolve()
    files = sorted(p for p in args.input.rglob("*") if p.is_file() and not p.name.startswith((".", "~$")) and out not in p.resolve().parents)
    files = files[: args.sample] if args.sample else files
    if not files:
        print("The folder has no files.")
        return 1
    cache = args.output / "progress"
    cache.mkdir(parents=True, exist_ok=True)
    keys = {}
    for path in files:
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        name = str(path.relative_to(args.input))
        keys[path] = cache / f"{hashlib.sha256(f'{name}|{content}|{use_ai}'.encode()).hexdigest()[:32]}.json"
    todo = [p for p in files if not keys[p].exists()]
    if len(todo) < len(files):
        print(f"{len(files) - len(todo)} files were read earlier and are not read again.")
    failed: dict[str, str] = {}
    with ProcessPoolExecutor(1 if use_ai or len(todo) < 3 else 2) as pool:
        jobs = [pool.submit(_one, str(p), use_ai, str(keys[p])) for p in todo]
        for number, job in enumerate(as_completed(jobs), start=1):
            path, problem = job.result()
            if problem:
                failed[str(Path(path).relative_to(args.input))] = problem
            print(f"[{number}/{len(todo)}] {Path(path).name}{': ' + problem if problem else ''}", flush=True)
    records = []
    for path in files:
        stored = next((f for f in (keys[path], keys[path].with_suffix(".part")) if f.exists()), None)
        if stored:
            record = Record.model_validate_json(stored.read_text(encoding="utf8"))
            record.file = str(path.relative_to(args.input))
            records.append(record)
    checks.check_all(records)
    stamp = datetime.now().strftime("%Y-%m-%d %H-%M")
    target = export.free_name(args.output, f"Result {stamp}.xlsx")
    target.write_bytes(export.to_excel(records, failed=failed))
    export.free_name(args.output, f"Result {stamp}.csv").write_bytes(export.to_csv(records))
    good = sum(r.status == "accepted" for r in records)
    print(f"Accepted: {good}   To review: {len(records) - good}   Not readable: {len(failed)}\nSaved: {target}")
    return 0
