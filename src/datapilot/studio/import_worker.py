"""Run trusted import and profile work in a disposable, deadline-bound process."""

import json
import sys
from hashlib import file_digest
from itertools import islice
from pathlib import Path
from zoneinfo import ZoneInfo

from datapilot.studio.imports import (
    check_memory,
    connect,
    infer,
    load_table,
    rows,
    verify_relations,
)
from datapilot.studio.specs import MAX_SOURCE_ROWS, SourceSpec, StudioError


def main():
    request = json.load(sys.stdin)
    files = request["files"]
    try:
        if request["action"] == "inspect":
            draft = next(iter(files.values()))
            iterator = rows(Path(draft["path"]), draft["kind"], request.get("sheet"))
            header = next(iterator)
            samples = list(islice(iterator, 20))
            if not samples:
                raise StudioError("empty_source", "No data rows found.")
            result = {
                "columns": [
                    {
                        "name": f"c{index + 1}",
                        "label": label,
                        "type": infer([row[index] for row in samples]),
                        "sample_missing": sum(
                            row[index] is None or row[index] == "" for row in samples
                        ),
                    }
                    for index, label in enumerate(header)
                ],
                "preview": [
                    [str(cell)[:160] if cell is not None else None for cell in row]
                    for row in samples
                ],
                "rows_previewed": len(samples),
            }
        else:
            spec = SourceSpec.model_validate(request["spec"])
            ZoneInfo(spec.timezone)
            profile = {}
            with connect(request["database"]) as connection:
                for table in spec.tables:
                    draft = files[table.file_id]
                    path = Path(draft["path"])
                    with path.open("rb") as handle:
                        if file_digest(handle, "sha256").hexdigest() != draft["sha256"]:
                            raise StudioError(
                                "invalid_source",
                                "Uploaded file changed before publishing.",
                            )
                    iterator = rows(path, draft["kind"], table.sheet)
                    profile[table.name] = load_table(connection, table, iterator)
                    if (
                        sum(value["rows"] for value in profile.values())
                        > MAX_SOURCE_ROWS
                    ):
                        raise StudioError("import_limit", "Source row limit exceeded.")
                verify_relations(connection, spec.relations)
            check_memory()
            result = {"profile": profile}
    except StudioError as exc:
        result = {"error": exc.code, "message": str(exc)}
    except (Exception, MemoryError):
        result = {
            "error": "invalid_source",
            "message": "File, data types, keys, or import resources failed validation.",
        }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
