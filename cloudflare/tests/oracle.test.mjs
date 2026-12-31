import test from "node:test";
import assert from "node:assert/strict";
import { genericMetric, ghcnFraction, OracleError } from "../src/oracle.ts";

test("generic aggregates exclude nulls and filters independently", () => {
  const result = genericMetric([{ v: "2", g: "a" }, { v: "8", g: "a" }, { v: "", g: "a" }, { v: 9, g: "b" }],
    { metric_col: "v", agg: "avg", filter_col: "g", filter_value: "a" });
  assert.equal(result.result_value, 5);
  assert.equal(result.excluded_missing, 1);
  assert.equal(result.excluded_filter, 1);
  assert.equal(result.coverage_ratio, 2 / 3);
});
test("GHCN excludes conflicting duplicates and quality flags", () => {
  const row = (station_id, value, qflag = "") => ({ station_id, value, qflag, element: "TMAX", obs_date: "2024-07-15" });
  const result = ghcnFraction([row("A", 325), row("B", 290), row("C", 400), row("C", 410), row("D", 490, "X")],
    { target_date: "2024-07-15" });
  assert.equal(result.result_value, 0.5);
  assert.equal(result.excluded_duplicate, 2);
  assert.equal(result.excluded_quality_flag, 1);
});
test("invalid data fails closed", () => {
  assert.throws(() => genericMetric([{ v: "oops" }], { metric_col: "v", agg: "sum" }), OracleError);
  assert.throws(() => genericMetric([{ v: null }], { metric_col: "v", agg: "sum", null_policy: "error" }), OracleError);
});
