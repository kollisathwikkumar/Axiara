import test from "node:test";
import assert from "node:assert/strict";
import { parseExpr, parseFormula, rational, evalExpr, evalFormula } from "../src/algebra.ts";

test("exact rational evaluation and operator precedence", () => {
  assert.deepEqual(evalExpr(parseExpr("1/3 + 2/3"), {}), rational("1"));
  assert.deepEqual(evalExpr(parseExpr("-2^2"), {}), { n: -4n, d: 1n });
  assert.deepEqual(evalExpr(parseExpr("x^-2"), { x: rational("2") }), { n: 1n, d: 4n });
  assert.equal(evalFormula(parseFormula("(x^2-a^2)/(x-a)=b"),
    { x: rational("1"), a: rational("1"), b: rational("2") }), null);
});
test("Kleene boolean operations preserve undefined", () => {
  assert.equal(evalFormula(parseFormula("FALSE AND 1/0=1"), {}), false);
  assert.equal(evalFormula(parseFormula("TRUE OR 1/0=1"), {}), true);
  assert.equal(evalFormula(parseFormula("NOT (1/0=1)"), {}), null);
  assert.equal(evalFormula(parseFormula("(x + 1) = 3 AND x > 0"), { x: rational("2") }), true);
});
test("reject unsafe grammar, undeclared symbols and excessive degree", () => {
  for (const s of ["eval(x)=1", "x.__class__=1", "x^13=1", "x^12*x^12*x=1", "x=1; DROP TABLE x"]) {
    assert.throws(() => parseFormula(s));
  }
  assert.throws(() => parseFormula("y=1", new Set(["x"])));
});
