// Independent reference calculations. These do not execute candidate SQL.
// A verification verdict also requires a separately validated candidate query
// and adversarial checks; an oracle result alone is never a verdict.
export type Row = Record<string, unknown>;
export type OracleResult = {
  result_value: number | null; numerator: number | null; denominator: number;
  total_input_rows: number; excluded_missing: number; excluded_quality_flag: number;
  excluded_duplicate: number; excluded_filter: number; coverage_ratio: number | null;
  undefined_reason?: string;
};

export class OracleError extends Error {
  readonly code: string;
  constructor(code: string) { super(code); this.code = code; }
}

function numeric(value: unknown): number {
  if (typeof value !== "number" && typeof value !== "string" && typeof value !== "boolean") {
    throw new OracleError("ORACLE_NON_NUMERIC_VALUE");
  }
  if (typeof value === "string" && !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(value.trim())) {
    if (/^[+-]?(?:inf(?:inity)?|nan)$/i.test(value.trim())) throw new OracleError("ORACLE_NON_FINITE_VALUE");
    throw new OracleError("ORACLE_NON_NUMERIC_VALUE");
  }
  const n = Number(value);
  if (Number.isNaN(n)) throw new OracleError("ORACLE_NON_NUMERIC_VALUE");
  if (!Number.isFinite(n)) throw new OracleError("ORACLE_NON_FINITE_VALUE");
  return n;
}
function missing(value: unknown): boolean {
  return value == null || (typeof value === "string" && !value.trim());
}

export function genericMetric(rows: Row[], opts: {
  metric_col: string; agg: string; filter_col?: string; filter_value?: unknown;
  threshold?: number; null_policy?: string;
}): OracleResult {
  let excluded_filter = 0, excluded_missing = 0, sum = 0, denominator = 0, gt = 0;
  for (const row of rows) {
    if (opts.filter_col !== undefined && row[opts.filter_col] !== opts.filter_value) {
      excluded_filter++; continue;
    }
    const raw = row[opts.metric_col];
    if (missing(raw)) {
      if (opts.null_policy === "error") throw new OracleError("ORACLE_NULL_VALUE_REJECTED");
      excluded_missing++; continue;
    }
    const n = numeric(raw);
    sum += n;
    if (!Number.isFinite(sum)) throw new OracleError("ORACLE_NON_FINITE_VALUE");
    denominator++;
    if (opts.threshold !== undefined && n > opts.threshold) gt++;
  }
  const total = denominator + excluded_missing;
  const base = { denominator, total_input_rows: rows.length, excluded_missing,
    excluded_quality_flag: 0, excluded_duplicate: 0, excluded_filter,
    coverage_ratio: total ? denominator / total : null };
  if (opts.agg === "count") return { ...base, result_value: denominator, numerator: denominator };
  if (!denominator) return { ...base, result_value: null, numerator: 0, undefined_reason: "EMPTY_DENOMINATOR" };
  if (opts.agg === "sum") return { ...base, result_value: sum, numerator: sum };
  if (opts.agg === "avg") return { ...base, result_value: sum / denominator, numerator: sum };
  if (opts.agg === "ratio_gt") {
    if (opts.threshold === undefined || !Number.isFinite(opts.threshold)) throw new OracleError("ORACLE_MISSING_THRESHOLD");
    return { ...base, result_value: gt / denominator, numerator: gt };
  }
  throw new OracleError("ORACLE_UNSUPPORTED_AGG");
}

export function ghcnFraction(rows: Row[], opts: {
  target_date: string; station_ids?: string[]; threshold_celsius?: number;
  accepted_qflags?: string[]; value_unit?: string; duplicate_policy?: string; null_policy?: string;
}): OracleResult {
  const stations = opts.station_ids ? new Set(opts.station_ids) : null;
  const flags = new Set((opts.accepted_qflags ?? [""]).map((q) => q.trim()));
  const candidates = new Map<string, number[]>();
  let excluded_missing = 0, excluded_quality_flag = 0, excluded_filter = 0, excluded_duplicate = 0;
  for (const row of rows) {
    const station = String(row.station_id ?? "");
    if (String(row.element ?? "").toUpperCase() !== "TMAX" || String(row.obs_date ?? "") !== opts.target_date
      || (stations && !stations.has(station))) { excluded_filter++; continue; }
    if (missing(row.value)) {
      if (opts.null_policy === "error") throw new OracleError("ORACLE_NULL_VALUE_REJECTED");
      excluded_missing++; continue;
    }
    if (!flags.has(String(row.qflag || "").trim())) { excluded_quality_flag++; continue; }
    const n = numeric(row.value) / (opts.value_unit === undefined || opts.value_unit === "tenths_c" ? 10 : 1);
    const list = candidates.get(station) ?? [];
    list.push(n); candidates.set(station, list);
  }
  const resolved: number[] = [];
  for (const values of candidates.values()) {
    if (values.length === 1) { resolved.push(values[0]); continue; }
    switch (opts.duplicate_policy ?? "exclude_conflict") {
      case "error": throw new OracleError("ORACLE_DUPLICATE_KEY");
      case "first": resolved.push(values[0]); excluded_duplicate += values.length - 1; break;
      case "max": resolved.push(values.reduce((a, b) => Math.max(a, b))); excluded_duplicate += values.length - 1; break;
      case "exclude_conflict":
        if (new Set(values).size === 1) { resolved.push(values[0]); excluded_duplicate += values.length - 1; }
        else excluded_duplicate += values.length;
        break;
      default: throw new OracleError("ORACLE_UNSUPPORTED_DUP_POLICY");
    }
  }
  const denominator = resolved.length;
  const expected = stations ? stations.size : candidates.size;
  const numerator = resolved.filter((v) => v > (opts.threshold_celsius ?? 30)).length;
  return {
    result_value: denominator ? numerator / denominator : null, numerator, denominator,
    total_input_rows: rows.length, excluded_missing, excluded_quality_flag, excluded_duplicate, excluded_filter,
    coverage_ratio: expected ? denominator / expected : null,
    ...(denominator ? {} : { undefined_reason: "EMPTY_DENOMINATOR" }),
  };
}
