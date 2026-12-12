#!/usr/bin/env python3
"""Print the CREATE script for the application's tables (and the reference data) for REVIEW by a DBA.

The application never changes the organisation's SQL Server by itself. Generate the script, review it, apply it to the
development database first, then to the target. Usage (from the repository root):

    python scripts/generate_schema_sql.py [--dialect mssql|postgresql|sqlite] [--schema JP] > jp_schema.sql
"""
import argparse
import os
import sys
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--dialect", default="mssql", choices=["mssql", "postgresql", "sqlite"])
parser.add_argument("--schema", default=os.environ.get("JPMS_DB_SCHEMA", "JP"))
args = parser.parse_args()
os.environ["JPMS_DB_SCHEMA"] = args.schema
os.environ["JPMS_DATABASE_URL"] = "sqlite://"  # no connection is ever opened by this script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from sqlalchemy.dialects import mssql, postgresql, sqlite  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

from app import models  # noqa: E402,F401
from app.database import Base  # noqa: E402

dialect = {"mssql": mssql, "postgresql": postgresql, "sqlite": sqlite}[args.dialect].dialect()
print(f"-- Job Profile Management: schema for {args.dialect}, schema '{args.schema}'. Review before applying.")
if args.dialect == "mssql" and args.schema:
    print(f"IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'{args.schema}') EXEC('CREATE SCHEMA [{args.schema}]');\nGO")
for table in Base.metadata.sorted_tables:
    print(str(CreateTable(table).compile(dialect=dialect)).strip() + ";\n" + ("GO" if args.dialect == "mssql" else ""))
    for index in sorted(table.indexes, key=lambda i: i.name or ""):
        print(str(CreateIndex(index).compile(dialect=dialect)).strip() + ";")
