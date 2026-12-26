const nonnegative = (value, key) => {
  if (value == null) return null;
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) throw new Error(`INVALID_MEASURE:${key}`);
  return value;
};

// The caller extracts speech or document values and preserves their sources.
// This function never upgrades a reported/calculated number to platform truth.
export function parseReport(input) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(input.business_date ?? '')) throw new Error('EXPLICIT_BUSINESS_DATE_REQUIRED');
  const reported = {};
  for (const key of ['people', 'available_devices', 'abnormal_devices', 'average_hours', 'total_hours']) reported[key] = nonnegative(input.reported?.[key], key);
  for (const key of ['people', 'available_devices', 'abnormal_devices']) if (reported[key] != null && !Number.isInteger(reported[key])) throw new Error(`INTEGER_REQUIRED:${key}`);
  const platform = nonnegative(input.platform_collected_hours, 'platform_collected_hours');
  const qa = nonnegative(input.qa_effective_hours, 'qa_effective_hours');
  if ((platform != null && !input.sources?.platform) || (qa != null && !input.sources?.qa)) throw new Error('PLATFORM_MEASURE_SOURCE_REQUIRED');
  return { business_date: input.business_date, reported, calculated: {
    reported_total_hours: reported.people != null && reported.average_hours != null ? reported.people * reported.average_hours : null,
  }, platform_collected_hours: platform, qa_effective_hours: qa,
  sources: input.sources ?? {}, lower_efficiency_reason: input.lower_efficiency_reason ?? null };
}

export function forecastText(input) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(input.date ?? '')) throw new Error('FORECAST_DATE_REQUIRED');
  for (const key of ['est_hours', 'people', 'avg_eff']) if (nonnegative(input[key], key) == null) throw new Error(`FORECAST_MISSING:${key}`);
  if (!Number.isInteger(input.people)) throw new Error('FORECAST_PEOPLE_INTEGER_REQUIRED');
  return `产能预告（当天 ${input.date.replaceAll('-', '/')}）\n预估采集数据 ${input.est_hours}h\n投入人力 ${input.people}人\n预估平均人效 ${input.avg_eff}`;
}
