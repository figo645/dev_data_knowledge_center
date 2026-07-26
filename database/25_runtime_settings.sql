-- Runtime configuration is kept outside the bulk data snapshot so this file is
-- idempotent even though schema.sql seeds the same defaults for an empty system.
INSERT INTO public.metric_settings (setting_key, setting_value)
VALUES
  ('ai_capability_mode', '{"enabled": true}'::jsonb),
  ('cmmi_target_maturity_level', '{"level": 3}'::jsonb),
  ('completed_statuses', '["Done", "任务完成 Done", "Closed", "已完成", "Resolved 问题已修复"]'::jsonb)
ON CONFLICT (setting_key) DO UPDATE
SET setting_value = EXCLUDED.setting_value,
    updated_at = now();
