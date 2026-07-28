#!/usr/bin/env python3
"""Load the three WPS HTML-as-XLS Jira exports into PostgreSQL via psql COPY."""
import csv
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

DB_URL = os.environ.get("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
SOURCE_DIR = Path("/Users/xuchenfei/Documents/咨询/百度云同步盘/#网盘同步资料/聚科联诚Service Offering/2026沃尔沃重要文件")
SOURCES = {
    "jira_stories": SOURCE_DIR / "Jira 2026-04-30T09_06_17+0800 故事 242526.xls",
    "jira_technical_requests": SOURCE_DIR / "Jira 2026-04-30T09_20_31+0800 技术需求 242526.xls",
    "jira_defects": SOURCE_DIR / "Jira 2026-04-30T09_29_07+0800 故障 242526.xls",
}
FIELDS = ["issue_key", "summary", "delivery_team", "issue_type", "status", "story_points", "sprint", "project", "created_at", "resolved_at", "raw_data"]

def normal(value):
    return re.sub(r"\s+", " ", value or "").strip()

def as_timestamp(value):
    value = normal(value)
    if not value:
        return ""
    for fmt in ("%Y/%m/%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).isoformat(sep=" ")
        except ValueError:
            continue
    return ""

def as_number(value):
    value = normal(value).replace(",", "")
    try:
        return str(float(value)) if value else ""
    except ValueError:
        return ""

class JiraTableParser(HTMLParser):
    def __init__(self, writer):
        super().__init__(convert_charrefs=True)
        self.writer, self.headers, self.row = writer, None, []
        self.in_cell, self.parts = False, []
        self.count = 0

    def handle_starttag(self, tag, attrs):
        if tag == "tr": self.row = []
        elif tag in {"td", "th"}: self.in_cell, self.parts = True, []
        elif tag == "br" and self.in_cell: self.parts.append(" ")

    def handle_data(self, data):
        if self.in_cell: self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"}:
            self.row.append(normal("".join(self.parts)))
            self.in_cell = False
        elif tag == "tr" and self.row:
            if self.headers is None:
                self.headers = self.row
            elif self.row and self.row[0]:
                record = dict(zip(self.headers, self.row))
                self.writer.writerow([
                    normal(record.get("Key")), normal(record.get("Summary")),
                    normal(record.get("交付团队")), normal(record.get("Issue Type")),
                    normal(record.get("Status")), as_number(record.get("Story Point")),
                    normal(record.get("Sprint")), normal(record.get("Project")),
                    as_timestamp(record.get("Created")), as_timestamp(record.get("Resolved")),
                    json.dumps(record, ensure_ascii=False),
                ])
                self.count += 1

def import_source(table, source):
    output = Path("/private/tmp") / f"{table}.csv"
    with output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        parser = JiraTableParser(writer)
        with source.open(encoding="utf-8") as input_file:
            while chunk := input_file.read(1024 * 1024):
                parser.feed(chunk)
        parser.close()
    copy_command = f"\\copy {table} ({', '.join(FIELDS)}) FROM '{output}' WITH (FORMAT csv)"
    subprocess.run(["psql", DB_URL, "-v", "ON_ERROR_STOP=1", "-c", f"TRUNCATE {table}"], check=True)
    subprocess.run(["psql", DB_URL, "-v", "ON_ERROR_STOP=1", "-c", copy_command], check=True)
    output.unlink()
    return parser.count

if __name__ == "__main__":
    for table, source in SOURCES.items():
        if not source.exists():
            sys.exit(f"Source file missing: {source}")
        print(f"{table}: {import_source(table, source):,} rows loaded")
    subprocess.run(["psql", DB_URL, "-v", "ON_ERROR_STOP=1", "-c", "SELECT refresh_metric_eav(); SELECT apply_metric_import_promotions()"], check=True)
    print("metric_eav refreshed")
