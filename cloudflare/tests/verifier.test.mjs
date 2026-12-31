import test from "node:test";
import assert from "node:assert/strict";
import {
  detectMathIntent,
  generateLocalCandidate,
  hasProposedAnswerInPrompt,
  verifyAsk,
  verifyClaim,
} from "../src/verifier.ts";

// Evaluation set covering correct, incorrect, ambiguous, domain-sensitive, and safety cases.
test("evaluation set: correct equivalences proved over reals", () => {
  const correctCases = [
    ["Check 2x + 4 = 0 with answer x = -2"],
    ["Verify x² - 4 = 0", "x^2 = 4"],
    ["Check x / 3 = 2 with answer x = 6"],
    ["Check y + 1 = 3 with answer y = 2"],
    ["Check 3t - 9 = 0 with answer t = 3"],
    ["Check x² = 0 with answer x = 0"],
    ["Check y² = 0 with answer y = 0"],
    ["Check (x - 2)^3 = 0 with answer x = 2"],
    ["Check (x² + 1) * x = 0 with answer x = 0"],
    ["Check x² + 1 = 0 with answer no solution"],
    ["Check x² = 4 with answer x = 2 OR x = -2"],
    ["Check x² = 4 with answer x = ±2"],
    ["Check x² = 4 with answer x = 2, -2"],
    ["Check (x² - 1)/(x - 1) = 2 with answer no solution"],
    ["Check (x² - 4)/(x - 2) = 5 with answer x = 3"],
    ["Check x/x = 1 with answer x != 0"],
    ["Check 1/x = 0 with answer no solution"],
    ["Check 2x > 6 with answer x > 3"],
    ["Check x² < 4 with answer x > -2 AND x < 2"],
    ["Check x² >= 0 with answer all reals"],
    ["Check 1/x > 0 with answer x > 0"],
  ];
  for (const args of correctCases) {
    const r = verifyAsk(args[0], args[1]);
    assert.ok(r, `Expected check result for ${args.join(" | ")}`);
    assert.equal(r.status, "PROVED_SCOPED", `Expected PROVED_SCOPED for ${args.join(" | ")}, got ${r.status} (${r.reason_code})`);
    assert.ok(r.evidence_steps.length > 0);
    assert.ok(r.assumptions.length > 0);
    assert.ok(r.not_established.length > 0);
  }
});

test("evaluation set: incorrect answers disproved with exact evaluation evidence", () => {
  const lost = verifyAsk("Check x² = 4 with answer x = 2");
  assert.equal(lost.status, "DISPROVED");
  assert.deepEqual(lost.witness, { x: "-2" });
  assert.equal(lost.evaluation.failure_kind, "lost_solution");
  assert.equal(lost.evaluation.predicate_lhs, "4");
  assert.equal(lost.evaluation.predicate_rhs, "4");
  assert.equal(lost.evaluation.predicate_value, "true");
  assert.equal(lost.evaluation.candidate_lhs, "-2");
  assert.equal(lost.evaluation.candidate_rhs, "2");
  assert.equal(lost.evaluation.candidate_value, "false");

  const wrong = verifyAsk("Check x = 2 with answer x = 3");
  assert.equal(wrong.status, "DISPROVED");

  const wrongY = verifyAsk("Check y² = 9 with answer y = 3");
  assert.equal(wrongY.status, "DISPROVED");
  assert.deepEqual(wrongY.witness, { y: "-3" });

  // Domain-sensitive spurious root
  const domain = verifyAsk("Check (x² - 1)/(x - 1) = 2 with answer x = 1");
  assert.equal(domain.status, "DISPROVED");
  assert.equal(domain.reason_code, "DOMAIN_VIOLATION");
  assert.deepEqual(domain.witness, { x: "1" });
  assert.equal(domain.evaluation.predicate_value, "undefined");
  assert.match(domain.evaluation.predicate_note, /x - 1 = 0/);

  const xOverX = verifyAsk("Check x/x = 1 with answer x = x");
  assert.equal(xOverX.status, "DISPROVED");
  assert.equal(xOverX.reason_code, "DOMAIN_VIOLATION");
  assert.deepEqual(xOverX.witness, { x: "0" });

  // Irrational root counterexample (exact isolating interval witness)
  const irrational = verifyAsk("Check x² = 2 with answer no solution");
  assert.equal(irrational.status, "DISPROVED");
  assert.equal(irrational.evaluation.is_interval_witness, true);

  const irrationalWrong = verifyAsk("Check x² = 2 with answer x = 1");
  assert.equal(irrationalWrong.status, "DISPROVED");

  const cubicIrr = verifyAsk("Check x^3 - 2 = 0 with answer no solution");
  assert.equal(cubicIrr.status, "DISPROVED");

  const closeRoots = verifyAsk("Check (x^2 - 2)*(x^2 - 3) = 0 with answer x^2 - 2 = 0");
  assert.equal(closeRoots.status, "DISPROVED");

  // Complex-only roots should still match no solution
  const noReal = verifyAsk("Check x^4 + x^2 + 1 = 0 with answer no solution");
  assert.equal(noReal.status, "PROVED_SCOPED");

  // Inequality boundary error
  const ineq = verifyAsk("Check x² <= 4 with answer x > -2 AND x < 2");
  assert.equal(ineq.status, "DISPROVED");
});

test("evaluation set: ambiguous, parameterized, and domain-zero-exponent stay UNKNOWN", () => {
  const param = verifyAsk("Check (x² - a²)/(x-a) = b with answer x = b-a");
  assert.equal(param.status, "UNKNOWN");
  assert.equal(param.reason_code, "PARAMETERS_NOT_SUPPORTED");

  const mismatch = verifyAsk("Check y + 1 = 3 with answer x = 2");
  assert.equal(mismatch.status, "UNKNOWN");
  assert.equal(mismatch.reason_code, "VARIABLE_MISMATCH");

  const zeroExp = verifyAsk("Check x^0 = 1 with answer x = x");
  assert.equal(zeroExp.status, "UNKNOWN");
  assert.equal(zeroExp.reason_code, "ZERO_EXPONENT_DOMAIN");
});

test("math intent detection and independent local candidate generation", () => {
  const intent1 = detectMathIntent("Solve x + 1 = 3");
  assert.ok(intent1?.parse_ok);
  assert.equal(intent1.variable, "x");
  const cand1 = generateLocalCandidate(intent1.predicate, intent1.variable);
  assert.equal(cand1.candidate, "x = 2");
  assert.equal(verifyClaim(intent1.predicate, cand1.candidate, { candidate_source: "local_solver" }).status, "PROVED_SCOPED");

  const intent2 = detectMathIntent("Solve for y: 2y - 6 = 0");
  assert.ok(intent2?.parse_ok);
  assert.equal(intent2.variable, "y");
  const cand2 = generateLocalCandidate(intent2.predicate, intent2.variable);
  assert.equal(verifyClaim(intent2.predicate, cand2.candidate, { candidate_source: "local_solver" }).status, "PROVED_SCOPED");

  const intent3 = detectMathIntent("Solve (x² - 1)/(x - 1) = 2");
  const cand3 = generateLocalCandidate(intent3.predicate, intent3.variable);
  assert.equal(cand3.candidate, "FALSE");
  assert.equal(verifyClaim(intent3.predicate, cand3.candidate, { candidate_source: "local_solver" }).status, "PROVED_SCOPED");

  assert.equal(detectMathIntent("Explain gravity"), null);
  assert.equal(detectMathIntent("Hello!"), null);
  assert.equal(detectMathIntent("Solve sin(x) = 1").parse_ok, false);
});

test("rejects malformed and executable input", () => {
  assert.equal(verifyAsk("Check eval(x) = 2 with answer x = 2"), null);
  assert.equal(verifyAsk("hello"), null);
  assert.equal(verifyAsk("Check x^1.00000000000000001 = 2", "x = 2"), null);
});

test("detects embedded proposed answers and verifies comma/domain-suffix forms", () => {
  assert.equal(hasProposedAnswerInPrompt("Check x^2 = 4 with answer x = 2"), true);
  assert.equal(hasProposedAnswerInPrompt("Check x^2 = 4, answer: x = 2"), true);
  assert.equal(hasProposedAnswerInPrompt("Solve x^2 = 4\nProposed answer:\nIf x > 0 then x = 2"), true);
  assert.equal(hasProposedAnswerInPrompt("Solve x + 1 = 3"), false);
  assert.equal(hasProposedAnswerInPrompt("What is the answer to x^2 = 4?"), false);

  const realSuffix = verifyAsk("Check x^2 = 4 over the real numbers", "x = 2");
  assert.equal(realSuffix?.status, "DISPROVED");
  assert.equal(realSuffix?.candidate_source, "user");

  const comma = verifyAsk("Check x^2 = 4, answer: x = 2");
  assert.equal(comma?.status, "DISPROVED");
  assert.equal(comma?.candidate_source, "user");
});
