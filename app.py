import csv
import json
import os
import subprocess

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://127.0.0.1:55432/jira_delivery_metrics")
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")
GRAINS = {"month": "月度", "week": "周度", "quarter": "季度", "year": "年度", "sprint": "Sprint"}
DIMENSIONS = {"all": "全部", "team": "交付团队", "project": "项目集"}

def sql_lit(value):
    return "'" + str(value).replace("'", "''") + "'"

def query(sql):
    result = subprocess.run([PSQL, DATABASE_URL, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []

def selection():
    grain = request.args.get("grain", "month")
    dimension = request.args.get("dimension", "all")
    grain = grain if grain in GRAINS else "month"
    dimension = dimension if dimension in DIMENSIONS else "all"
    members = query(f"SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type = {sql_lit(dimension)} ORDER BY 1")
    valid_members = {row["value"] for row in members}
    value = request.args.get("value", "")
    default = "全部" if dimension == "all" else ""
    return grain, dimension, value if value in valid_members else default, members

@app.get("/")
def dashboard():
    return render_template("dashboard.html")

@app.get("/comparison")
def comparison():
    return render_template("comparison.html")

@app.get("/sa-rankings")
def sa_rankings():
    return render_template("sa_rankings.html")

@app.get("/api/options")
def options():
    dimensions = {key: query(f"SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type = {sql_lit(key)} ORDER BY 1") for key in DIMENSIONS}
    statuses = query("SELECT jsonb_array_elements_text(setting_value) AS value FROM metric_settings WHERE setting_key = 'completed_statuses'")
    return jsonify({"grains": [{"value": k, "label": v} for k, v in GRAINS.items()], "dimensions": [{"value": k, "label": v} for k, v in DIMENSIONS.items()], "members": dimensions, "completed_statuses": [row["value"] for row in statuses]})

@app.get("/api/metrics")
def metrics():
    grain, dimension, value, _ = selection()
    if not value:
        return jsonify({"grain": grain, "dimension": dimension, "value": "", "months": [], "summary": {}})
    where = f"time_grain = {sql_lit(grain)} AND dimension_type = {sql_lit(dimension)} AND dimension_value = {sql_lit(value)}"
    rows = query(f"""
        SELECT period_label, period_start,
          max(metric_value) FILTER (WHERE metric_key = 'delivery_completed_count') AS completed_delivery,
          max(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points') AS delivery_points,
          max(metric_value) FILTER (WHERE metric_key = 'defect_completed_count') AS completed_defects,
          max(metric_value) FILTER (WHERE metric_key = 'throughput_per_100_story_points') AS throughput_per_100_points,
          max(metric_value) FILTER (WHERE metric_key = 'defect_rate_per_100_story_points') AS defects_per_100_points
        FROM metric_eav WHERE {where} GROUP BY period_label, period_start ORDER BY period_start, period_label
    """)
    totals = query(f"""
        SELECT coalesce(sum(metric_value) FILTER (WHERE metric_key = 'delivery_completed_count'), 0) AS completed_delivery,
          coalesce(sum(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points'), 0) AS delivery_points,
          coalesce(sum(metric_value) FILTER (WHERE metric_key = 'defect_completed_count'), 0) AS completed_defects
        FROM metric_eav WHERE {where}
    """)[0]
    points = float(totals["delivery_points"] or 0)
    totals["throughput_per_100_points"] = round(100 * float(totals["completed_delivery"]) / points, 2) if points else None
    totals["defects_per_100_points"] = round(100 * float(totals["completed_defects"]) / points, 2) if points else None
    return jsonify({"grain": grain, "dimension": dimension, "value": value, "periods": rows, "summary": totals})

@app.get("/api/comparison")
def comparison_data():
    grain = request.args.get("grain", "month")
    grain = grain if grain in {"year", "quarter", "month", "week"} else "month"
    records = query(f"""
        WITH team_metrics AS (
          SELECT period_start, period_label, dimension_value AS team,
            max(metric_value) FILTER (WHERE metric_key = 'throughput_per_100_story_points') AS throughput,
            max(metric_value) FILTER (WHERE metric_key = 'defect_rate_per_100_story_points') AS defects
          FROM metric_eav
          WHERE time_grain = {sql_lit(grain)} AND dimension_type = 'team'
          GROUP BY period_start, period_label, dimension_value
        ), annotated AS (
          SELECT *,
            round(avg(throughput) OVER (PARTITION BY period_start), 2) AS throughput_avg,
            round(min(throughput) OVER (PARTITION BY period_start), 2) AS throughput_min,
            round(max(throughput) OVER (PARTITION BY period_start), 2) AS throughput_max,
            round(avg(defects) OVER (PARTITION BY period_start), 2) AS defects_avg,
            round(min(defects) OVER (PARTITION BY period_start), 2) AS defects_min,
            round(max(defects) OVER (PARTITION BY period_start), 2) AS defects_max
          FROM team_metrics
          WHERE throughput IS NOT NULL AND defects IS NOT NULL
        )
        SELECT * FROM annotated ORDER BY period_start, team
    """)
    return jsonify({"grain": grain, "grain_label": GRAINS[grain], "records": records})

@app.get("/api/sa-rankings")
def sa_ranking_data():
    grain = request.args.get("grain", "quarter")
    grain = grain if grain in {"year", "quarter", "month", "week"} else "quarter"
    periods = query(f"SELECT DISTINCT period_start, period_label FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} ORDER BY period_start")
    period = request.args.get("period", periods[-1]["period_start"] if periods else "")
    if period not in {row["period_start"] for row in periods}: period = periods[-1]["period_start"] if periods else ""
    rows = query(f"""SELECT entity_type, entity_name,
      max(metric_value) FILTER (WHERE metric_key='efficiency_rank') AS rank,
      max(metric_value) FILTER (WHERE metric_key='efficiency_score') AS score,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects
      FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
      GROUP BY entity_type,entity_name ORDER BY entity_type, rank, entity_name""") if period else []
    return jsonify({"grain":grain,"period":period,"periods":periods,"rows":rows})

@app.post("/api/settings/completed-statuses")
def update_completed_statuses():
    values = request.get_json(silent=True) or {}
    statuses = [str(item).strip() for item in values.get("statuses", []) if str(item).strip()]
    if not statuses:
        return jsonify({"error": "至少保留一个完成状态。"}), 400
    payload = json.dumps(statuses, ensure_ascii=False)
    query(f"UPDATE metric_settings SET setting_value = {sql_lit(payload)}::jsonb, updated_at = now() WHERE setting_key = 'completed_statuses'")
    query("SELECT refresh_metric_eav()")
    query("SELECT refresh_sa_metric_eav()")
    return jsonify({"completed_statuses": statuses})

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5003")), debug=True)
