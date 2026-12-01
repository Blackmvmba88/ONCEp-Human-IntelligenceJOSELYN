from __future__ import annotations

import argparse
import json
from typing import Sequence

from . import __version__
from .app import serve_app
from .intake import capabilities, load_path
from .models import Actor
from .people import PeopleStore
from .runtime import HumanIntelligenceRuntime
from .security import AccessDenied, Principal, ROLE_PERMISSIONS
from .work import WorkRequest, assess_automation


def _add_format_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--format", choices=("table", "json"), default="table")


def _add_principal_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--actor", default="joselyn-cli")
    parser.add_argument("--role", choices=tuple(ROLE_PERMISSIONS), required=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="joselyn",
        description="JOSELYN CLI — technical cockpit for PONCE",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="show runtime status")
    _add_format_option(status)

    version = sub.add_parser("version", help="show CLI version")
    _add_format_option(version)

    formats = sub.add_parser("formats", help="show HR intake format capabilities")
    _add_format_option(formats)

    app = sub.add_parser("app", help="open the JOSELYN executive HR app")
    app.add_argument("--db", default="joselyn.db")
    app.add_argument("--host", default="127.0.0.1")
    app.add_argument("--port", type=int, default=8765)
    app.add_argument("--no-browser", action="store_true")

    intake = sub.add_parser("intake", help="inspect and normalize HR source data")
    intake_sub = intake.add_subparsers(dest="intake_command", required=True)
    inspect = intake_sub.add_parser("inspect", help="inspect CSV/TSV/JSON without persisting it")
    inspect.add_argument("path")
    _add_format_option(inspect)

    people = sub.add_parser("people", help="durable People Core registry")
    people_sub = people.add_subparsers(dest="people_command", required=True)

    people_import = people_sub.add_parser("import", help="normalize and persist HR records")
    people_import.add_argument("path")
    people_import.add_argument("--db", default="joselyn.db")
    _add_principal_options(people_import)
    _add_format_option(people_import)

    people_list = people_sub.add_parser("list", help="list/search people records")
    people_list.add_argument("--db", default="joselyn.db")
    people_list.add_argument("--query")
    people_list.add_argument("--limit", type=int, default=50)
    _add_principal_options(people_list)
    _add_format_option(people_list)

    people_show = people_sub.add_parser(
        "show",
        help="show one person by permitted identifier, employee ID or email",
    )
    people_show.add_argument("identifier")
    people_show.add_argument("--db", default="joselyn.db")
    _add_principal_options(people_show)
    _add_format_option(people_show)

    people_history = people_sub.add_parser(
        "history",
        help="show immutable employee history",
    )
    people_history.add_argument("identifier")
    people_history.add_argument("--db", default="joselyn.db")
    people_history.add_argument("--limit", type=int, default=50)
    _add_principal_options(people_history)
    _add_format_option(people_history)

    work = sub.add_parser("work", help="measure work value and automation opportunity")
    work_sub = work.add_subparsers(dest="work_command", required=True)
    assess = work_sub.add_parser("assess", help="score an HR work request for automation")
    assess.add_argument("--title", required=True)
    assess.add_argument("--purpose", required=True)
    assess.add_argument("--requester", required=True)
    assess.add_argument("--priority", type=int, default=3)
    assess.add_argument("--frequency", type=float, default=1.0, dest="frequency_per_month")
    assess.add_argument("--minutes", type=float, default=10.0, dest="minutes_per_run")
    assess.add_argument("--impact", type=int, default=3, dest="business_impact")
    assess.add_argument("--compliance-impact", type=int, default=0)
    assess.add_argument("--human-judgment", action="store_true")
    assess.add_argument("--structured-inputs", action="store_true")
    assess.add_argument("--repeated-steps", action="store_true")
    _add_format_option(assess)

    event = sub.add_parser("event", help="domain event tools")
    event_sub = event.add_subparsers(dest="event_command", required=True)
    demo = event_sub.add_parser("demo", help="emit a local bootstrap event")
    demo.add_argument("--type", default="employee.created", dest="event_type")
    demo.add_argument("--tenant", default="local")
    demo.add_argument("--actor", default="joselyn-cli")
    _add_format_option(demo)

    return parser


def _print_mapping(data: dict[str, object], output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(data, indent=2, default=str, ensure_ascii=False))
        return

    if not data:
        return
    width = max(len(str(key)) for key in data)
    for key, value in data.items():
        print(f"{key:<{width}}  {value}")


def _print_rows(rows: list[dict[str, object]], output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(rows, indent=2, default=str, ensure_ascii=False))
        return
    if not rows:
        print("No records")
        return
    for row in rows:
        identity = str(row.get("employee_id") or row.get("identity_key") or "-")
        name = str(row.get("full_name") or "-")
        position = str(row.get("position") or "-")
        department = str(row.get("department") or "-")
        print(f"{identity:<18} {name:<32} {position:<28} {department}")


def _print_history(rows: list[dict[str, object]], output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(rows, indent=2, default=str, ensure_ascii=False))
        return
    if not rows:
        print("No history")
        return
    for row in rows:
        occurred = str(row.get("occurred_at") or "-")
        operation = str(row.get("operation") or "-")
        actor = str(row.get("actor_id") or "-")
        changed = ", ".join(row.get("changed_fields") or [])
        correlation = str(row.get("correlation_id") or "-")
        print(
            f"{occurred}  {operation:<8} actor={actor:<18} "
            f"changed={changed} correlation={correlation}"
        )


def _print_formats(output_format: str) -> None:
    items = capabilities()
    if output_format == "json":
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return
    for item in items:
        extensions = ", ".join(item["extensions"])
        print(f"{item['name']:<8} {item['status']:<16} {extensions:<24} {item['notes']}")


def _intake_summary(path: str) -> dict[str, object]:
    batch = load_path(path)
    warning_count = sum(len(record.warnings) for record in batch.records)
    mapped_fields = sorted({field for record in batch.records for field in record.data})
    extra_fields = sorted({field for record in batch.records for field in record.extra_fields})
    return {
        "source": batch.source,
        "source_format": batch.source_format,
        "record_count": len(batch.records),
        "duplicate_count": len(batch.duplicate_keys),
        "duplicate_keys": batch.duplicate_keys,
        "warning_count": warning_count,
        "mapped_fields": mapped_fields,
        "unmapped_fields": extra_fields,
    }


def _principal(args: argparse.Namespace) -> Principal:
    return Principal(id=args.actor, role=args.role)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    runtime = HumanIntelligenceRuntime()

    if args.command == "version":
        _print_mapping({"joselyn": __version__}, args.format)
        return 0

    if args.command == "status":
        _print_mapping(runtime.status(), args.format)
        return 0

    if args.command == "formats":
        _print_formats(args.format)
        return 0

    if args.command == "app":
        serve_app(
            db_path=args.db,
            host=args.host,
            port=args.port,
            open_browser=not args.no_browser,
        )
        return 0

    if args.command == "intake" and args.intake_command == "inspect":
        try:
            result = _intake_summary(args.path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            _print_mapping({"error": f"{type(exc).__name__}: {exc}"}, args.format)
            return 1
        _print_mapping(result, args.format)
        return 0

    if args.command == "people" and args.people_command == "import":
        try:
            batch = load_path(args.path)
            with PeopleStore(
                args.db,
                principal=_principal(args),
                runtime=runtime,
            ) as store:
                result = store.import_batch(batch)
        except (OSError, ValueError, json.JSONDecodeError, AccessDenied) as exc:
            _print_mapping({"error": f"{type(exc).__name__}: {exc}"}, args.format)
            return 1
        payload = result.to_dict()
        payload["source"] = batch.source
        payload["duplicates_detected"] = len(batch.duplicate_keys)
        payload["audit_records"] = len(runtime.audit_log)
        _print_mapping(payload, args.format)
        return 0

    if args.command == "people" and args.people_command == "list":
        try:
            with PeopleStore(args.db, principal=_principal(args)) as store:
                rows = store.list(query=args.query, limit=args.limit)
        except (ValueError, AccessDenied) as exc:
            _print_mapping({"error": f"{type(exc).__name__}: {exc}"}, args.format)
            return 1
        _print_rows(rows, args.format)
        return 0

    if args.command == "people" and args.people_command == "show":
        try:
            with PeopleStore(args.db, principal=_principal(args)) as store:
                record = store.get(args.identifier)
        except (ValueError, AccessDenied) as exc:
            _print_mapping({"error": f"{type(exc).__name__}: {exc}"}, args.format)
            return 1
        if record is None:
            _print_mapping({"error": "person not found or identifier not permitted"}, args.format)
            return 1
        _print_mapping(record, args.format)
        return 0

    if args.command == "people" and args.people_command == "history":
        try:
            with PeopleStore(args.db, principal=_principal(args)) as store:
                rows = store.history(args.identifier, limit=args.limit)
        except (ValueError, AccessDenied) as exc:
            _print_mapping({"error": f"{type(exc).__name__}: {exc}"}, args.format)
            return 1
        _print_history(rows, args.format)
        return 0 if rows else 1

    if args.command == "work" and args.work_command == "assess":
        try:
            request = WorkRequest(
                title=args.title,
                purpose=args.purpose,
                requester=args.requester,
                priority=args.priority,
                frequency_per_month=args.frequency_per_month,
                minutes_per_run=args.minutes_per_run,
                business_impact=args.business_impact,
                compliance_impact=args.compliance_impact,
                requires_human_judgment=args.human_judgment,
                structured_inputs=args.structured_inputs,
                repeated_steps=args.repeated_steps,
            )
            assessment = assess_automation(request)
        except ValueError as exc:
            _print_mapping({"error": str(exc)}, args.format)
            return 1
        result = {"request": request.to_dict(), "assessment": assessment.to_dict()}
        _print_mapping(result, args.format)
        return 0

    if args.command == "event" and args.event_command == "demo":
        event, report = runtime.emit(
            args.event_type,
            actor=Actor(type="user", id=args.actor),
            tenant_id=args.tenant,
            payload={"mode": "bootstrap-demo"},
        )
        result = {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "correlation_id": event.correlation_id,
            "delivered": report.delivered,
            "skipped": report.skipped,
            "failed": [failure.error for failure in report.failed],
            "audit_records": len(runtime.audit_log),
        }
        _print_mapping(result, args.format)
        return 0 if report.ok else 1

    parser.error("unsupported command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
