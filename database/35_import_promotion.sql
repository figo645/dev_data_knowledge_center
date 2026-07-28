-- Approved supplemental metrics can participate in formal delivery EAV.
CREATE TABLE IF NOT EXISTS metric_import_promotions (
    source_batch_id text NOT NULL REFERENCES metric_import_batches(batch_id),
    source_metric_key text NOT NULL,
    target_metric_key text NOT NULL CHECK (target_metric_key IN ('delivery_completed_count','delivery_completed_story_points','defect_completed_count')),
    approved_at timestamptz NOT NULL DEFAULT now(), approved_by text NOT NULL DEFAULT 'system',
    PRIMARY KEY (source_batch_id, source_metric_key)
);

CREATE OR REPLACE FUNCTION apply_metric_import_promotions() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO metric_eav (time_grain, period_start, period_label, dimension_type, dimension_value, metric_key, metric_value)
  WITH reviewed AS (
    SELECT f.time_grain,f.period_start,f.period_label,f.source_team,f.source_project,p.target_metric_key,f.metric_value
    FROM metric_import_eav f JOIN metric_import_promotions p ON p.source_batch_id=f.source_batch_id AND p.source_metric_key=f.metric_key
    WHERE f.normalized_status IN ('completed','closed')
  ), expanded AS (
    SELECT r.time_grain,r.period_start,r.period_label,d.dimension_type,d.dimension_value,r.target_metric_key,r.metric_value
    FROM reviewed r CROSS JOIN LATERAL (VALUES ('all'::text,'全部'::text),('team'::text,coalesce(nullif(r.source_team,''),'未分配交付团队')),('project'::text,coalesce(nullif(r.source_project,''),'未分配项目集'))) AS d(dimension_type,dimension_value)
  ) SELECT time_grain,period_start,period_label,dimension_type,dimension_value,target_metric_key,sum(metric_value) FROM expanded GROUP BY 1,2,3,4,5,6
  ON CONFLICT (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key) DO UPDATE SET metric_value=metric_eav.metric_value + EXCLUDED.metric_value, refreshed_at=now();

  DELETE FROM metric_eav WHERE metric_key IN ('throughput_per_100_story_points','defect_rate_per_100_story_points');
  INSERT INTO metric_eav (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key,metric_value)
  SELECT time_grain,period_start,period_label,dimension_type,dimension_value,'throughput_per_100_story_points',round(100*delivery_count/nullif(delivery_points,0),2)
  FROM (SELECT time_grain,period_start,period_label,dimension_type,dimension_value,sum(metric_value) FILTER (WHERE metric_key='delivery_completed_count') AS delivery_count,sum(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS delivery_points FROM metric_eav GROUP BY 1,2,3,4,5) totals WHERE delivery_points > 0
  UNION ALL
  SELECT time_grain,period_start,period_label,dimension_type,dimension_value,'defect_rate_per_100_story_points',round(100*defect_count/nullif(delivery_points,0),2)
  FROM (SELECT time_grain,period_start,period_label,dimension_type,dimension_value,sum(metric_value) FILTER (WHERE metric_key='defect_completed_count') AS defect_count,sum(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS delivery_points FROM metric_eav GROUP BY 1,2,3,4,5) totals WHERE delivery_points > 0;
END $$;
