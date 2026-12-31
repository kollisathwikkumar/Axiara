import { evalExpr, evalFormula, parseFormula, type Expr, type Formula, type Rational } from "./algebra.ts";

export const CHECKER = "workers-algebra-v2";
export type Verdict = "PROVED_SCOPED" | "DISPROVED" | "UNKNOWN";

export interface EvaluationTrace {
  assignment: Record<string, string>;
  predicate_expr: string;
  predicate_lhs?: string | null;
  predicate_rhs?: string | null;
  predicate_op?: string | null;
  predicate_value: "true" | "false" | "undefined";
  predicate_note?: string | null;
  candidate_expr: string;
  candidate_lhs?: string | null;
  candidate_rhs?: string | null;
  candidate_op?: string | null;
  candidate_value: "true" | "false" | "undefined";
  candidate_note?: string | null;
  failure_kind: "lost_solution" | "spurious_solution" | "domain_violation" | "mismatch";
  is_interval_witness?: boolean;
}

export interface ExplanationData {
  original_claim: string;
  proposed_answer: string;
  variable: string | null;
  evidence_steps: string[];
  conclusion: string;
  assumptions: string[];
  not_established: string;
  evaluation?: EvaluationTrace | null;
}

export interface CheckResult {
  status: Verdict;
  reason_code: string;
  predicate: string;
  candidate: string;
  variable: string;
  witness?: Record<string, string>;
  checker_version: string;
  candidate_source?: "user" | "local_solver" | "llm_proposed";
  assumptions: string[];
  domain_constraints: string[];
  evidence_steps: string[];
  evaluation?: EvaluationTrace | null;
  not_established: string;
  explanation: ExplanationData;
}

export interface MathIntent {
  predicate: string;
  variable: string;
  parameters: string[];
  parse_ok: boolean;
  raw_formula: string;
}

type Poly = Rational[]; // ascending powers: p[i] is coeff of v^i
type RatFunc = { num: Poly; den: Poly };

const MAX_DEGREE = 12;
const MAX_BITS = 1024;
const MAX_STURM_ITERS = 64;
const MAX_RRT_CANDIDATES = 256;

const ZERO: Rational = { n: 0n, d: 1n };
const ONE: Rational = { n: 1n, d: 1n };

function absBig(x: bigint): bigint {
  return x < 0n ? -x : x;
}

function gcdBig(a: bigint, b: bigint): bigint {
  let x = absBig(a);
  let y = absBig(b);
  while (y !== 0n) {
    const r = x % y;
    x = y;
    y = r;
  }
  return x;
}

function lcmBig(a: bigint, b: bigint): bigint {
  if (a === 0n || b === 0n) return 0n;
  return absBig((a / gcdBig(a, b)) * b);
}

function bitLen(x: bigint): number {
  return absBig(x).toString(2).length;
}

function q(n: bigint, d = 1n): Rational {
  if (d === 0n) throw new Error("DIVISION_BY_ZERO");
  if (n === 0n) return ZERO;
  if (bitLen(n) > MAX_BITS || bitLen(d) > MAX_BITS) throw new Error("POLYNOMIAL_LIMIT");
  const g = gcdBig(n, d);
  const sign = d < 0n ? -1n : 1n;
  return { n: (sign * n) / g, d: (sign * d) / g };
}

const rAdd = (a: Rational, b: Rational): Rational => q(a.n * b.d + b.n * a.d, a.d * b.d);
const rSub = (a: Rational, b: Rational): Rational => q(a.n * b.d - b.n * a.d, a.d * b.d);
const rMul = (a: Rational, b: Rational): Rational => q(a.n * b.n, a.d * b.d);
const rDiv = (a: Rational, b: Rational): Rational => q(a.n * b.d, a.d * b.n);
const rNeg = (a: Rational): Rational => (a.n === 0n ? ZERO : { n: -a.n, d: a.d });
const rCmp = (a: Rational, b: Rational): number => {
  const diff = a.n * b.d - b.n * a.d;
  return diff < 0n ? -1 : diff > 0n ? 1 : 0;
};
const rEq = (a: Rational, b: Rational): boolean => a.n === b.n && a.d === b.d;
const rSign = (a: Rational): number => (a.n < 0n ? -1 : a.n > 0n ? 1 : 0);

function displayRational(r: Rational): string {
  return r.d === 1n ? String(r.n) : `${r.n}/${r.d}`;
}

function trimPoly(p: Poly): Poly {
  const out = [...p];
  while (out.length > 1 && out[out.length - 1].n === 0n) out.pop();
  if (out.length - 1 > MAX_DEGREE) throw new Error("POLYNOMIAL_LIMIT");
  return out;
}

function degPoly(p: Poly): number {
  return p.length === 1 && p[0].n === 0n ? -1 : p.length - 1;
}

function isZeroPoly(p: Poly): boolean {
  return p.length === 1 && p[0].n === 0n;
}

function isConstPoly(p: Poly): boolean {
  return p.length === 1;
}

function pAdd(a: Poly, b: Poly): Poly {
  const len = Math.max(a.length, b.length);
  return trimPoly(Array.from({ length: len }, (_, i) => rAdd(a[i] ?? ZERO, b[i] ?? ZERO)));
}

function pSub(a: Poly, b: Poly): Poly {
  const len = Math.max(a.length, b.length);
  return trimPoly(Array.from({ length: len }, (_, i) => rSub(a[i] ?? ZERO, b[i] ?? ZERO)));
}

function pScale(a: Poly, s: Rational): Poly {
  if (s.n === 0n) return [ZERO];
  return trimPoly(a.map((c) => rMul(c, s)));
}

function pMul(a: Poly, b: Poly): Poly {
  if (isZeroPoly(a) || isZeroPoly(b)) return [ZERO];
  if (degPoly(a) + degPoly(b) > MAX_DEGREE) throw new Error("POLYNOMIAL_LIMIT");
  const c = Array.from({ length: a.length + b.length - 1 }, () => ZERO);
  for (let i = 0; i < a.length; i++) {
    if (a[i].n === 0n) continue;
    for (let j = 0; j < b.length; j++) {
      if (b[j].n === 0n) continue;
      c[i + j] = rAdd(c[i + j], rMul(a[i], b[j]));
    }
  }
  return trimPoly(c);
}

function pPow(a: Poly, exp: number): Poly {
  if (exp < 0 || exp > MAX_DEGREE) throw new Error("POLYNOMIAL_LIMIT");
  let out: Poly = [ONE];
  for (let i = 0; i < exp; i++) out = pMul(out, a);
  return out;
}

function pMonic(a: Poly): Poly {
  if (isZeroPoly(a)) return [ZERO];
  const lc = a[a.length - 1];
  return pScale(a, rDiv(ONE, lc));
}

function pPrimitive(a: Poly): Poly {
  if (isZeroPoly(a)) return [ZERO];
  let denLcm = 1n;
  for (const c of a) denLcm = lcmBig(denLcm, c.d);
  const ints = a.map((c) => c.n * (denLcm / c.d));
  let content = 0n;
  for (const v of ints) content = gcdBig(content, v);
  if (content === 0n) return [ZERO];
  const lead = ints[ints.length - 1];
  const sign = lead < 0n ? -1n : 1n;
  return ints.map((v) => q((sign * v) / content, 1n));
}

function pPosPrimitive(a: Poly): Poly {
  if (isZeroPoly(a)) return [ZERO];
  let denLcm = 1n;
  for (const c of a) denLcm = lcmBig(denLcm, c.d);
  const ints = a.map((c) => c.n * (denLcm / c.d));
  let content = 0n;
  for (const v of ints) content = gcdBig(content, v);
  if (content === 0n) return [ZERO];
  // Preserve sign strictly — required for Sturm sequence sign variations!
  return ints.map((v) => q(v / content, 1n));
}

function pDivMod(a: Poly, b: Poly): { q: Poly; r: Poly } {
  if (isZeroPoly(b)) throw new Error("DIVISION_BY_ZERO");
  let rem = trimPoly(a);
  const db = degPoly(b);
  const lcB = b[b.length - 1];
  if (degPoly(rem) < db) return { q: [ZERO], r: rem };
  const quot = Array.from({ length: degPoly(rem) - db + 1 }, () => ZERO);
  while (degPoly(rem) >= db) {
    const shift = degPoly(rem) - db;
    const factor = rDiv(rem[rem.length - 1], lcB);
    quot[shift] = factor;
    for (let i = 0; i <= db; i++) {
      rem[shift + i] = rSub(rem[shift + i], rMul(factor, b[i]));
    }
    rem = trimPoly(rem);
  }
  return { q: trimPoly(quot), r: rem };
}

function pGcd(a: Poly, b: Poly): Poly {
  let x = pPrimitive(a);
  let y = pPrimitive(b);
  while (!isZeroPoly(y)) {
    const r = pDivMod(x, y).r;
    x = y;
    y = isZeroPoly(r) ? [ZERO] : pPrimitive(r);
  }
  return isZeroPoly(x) ? [ZERO] : pPrimitive(x);
}

function pDeriv(a: Poly): Poly {
  if (a.length <= 1) return [ZERO];
  return trimPoly(a.slice(1).map((c, i) => rMul(c, q(BigInt(i + 1)))));
}

function pSqf(a: Poly): Poly {
  if (isZeroPoly(a)) return [ZERO];
  if (isConstPoly(a)) return [ONE];
  const g = pGcd(a, pDeriv(a));
  const sq = pDivMod(a, g).q;
  return pPrimitive(sq);
}

function pEval(a: Poly, x: Rational): Rational {
  let acc = ZERO;
  for (let i = a.length - 1; i >= 0; i--) {
    acc = rAdd(rMul(acc, x), a[i]);
  }
  return acc;
}

function pFormat(p: Poly, variable: string): string {
  if (isZeroPoly(p)) return "0";
  const parts: string[] = [];
  for (let i = p.length - 1; i >= 0; i--) {
    const c = p[i];
    if (c.n === 0n) continue;
    const neg = c.n < 0n;
    const absC: Rational = { n: absBig(c.n), d: c.d };
    const coeffStr = displayRational(absC);
    let term: string;
    if (i === 0) term = coeffStr;
    else if (i === 1) term = rEq(absC, ONE) ? variable : `${coeffStr}*${variable}`;
    else term = rEq(absC, ONE) ? `${variable}^${i}` : `${coeffStr}*${variable}^${i}`;
    if (parts.length === 0) parts.push(neg ? `-${term}` : term);
    else parts.push(neg ? ` - ${term}` : ` + ${term}`);
  }
  return parts.join("");
}

function pProportional(a: Poly, b: Poly): boolean {
  if (a.length !== b.length) return false;
  if (isZeroPoly(a) && isZeroPoly(b)) return true;
  if (isZeroPoly(a) || isZeroPoly(b)) return false;
  const x = a[a.length - 1];
  const y = b[b.length - 1];
  return a.every((v, i) => {
    const l = rMul(v, y);
    const r = rMul(b[i], x);
    return rEq(l, r);
  });
}

function pDivides(divisor: Poly, dividend: Poly): boolean {
  if (isZeroPoly(divisor)) return false;
  return isZeroPoly(pDivMod(dividend, divisor).r);
}

// Cauchy root bound: every real root r satisfies |r| < bound (strictly integer >= 1).
function cauchyBound(p: Poly): Rational {
  if (degPoly(p) <= 0) return ONE;
  const lc = absBig(p[p.length - 1].n);
  const lcd = p[p.length - 1].d;
  let maxRatio = 0n;
  for (let i = 0; i < p.length - 1; i++) {
    const num = absBig(p[i].n) * lcd;
    const den = p[i].d * lc;
    const ceilDiv = (num + den - 1n) / den;
    if (ceilDiv > maxRatio) maxRatio = ceilDiv;
  }
  return q(maxRatio + 1n);
}

function signChanges(vals: number[]): number {
  let prev = 0;
  let changes = 0;
  for (const s of vals) {
    if (s === 0) continue;
    if (prev !== 0 && prev !== s) changes++;
    prev = s;
  }
  return changes;
}

function sturmSequence(p: Poly): Poly[] {
  const f0 = pSqf(p);
  if (degPoly(f0) <= 0) return [f0];
  const seq: Poly[] = [f0, pPosPrimitive(pDeriv(f0))];
  while (degPoly(seq[seq.length - 1]) > 0) {
    const prev = seq[seq.length - 2];
    const curr = seq[seq.length - 1];
    const rem = pDivMod(prev, curr).r;
    if (isZeroPoly(rem)) break;
    // Negate remainder while preserving its true sign (never normalize leading sign!).
    const negRem = pScale(pPosPrimitive(rem), q(-1n));
    seq.push(negRem);
    if (seq.length > MAX_DEGREE + 3) throw new Error("SOLVER_LIMIT");
  }
  return seq;
}

function sturmSignsAt(seq: Poly[], x: Rational): number[] {
  return seq.map((p) => rSign(pEval(p, x)));
}

function sturmSignsAtInf(seq: Poly[], positive: boolean): number[] {
  return seq.map((p) => {
    const d = degPoly(p);
    if (d <= 0) return rSign(p[0]);
    const lcSign = rSign(p[d]);
    return positive || d % 2 === 0 ? lcSign : -lcSign;
  });
}

function sturmCountAll(p: Poly): number {
  const sq = pSqf(p);
  if (degPoly(sq) <= 0) return 0;
  const seq = sturmSequence(sq);
  const vNeg = signChanges(sturmSignsAtInf(seq, false));
  const vPos = signChanges(sturmSignsAtInf(seq, true));
  return vNeg - vPos;
}

// Count distinct real roots of square-free p strictly in (a, b). Assumes p(a) != 0 and p(b) != 0.
function sturmCountOpen(seq: Poly[], a: Rational, b: Rational): number {
  const va = signChanges(sturmSignsAt(seq, a));
  const vb = signChanges(sturmSignsAt(seq, b));
  return va - vb;
}

function divisorsBig(n: bigint): bigint[] {
  const absN = absBig(n);
  if (absN === 0n) return [1n];
  if (absN > 1_000_000n) return []; // Bound divisor enumeration safely
  const out: bigint[] = [];
  for (let i = 1n; i * i <= absN; i++) {
    if (absN % i === 0n) {
      out.push(i);
      if (i * i !== absN) out.push(absN / i);
      if (out.length > 64) return [];
    }
  }
  return out;
}

// Find exact rational roots of a polynomial using Rational Root Theorem (bounded).
function rationalRoots(p: Poly): Rational[] {
  if (degPoly(p) <= 0) return [];
  const prim = pPrimitive(p);
  const roots: Rational[] = [];
  let work = prim;
  if (work[0].n === 0n) {
    roots.push(ZERO);
    while (work[0].n === 0n && work.length > 1) work = work.slice(1);
    work = trimPoly(work);
  }
  if (degPoly(work) === 1) {
    roots.push(rNeg(rDiv(work[0], work[1])));
    return roots;
  }
  if (degPoly(work) === 2) {
    // Exact integer square check on discriminant
    const [c, b, a] = work;
    const disc = rSub(rMul(b, b), rMul(q(4n), rMul(a, c)));
    if (disc.n === 0n) {
      roots.push(rDiv(rNeg(b), rMul(q(2n), a)));
      return roots;
    }
    if (disc.n > 0n) {
      const sn = sqrtExactBig(disc.n);
      const sd = sqrtExactBig(disc.d);
      if (sn !== null && sd !== null) {
        const s = q(sn, sd);
        const r1 = rDiv(rSub(rNeg(b), s), rMul(q(2n), a));
        const r2 = rDiv(rAdd(rNeg(b), s), rMul(q(2n), a));
        roots.push(r1, r2);
      }
    }
    return roots;
  }
  if (degPoly(work) <= 0) return roots;
  const pDivs = divisorsBig(work[0].n);
  const qDivs = divisorsBig(work[work.length - 1].n);
  if (!pDivs.length || !qDivs.length) return roots;
  const seen = new Set<string>();
  let checked = 0;
  for (const pn of pDivs) {
    for (const qd of qDivs) {
      for (const sgn of [1n, -1n]) {
        if (++checked > MAX_RRT_CANDIDATES) return roots;
        const cand = q(sgn * pn, qd);
        const key = displayRational(cand);
        if (seen.has(key)) continue;
        seen.add(key);
        if (pEval(work, cand).n === 0n) {
          roots.push(cand);
        }
      }
    }
  }
  return roots;
}

function sqrtExactBig(n: bigint): bigint | null {
  if (n < 0n) return null;
  if (n === 0n || n === 1n) return n;
  let lo = 1n;
  let hi = n;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1n;
    const sq = mid * mid;
    if (sq === n) return mid;
    if (sq < n) lo = mid + 1n;
    else hi = mid - 1n;
  }
  return null;
}

type RootInterval = {
  poly: Poly; // square-free factor owning this unique root
  lo: Rational;
  hi: Rational;
  exact: Rational | null; // non-null if exact rational root
};

function gcdFreeBasis(polys: Poly[]): Poly[] {
  let basis: Poly[] = [];
  for (const raw of polys) {
    let f = pSqf(raw);
    if (degPoly(f) <= 0) continue;
    const next: Poly[] = [];
    for (const g of basis) {
      if (degPoly(f) <= 0) {
        next.push(g);
        continue;
      }
      const d = pGcd(f, g);
      if (degPoly(d) > 0) {
        const gRest = pPrimitive(pDivMod(g, d).q);
        if (degPoly(gRest) > 0) next.push(gRest);
        next.push(pPrimitive(d));
        f = pPrimitive(pDivMod(f, d).q);
      } else {
        next.push(g);
      }
    }
    if (degPoly(f) > 0) next.push(pPrimitive(f));
    basis = next;
  }
  return basis;
}

function isolatePolyRoots(poly: Poly): RootInterval[] {
  let work = pSqf(poly);
  if (degPoly(work) <= 0) return [];
  const out: RootInterval[] = [];

  // Pull out exact rational roots first for crisp exact point witnesses
  const rRoots = rationalRoots(work);
  for (const r of rRoots) {
    const lin = [rNeg(r), ONE];
    if (pDivides(lin, work)) {
      out.push({ poly: lin, lo: r, hi: r, exact: r });
      work = pPrimitive(pDivMod(work, lin).q);
    }
  }
  if (degPoly(work) <= 0) return out;

  // Remaining factor has only irrational roots; isolate with Sturm bisection
  const bound = cauchyBound(work);
  const seq = sturmSequence(work);
  const total = sturmCountOpen(seq, rNeg(bound), bound);
  if (total === 0) return out;

  const stack: Array<{ lo: Rational; hi: Rational; count: number; depth: number }> = [
    { lo: rNeg(bound), hi: bound, count: total, depth: 0 },
  ];
  while (stack.length) {
    const item = stack.pop()!;
    if (item.count === 0) continue;
    if (item.count === 1) {
      out.push({ poly: work, lo: item.lo, hi: item.hi, exact: null });
      continue;
    }
    if (item.depth >= MAX_STURM_ITERS) throw new Error("SOLVER_LIMIT");
    const mid = rDiv(rAdd(item.lo, item.hi), q(2n));
    // Note: work is irreducible-over-rationals-checked? No, might have rational roots skipped by bound.
    if (pEval(work, mid).n === 0n) {
      const lin = [rNeg(mid), ONE];
      out.push({ poly: lin, lo: mid, hi: mid, exact: mid });
      work = pPrimitive(pDivMod(work, lin).q);
      // Recurse safely by re-isolating remaining factor
      return [...out, ...isolatePolyRoots(work)];
    }
    const leftCount = sturmCountOpen(seq, item.lo, mid);
    const rightCount = item.count - leftCount;
    stack.push({ lo: mid, hi: item.hi, count: rightCount, depth: item.depth + 1 });
    stack.push({ lo: item.lo, hi: mid, count: leftCount, depth: item.depth + 1 });
  }
  return out;
}

function refineInterval(iv: RootInterval): RootInterval {
  if (iv.exact !== null) return iv;
  const mid = rDiv(rAdd(iv.lo, iv.hi), q(2n));
  const valMid = pEval(iv.poly, mid);
  if (valMid.n === 0n) {
    return { poly: [rNeg(mid), ONE], lo: mid, hi: mid, exact: mid };
  }
  const sLo = rSign(pEval(iv.poly, iv.lo));
  if (sLo === 0) return { poly: [rNeg(iv.lo), ONE], lo: iv.lo, hi: iv.lo, exact: iv.lo };
  const sMid = rSign(valMid);
  if (sLo * sMid < 0) return { ...iv, hi: mid };
  return { ...iv, lo: mid };
}

function intervalsOverlap(a: RootInterval, b: RootInterval): boolean {
  if (a.exact !== null && b.exact !== null) return rEq(a.exact, b.exact);
  if (a.exact !== null) return rCmp(b.lo, a.exact) <= 0 && rCmp(a.exact, b.hi) <= 0;
  if (b.exact !== null) return rCmp(a.lo, b.exact) <= 0 && rCmp(b.exact, a.hi) <= 0;
  // Open intervals (a.lo, a.hi) and (b.lo, b.hi) overlap iff a.lo < b.hi && b.lo < a.hi
  // Refine until strictly separated (a.hi < b.lo or b.hi < a.lo) so gap holds an interior rational!
  return rCmp(a.hi, b.lo) >= 0 && rCmp(b.hi, a.lo) >= 0;
}

// Isolate all distinct real roots of all polynomials into strictly separated ordered intervals.
function isolateAllRoots(polys: Poly[]): RootInterval[] {
  const basis = gcdFreeBasis(polys);
  const all: RootInterval[] = [];
  for (const b of basis) {
    all.push(...isolatePolyRoots(b));
  }
  // Refine until all intervals are strictly disjoint (with room for sample points between them)
  let guard = 0;
  while (true) {
    all.sort((a, b) => {
      const ca = rCmp(a.lo, b.lo);
      return ca !== 0 ? ca : rCmp(a.hi, b.hi);
    });
    let overlap = false;
    for (let i = 0; i < all.length; i++) {
      for (let j = i + 1; j < all.length; j++) {
        if (intervalsOverlap(all[i], all[j])) {
          overlap = true;
          if (all[i].exact === null) all[i] = refineInterval(all[i]);
          if (all[j].exact === null) all[j] = refineInterval(all[j]);
        }
      }
    }
    if (!overlap) break;
    if (++guard > MAX_STURM_ITERS) throw new Error("SOLVER_LIMIT");
  }
  return all;
}

// Convert AST expression to exact rational function num/den while recording ALL denominator polynomials.
function exprToRatFunc(e: Expr, variable: string, denoms: Poly[]): RatFunc {
  if (e.kind === "num") {
    const v = evalExpr(e, {});
    if (!v) throw new Error("UNSUPPORTED");
    return { num: [v], den: [ONE] };
  }
  if (e.kind === "var") {
    if (e.name !== variable) throw new Error("PARAMETER");
    return { num: [ZERO, ONE], den: [ONE] };
  }
  if (e.kind === "unary") {
    const inner = exprToRatFunc(e.value, variable, denoms);
    return e.op === "-" ? { num: pScale(inner.num, q(-1n)), den: inner.den } : inner;
  }
  const a = exprToRatFunc(e.left, variable, denoms);
  const b = exprToRatFunc(e.right, variable, denoms);
  if (e.op === "+" || e.op === "-") {
    const num = e.op === "+" ? pAdd(pMul(a.num, b.den), pMul(b.num, a.den)) : pSub(pMul(a.num, b.den), pMul(b.num, a.den));
    const den = pMul(a.den, b.den);
    if (degPoly(den) > 0) denoms.push(pPrimitive(den));
    return { num: isZeroPoly(num) ? [ZERO] : num, den };
  }
  if (e.op === "*") {
    const num = pMul(a.num, b.num);
    const den = pMul(a.den, b.den);
    return { num, den };
  }
  if (e.op === "/") {
    if (isZeroPoly(b.num)) throw new Error("DOMAIN_ZERO_DIVISOR");
    if (degPoly(b.num) > 0) denoms.push(pPrimitive(b.num));
    const num = pMul(a.num, b.den);
    const den = pMul(a.den, b.num);
    return { num, den };
  }
  // Power ^
  if (!isConstPoly(b.num) || !isConstPoly(b.den)) throw new Error("DOMAIN");
  const expRat = rDiv(b.num[0], b.den[0]);
  if (expRat.d !== 1n) throw new Error("DOMAIN");
  const exp = Number(expRat.n);
  if (exp === 0) {
    // Do not cancel variable bases raised to 0: evaluator treats 0^0 as undefined.
    if (degPoly(a.num) > 0 || degPoly(a.den) > 0) throw new Error("ZERO_EXPONENT_DOMAIN");
    if (isZeroPoly(a.num)) throw new Error("DOMAIN_ZERO_TO_ZERO");
    return { num: [ONE], den: [ONE] };
  }
  if (exp > 0) {
    return { num: pPow(a.num, exp), den: pPow(a.den, exp) };
  }
  // Negative integer exponent
  if (isZeroPoly(a.num)) throw new Error("DOMAIN_ZERO_DIVISOR");
  if (degPoly(a.num) > 0) denoms.push(pPrimitive(a.num));
  return { num: pPow(a.den, -exp), den: pPow(a.num, -exp) };
}

function collectSymbolsExpr(e: Expr, out: Set<string>): void {
  if (e.kind === "var") out.add(e.name);
  else if (e.kind === "unary") collectSymbolsExpr(e.value, out);
  else if (e.kind === "binary") {
    collectSymbolsExpr(e.left, out);
    collectSymbolsExpr(e.right, out);
  }
}

function collectSymbolsFormula(f: Formula, out: Set<string> = new Set()): Set<string> {
  if (f.kind === "cmp") {
    collectSymbolsExpr(f.left, out);
    collectSymbolsExpr(f.right, out);
  } else if (f.kind === "not") {
    collectSymbolsFormula(f.value, out);
  } else if (f.kind === "logic") {
    collectSymbolsFormula(f.left, out);
    collectSymbolsFormula(f.right, out);
  }
  return out;
}

function collectDenomExprs(e: Expr, out: Expr[]): void {
  if (e.kind === "unary") {
    collectDenomExprs(e.value, out);
  } else if (e.kind === "binary") {
    collectDenomExprs(e.left, out);
    collectDenomExprs(e.right, out);
    if (e.op === "/") out.push(e.right);
    if (e.op === "^" && e.right.kind === "num") {
      const val = Number(e.right.value);
      if (Number.isFinite(val) && val < 0) out.push(e.left);
    }
  }
}

function collectDenomExprsFormula(f: Formula, out: Expr[] = []): Expr[] {
  if (f.kind === "cmp") {
    collectDenomExprs(f.left, out);
    collectDenomExprs(f.right, out);
  } else if (f.kind === "not") {
    collectDenomExprsFormula(f.value, out);
  } else if (f.kind === "logic") {
    collectDenomExprsFormula(f.left, out);
    collectDenomExprsFormula(f.right, out);
  }
  return out;
}

function hasZeroExponentOnVar(e: Expr): boolean {
  if (e.kind === "unary") return hasZeroExponentOnVar(e.value);
  if (e.kind === "binary") {
    if (e.op === "^" && e.right.kind === "num") {
      const v = evalExpr(e.right, {});
      if (v && v.n === 0n) {
        const syms = new Set<string>();
        collectSymbolsExpr(e.left, syms);
        if (syms.size > 0) return true;
      }
    }
    return hasZeroExponentOnVar(e.left) || hasZeroExponentOnVar(e.right);
  }
  return false;
}

function formulaHasZeroExponentOnVar(f: Formula): boolean {
  if (f.kind === "cmp") return hasZeroExponentOnVar(f.left) || hasZeroExponentOnVar(f.right);
  if (f.kind === "not") return formulaHasZeroExponentOnVar(f.value);
  if (f.kind === "logic") return formulaHasZeroExponentOnVar(f.left) || formulaHasZeroExponentOnVar(f.right);
  return false;
}

function formatExpr(e: Expr): string {
  if (e.kind === "num") return e.value;
  if (e.kind === "var") return e.name;
  if (e.kind === "unary") return `${e.op}${e.value.kind === "binary" ? `(${formatExpr(e.value)})` : formatExpr(e.value)}`;
  const l = e.left.kind === "binary" && (e.op === "*" || e.op === "/" || e.op === "^") ? `(${formatExpr(e.left)})` : formatExpr(e.left);
  const r = e.right.kind === "binary" && (e.op === "*" || e.op === "/" || e.op === "^" || e.op === "-") ? `(${formatExpr(e.right)})` : formatExpr(e.right);
  return e.op === "^" ? `${l}^${r}` : `${l} ${e.op} ${r}`;
}

function normalizeMath(s: string): string {
  return s
    .replace(/²/g, "^2")
    .replace(/³/g, "^3")
    .replace(/⁴/g, "^4")
    .replace(/[−–—]/g, "-")
    .replace(/[×·]/g, "*")
    .replace(/÷/g, "/")
    .replace(/≠/g, "!=")
    .replace(/≤/g, "<=")
    .replace(/≥/g, ">=")
    .replace(/\band\b/gi, "AND")
    .replace(/\bor\b/gi, "OR")
    .replace(/\bnot\b/gi, "NOT")
    .replace(/(\d)([A-DF-Za-df-z])/g, "$1*$2")
    .trim();
}

function normalizeCandidateText(raw: string, variable: string): string {
  const s = normalizeMath(raw).replace(/[?.;]+$/g, "").trim();
  const low = s.toLowerCase();
  if (/^(?:no\s+(?:real\s+)?solutions?|none|empty(?:\s+set)?|∅|impossible|unsolvable|false)$/.test(low)) {
    return "FALSE";
  }
  if (/^(?:all\s+real(?:s|\s+numbers)?|every\s+real(?:\s+number)?|any\s+real(?:\s+number)?|ℝ|true)$/.test(low)) {
    return "TRUE";
  }
  // Handle `x = ±2` or `±2`
  const pmMatch = new RegExp(`^(?:${variable}\\s*=\\s*)?±\\s*(.+)$`).exec(s);
  if (pmMatch) {
    const val = pmMatch[1].trim();
    return `${variable} = ${val} OR ${variable} = -(${val})`;
  }
  // Handle `x = 2, -2` or `x = 2, x = -2`
  if (s.includes(",") && !s.includes("(")) {
    const parts = s.split(",").map((p) => p.trim()).filter(Boolean);
    if (parts.length >= 2) {
      const normalized = parts.map((p) => {
        if (/^[A-Za-z][A-Za-z0-9_]*\s*(?:=|!=|<|<=|>|>=)/.test(p)) return p;
        return `${variable} = ${p}`;
      });
      return normalized.join(" OR ");
    }
  }
  // Handle shorthand `x = 2 OR -2`
  if (/\bOR\b/.test(s) && !s.includes("(")) {
    const parts = s.split(/\s+OR\s+/).map((p) => p.trim()).filter(Boolean);
    if (parts.length >= 2 && parts.some((p) => /^[A-Za-z][A-Za-z0-9_]*\s*=/.test(p))) {
      const normalized = parts.map((p) =>
        /^[A-Za-z][A-Za-z0-9_]*\s*(?:=|!=|<|<=|>|>=)/.test(p) ? p : `${variable} = ${p}`,
      );
      return normalized.join(" OR ");
    }
  }
  try {
    parseFormula(s);
    return s;
  } catch {
    return `${variable} = ${s}`;
  }
}

function pickVariable(symbols: Set<string>, preferred?: Set<string>): string {
  if (preferred && preferred.size === 1) {
    const only = Array.from(preferred)[0];
    if (symbols.has(only)) return only;
  }
  for (const name of ["x", "y", "t", "z", "n"]) {
    if (symbols.has(name)) return name;
  }
  const ordered = Array.from(symbols).sort();
  return ordered[0] ?? "x";
}

// Collect all critical polynomials (numerators & denominators of every atomic comparison).
function collectCriticalPolys(f: Formula, variable: string, out: Poly[], denoms: Poly[]): void {
  if (f.kind === "bool") return;
  if (f.kind === "not") {
    collectCriticalPolys(f.value, variable, out, denoms);
    return;
  }
  if (f.kind === "logic") {
    collectCriticalPolys(f.left, variable, out, denoms);
    collectCriticalPolys(f.right, variable, out, denoms);
    return;
  }
  const l = exprToRatFunc(f.left, variable, denoms);
  const r = exprToRatFunc(f.right, variable, denoms);
  const diffNum = pSub(pMul(l.num, r.den), pMul(r.num, l.den));
  const diffDen = pMul(l.den, r.den);
  if (degPoly(diffNum) > 0) out.push(pPrimitive(diffNum));
  if (degPoly(diffDen) > 0) out.push(pPrimitive(diffDen));
  if (degPoly(l.den) > 0) out.push(pPrimitive(l.den));
  if (degPoly(r.den) > 0) out.push(pPrimitive(r.den));
}

// Exact sign of a rational function at an isolated root of `iv.poly` (returns null if denominator = 0).
function ratFuncSignAtRoot(rf: RatFunc, iv: RootInterval): number | null {
  let numSign: number;
  let denSign: number;
  if (iv.exact !== null) {
    numSign = rSign(pEval(rf.num, iv.exact));
    denSign = rSign(pEval(rf.den, iv.exact));
  } else {
    if (pDivides(iv.poly, rf.den)) return null;
    if (pDivides(iv.poly, rf.num)) numSign = 0;
    else {
      const sLo = rSign(pEval(rf.num, iv.lo));
      const sHi = rSign(pEval(rf.num, iv.hi));
      if (sLo === 0 || sLo !== sHi) throw new Error("SOLVER_LIMIT");
      numSign = sLo;
    }
    const dLo = rSign(pEval(rf.den, iv.lo));
    const dHi = rSign(pEval(rf.den, iv.hi));
    if (dLo === 0 || dLo !== dHi) throw new Error("SOLVER_LIMIT");
    denSign = dLo;
  }
  if (denSign === 0) return null;
  return numSign * denSign;
}

// Exact Kleene truth value of a formula at an isolated irrational root `iv` (using exact polynomial division + sign).
function evalFormulaAtRoot(f: Formula, variable: string, iv: RootInterval): boolean | null {
  if (f.kind === "bool") return f.value;
  if (f.kind === "not") {
    const v = evalFormulaAtRoot(f.value, variable, iv);
    return v === null ? null : !v;
  }
  if (f.kind === "logic") {
    const l = evalFormulaAtRoot(f.left, variable, iv);
    const r = evalFormulaAtRoot(f.right, variable, iv);
    if (f.op === "AND") return l === false || r === false ? false : l === true && r === true ? true : null;
    return l === true || r === true ? true : l === false && r === false ? false : null;
  }
  const denoms: Poly[] = [];
  const l = exprToRatFunc(f.left, variable, denoms);
  const r = exprToRatFunc(f.right, variable, denoms);
  // Check ALL subexpression denominators recorded while parsing AST (e.g. x/x has den x!)
  for (const d of denoms) {
    if (iv.exact !== null ? pEval(d, iv.exact).n === 0n : pDivides(iv.poly, d)) {
      return null;
    }
  }
  if (ratFuncSignAtRoot(l, iv) === null || ratFuncSignAtRoot(r, iv) === null) return null;
  const diff: RatFunc = {
    num: pSub(pMul(l.num, r.den), pMul(r.num, l.den)),
    den: pMul(l.den, r.den),
  };
  const s = ratFuncSignAtRoot(diff, iv);
  if (s === null) return null;
  switch (f.op) {
    case "=": return s === 0;
    case "!=": return s !== 0;
    case "<": return s < 0;
    case "<=": return s <= 0;
    case ">": return s > 0;
    case ">=": return s >= 0;
  }
}

function truthLabel(v: boolean | null): "true" | "false" | "undefined" {
  return v === null ? "undefined" : v ? "true" : "false";
}

function buildEvaluationTrace(
  f: Formula,
  g: Formula,
  fText: string,
  gText: string,
  variable: string,
  point: Rational,
  denomExprs: Expr[],
): EvaluationTrace {
  const env = { [variable]: point };
  const valStr = displayRational(point);
  const fVal = evalFormula(f, env);
  const gVal = evalFormula(g, env);

  const findZeroDenom = (exprs: Expr[]): string | null => {
    for (const d of exprs) {
      const ev = evalExpr(d, env);
      if (ev && ev.n === 0n) return `${formatExpr(d)} = 0`;
    }
    return null;
  };

  let pLhs: string | null = null;
  let pRhs: string | null = null;
  let pOp: string | null = null;
  let pNote: string | null = null;
  if (f.kind === "cmp") {
    pOp = f.op;
    const lv = evalExpr(f.left, env);
    const rv = evalExpr(f.right, env);
    pLhs = lv ? displayRational(lv) : "undefined";
    pRhs = rv ? displayRational(rv) : "undefined";
    if (fVal === null) {
      const zd = findZeroDenom(denomExprs);
      pNote = zd ? `undefined because denominator ${zd}` : "undefined at this point";
    }
  } else if (fVal === null) {
    const zd = findZeroDenom(denomExprs);
    pNote = zd ? `undefined because denominator ${zd}` : "undefined at this point";
  }

  let cLhs: string | null = null;
  let cRhs: string | null = null;
  let cOp: string | null = null;
  let cNote: string | null = null;
  if (g.kind === "cmp") {
    cOp = g.op;
    const lv = evalExpr(g.left, env);
    const rv = evalExpr(g.right, env);
    cLhs = lv ? displayRational(lv) : "undefined";
    cRhs = rv ? displayRational(rv) : "undefined";
    if (gVal === null) {
      const cDenoms = collectDenomExprsFormula(g);
      const zd = findZeroDenom(cDenoms);
      cNote = zd ? `undefined because denominator ${zd}` : "undefined at this point";
    }
  } else if (gVal === null) {
    const cDenoms = collectDenomExprsFormula(g);
    const zd = findZeroDenom(cDenoms);
    cNote = zd ? `undefined because denominator ${zd}` : "undefined at this point";
  }

  let failure_kind: EvaluationTrace["failure_kind"] = "mismatch";
  if (fVal === null && gVal === true) failure_kind = "domain_violation";
  else if (fVal === true && gVal !== true) failure_kind = "lost_solution";
  else if (fVal === false && gVal === true) failure_kind = "spurious_solution";

  return {
    assignment: { [variable]: valStr },
    predicate_expr: fText,
    predicate_lhs: pLhs,
    predicate_rhs: pRhs,
    predicate_op: pOp,
    predicate_value: truthLabel(fVal),
    predicate_note: pNote,
    candidate_expr: gText,
    candidate_lhs: cLhs,
    candidate_rhs: cRhs,
    candidate_op: cOp,
    candidate_value: truthLabel(gVal),
    candidate_note: cNote,
    failure_kind,
  };
}

function buildIntervalEvaluationTrace(
  fText: string,
  gText: string,
  variable: string,
  iv: RootInterval,
  fVal: boolean | null,
  gVal: boolean | null,
): EvaluationTrace {
  const intervalLabel = `in (${displayRational(iv.lo)}, ${displayRational(iv.hi)})`;
  const valLo = displayRational(pEval(iv.poly, iv.lo));
  const valHi = displayRational(pEval(iv.poly, iv.hi));
  const rootNote = `root r of ${pFormat(iv.poly, variable)} in (${displayRational(iv.lo)}, ${displayRational(iv.hi)}) by IVT (value at ${displayRational(iv.lo)} is ${valLo}, at ${displayRational(iv.hi)} is ${valHi})`;

  let failure_kind: EvaluationTrace["failure_kind"] = "mismatch";
  if (fVal === null && gVal === true) failure_kind = "domain_violation";
  else if (fVal === true && gVal !== true) failure_kind = "lost_solution";
  else if (fVal === false && gVal === true) failure_kind = "spurious_solution";

  return {
    assignment: { [variable]: intervalLabel },
    predicate_expr: fText,
    predicate_value: truthLabel(fVal),
    predicate_note: fVal === null ? `undefined at ${rootNote}` : `${truthLabel(fVal)} at ${rootNote}`,
    candidate_expr: gText,
    candidate_value: truthLabel(gVal),
    candidate_note: gVal === null ? `undefined at ${rootNote}` : `${truthLabel(gVal)} at ${rootNote}`,
    failure_kind,
    is_interval_witness: true,
  };
}

function formatConclusion(status: Verdict, reasonCode: string, variable: string): string {
  if (status === "PROVED_SCOPED") {
    return `Proved over the real numbers (${variable} ∈ ℝ) with exact domain constraints preserved: the original claim and proposed answer have the exact same real solution set.`;
  }
  if (status === "DISPROVED") {
    if (reasonCode === "DOMAIN_VIOLATION") {
      return `Disproved: the proposed answer includes a point where the original expression is undefined (division by zero).`;
    }
    return `Disproved: an independently evaluated witness shows the original claim and proposed answer disagree.`;
  }
  switch (reasonCode) {
    case "PARAMETERS_NOT_SUPPORTED":
      return `Inconclusive (UNKNOWN): this Workers checker handles single-variable expressions over ℝ; symbolic parameters require the full Python verifier.`;
    case "VARIABLE_MISMATCH":
      return `Inconclusive (UNKNOWN): the original claim and proposed answer use different variables, so equivalence cannot be checked directly.`;
    case "ZERO_EXPONENT_DOMAIN":
      return `Inconclusive (UNKNOWN): the expression raises a variable base to the power 0, where 0^0 is undefined in the evaluator.`;
    case "DEGREE_OR_SIZE_LIMIT":
    case "POLYNOMIAL_LIMIT":
    case "SOLVER_LIMIT":
      return `Inconclusive (UNKNOWN): the expression exceeded the exact polynomial degree, coefficient size, or root-isolation limit.`;
    default:
      return `Inconclusive (UNKNOWN): this expression is outside the supported exact real-algebra proof fragment.`;
  }
}

function makeResult(params: {
  status: Verdict;
  reason_code: string;
  predicate: string;
  candidate: string;
  variable: string;
  witness?: Record<string, string>;
  candidate_source?: "user" | "local_solver" | "llm_proposed";
  assumptions: string[];
  domain_constraints: string[];
  evidence_steps: string[];
  evaluation?: EvaluationTrace | null;
  not_established: string;
}): CheckResult {
  const conclusion = formatConclusion(params.status, params.reason_code, params.variable);
  return {
    status: params.status,
    reason_code: params.reason_code,
    predicate: params.predicate,
    candidate: params.candidate,
    variable: params.variable,
    ...(params.witness ? { witness: params.witness } : {}),
    checker_version: CHECKER,
    candidate_source: params.candidate_source ?? "user",
    assumptions: params.assumptions,
    domain_constraints: params.domain_constraints,
    evidence_steps: params.evidence_steps,
    evaluation: params.evaluation ?? null,
    not_established: params.not_established,
    explanation: {
      original_claim: params.predicate,
      proposed_answer: params.candidate,
      variable: params.variable,
      evidence_steps: params.evidence_steps,
      conclusion,
      assumptions: params.assumptions,
      not_established: params.not_established,
      evaluation: params.evaluation ?? null,
    },
  };
}

// Independently verify a predicate formula against a proposed candidate formula over real numbers.
export function verifyClaim(
  predicateRaw: string,
  candidateRaw: string,
  opts: { candidate_source?: "user" | "local_solver" | "llm_proposed" } = {},
): CheckResult | null {
  const predText = normalizeMath(predicateRaw).replace(/[?.;]+$/g, "").trim();
  let f: Formula;
  try {
    f = parseFormula(predText);
  } catch {
    return null;
  }

  const predSymbols = collectSymbolsFormula(f);
  const provisionalVar = pickVariable(predSymbols);
  const candText = normalizeCandidateText(candidateRaw, provisionalVar);
  let g: Formula;
  try {
    g = parseFormula(candText);
  } catch {
    return null;
  }

  const candSymbols = collectSymbolsFormula(g);
  const allSymbols = new Set([...predSymbols, ...candSymbols]);
  const variable = pickVariable(predSymbols.size ? predSymbols : allSymbols, candSymbols);

  const denomExprs = collectDenomExprsFormula(f);
  const domainConstraints = Array.from(new Set(denomExprs.map((d) => `${formatExpr(d)} != 0`)));
  const assumptions = [
    `Variable ${variable} ranges over the real numbers (ℝ).`,
    ...(domainConstraints.length
      ? [`Preserved domain constraint(s): ${domainConstraints.join(", ")} (undefined points are excluded from the solution set).`]
      : ["No denominator exclusions found in the original expression."]),
  ];

  // Check for variable mismatch when both sides are single-variable but use different names
  if (predSymbols.size === 1 && candSymbols.size === 1) {
    const pv = Array.from(predSymbols)[0];
    const cv = Array.from(candSymbols)[0];
    if (pv !== cv) {
      return makeResult({
        status: "UNKNOWN",
        reason_code: "VARIABLE_MISMATCH",
        predicate: predText,
        candidate: candText,
        variable: pv,
        candidate_source: opts.candidate_source,
        assumptions,
        domain_constraints: domainConstraints,
        evidence_steps: [
          `Original claim uses variable '${pv}', while proposed answer uses variable '${cv}'.`,
          `No automatic variable renaming was performed.`,
        ],
        not_established: "Equivalence was not checked because the claim and proposed answer name different variables.",
      });
    }
  }

  if (allSymbols.size > 1) {
    const extra = Array.from(allSymbols).filter((s) => s !== variable).sort();
    return makeResult({
      status: "UNKNOWN",
      reason_code: "PARAMETERS_NOT_SUPPORTED",
      predicate: predText,
      candidate: candText,
      variable,
      candidate_source: opts.candidate_source,
      assumptions,
      domain_constraints: domainConstraints,
      evidence_steps: [
        `Detected multiple symbols: ${Array.from(allSymbols).sort().join(", ")} (solving variable '${variable}', extra parameter(s): ${extra.join(", ")}).`,
        `This Workers checker supports single-variable real algebra only.`,
      ],
      not_established: "No proof or counterexample was computed for parameterized expressions in this deployment.",
    });
  }

  if (formulaHasZeroExponentOnVar(f) || formulaHasZeroExponentOnVar(g)) {
    return makeResult({
      status: "UNKNOWN",
      reason_code: "ZERO_EXPONENT_DOMAIN",
      predicate: predText,
      candidate: candText,
      variable,
      candidate_source: opts.candidate_source,
      assumptions,
      domain_constraints: domainConstraints,
      evidence_steps: [
        `Expression contains a variable base raised to exponent 0 (0^0 is undefined in the evaluator).`,
        `The checker refuses to silently simplify it to 1.`,
      ],
      not_established: "Equivalence was not established because the zero-exponent domain boundary is preserved.",
    });
  }

  // Exact single-variable real-algebra proof & counterexample engine
  const steps: string[] = [];
  let criticalPolys: Poly[] = [];
  let fDenoms: Poly[] = [];
  let gDenoms: Poly[] = [];

  try {
    collectCriticalPolys(f, variable, criticalPolys, fDenoms);
    collectCriticalPolys(g, variable, criticalPolys, gDenoms);
  } catch (err) {
    const code = err instanceof Error ? err.message : "UNSUPPORTED";
    return makeResult({
      status: "UNKNOWN",
      reason_code: code === "POLYNOMIAL_LIMIT" ? "POLYNOMIAL_LIMIT" : "OUTSIDE_SUPPORTED_PROOF_FRAGMENT",
      predicate: predText,
      candidate: candText,
      variable,
      candidate_source: opts.candidate_source,
      assumptions,
      domain_constraints: domainConstraints,
      evidence_steps: [`Normalization stopped with reason: ${code}.`],
      not_established: "Neither equivalence nor falsehood was established.",
    });
  }

  // Fast path: record exact proportional / square-free transformation when both are simple equalities without denominators
  let fastReason = "REAL_SOLUTION_SETS_EQUIVALENT";
  if (f.kind === "cmp" && f.op === "=" && g.kind === "cmp" && g.op === "=" && fDenoms.length === 0 && gDenoms.length === 0) {
    try {
      const pf = exprToRatFunc(f.left, variable, []);
      const pfR = exprToRatFunc(f.right, variable, []);
      const pg = exprToRatFunc(g.left, variable, []);
      const pgR = exprToRatFunc(g.right, variable, []);
      const df = pSub(pMul(pf.num, pfR.den), pMul(pfR.num, pf.den));
      const dg = pSub(pMul(pg.num, pgR.den), pMul(pgR.num, pg.den));
      const sf = pSqf(df);
      const sg = pSqf(dg);
      steps.push(`Normalized original claim to ${pFormat(df, variable)} = 0` + (degPoly(df) > degPoly(sf) ? ` (square-free part: ${pFormat(sf, variable)} = 0).` : "."));
      steps.push(`Normalized proposed answer to ${pFormat(dg, variable)} = 0` + (degPoly(dg) > degPoly(sg) ? ` (square-free part: ${pFormat(sg, variable)} = 0).` : "."));
      if (pProportional(df, dg)) {
        fastReason = "POLYNOMIALS_PROPORTIONAL";
        steps.push(`The polynomial differences are proportional (identical up to a nonzero rational scalar).`);
        return makeResult({
          status: "PROVED_SCOPED",
          reason_code: fastReason,
          predicate: predText,
          candidate: candText,
          variable,
          candidate_source: opts.candidate_source,
          assumptions,
          domain_constraints: domainConstraints,
          evidence_steps: steps,
          not_established: "Complex (non-real) solutions, symbolic parameters, and expressions outside the stated real domain were not checked.",
        });
      }
      if (pProportional(sf, sg) && !isZeroPoly(df) && !isZeroPoly(dg)) {
        steps.push(`Square-free parts are proportional (${pFormat(sf, variable)}), so both equations share the exact same roots.`);
        return makeResult({
          status: "PROVED_SCOPED",
          reason_code: "SQUARE_FREE_EQUIVALENT",
          predicate: predText,
          candidate: candText,
          variable,
          candidate_source: opts.candidate_source,
          assumptions,
          domain_constraints: domainConstraints,
          evidence_steps: steps,
          not_established: "Root multiplicities and complex (non-real) solutions were not required for real solution-set equivalence and were not equated.",
        });
      }
    } catch {
      // Continue to full 1D real-line decomposition
    }
  } else if (fDenoms.length > 0 || gDenoms.length > 0) {
    const uniqDenoms = Array.from(new Set([...fDenoms, ...gDenoms].map((d) => `${pFormat(d, variable)} != 0`)));
    steps.push(`Preserved denominator exclusions before simplification: ${uniqDenoms.join(", ")}.`);
  }

  // General exact 1D real-line decomposition using square-free GCD-free basis + Sturm isolation
  try {
    const roots = isolateAllRoots(criticalPolys);
    const pointCount = roots.length;
    const intervalCount = roots.length + 1;

    // 1. Check every isolated critical root point (rational and irrational)
    for (const iv of roots) {
      if (iv.exact !== null) {
        const env = { [variable]: iv.exact };
        const a = evalFormula(f, env);
        const b = evalFormula(g, env);
        if ((a === true) !== (b === true)) {
          const trace = buildEvaluationTrace(f, g, predText, candText, variable, iv.exact, denomExprs);
          const reason = trace.failure_kind === "domain_violation" ? "DOMAIN_VIOLATION" : "EXACT_COUNTEREXAMPLE";
          steps.push(
            `Evaluated exact critical point ${variable} = ${displayRational(iv.exact)}:`,
            `Original claim (${predText}): ${trace.predicate_value}${trace.predicate_note ? ` (${trace.predicate_note})` : trace.predicate_lhs != null ? ` (LHS = ${trace.predicate_lhs}, RHS = ${trace.predicate_rhs})` : ""}.`,
            `Proposed answer (${candText}): ${trace.candidate_value}${trace.candidate_note ? ` (${trace.candidate_note})` : trace.candidate_lhs != null ? ` (LHS = ${trace.candidate_lhs}, RHS = ${trace.candidate_rhs})` : ""}.`,
          );
          return makeResult({
            status: "DISPROVED",
            reason_code: reason,
            predicate: predText,
            candidate: candText,
            variable,
            witness: { [variable]: displayRational(iv.exact) },
            candidate_source: opts.candidate_source,
            assumptions,
            domain_constraints: domainConstraints,
            evidence_steps: steps,
            evaluation: trace,
            not_established: "A complete repaired solution set was not proved by this counterexample alone.",
          });
        }
      } else {
        const a = evalFormulaAtRoot(f, variable, iv);
        const b = evalFormulaAtRoot(g, variable, iv);
        if ((a === true) !== (b === true)) {
          const trace = buildIntervalEvaluationTrace(predText, candText, variable, iv, a, b);
          const reason = trace.failure_kind === "domain_violation" ? "DOMAIN_VIOLATION" : "EXACT_COUNTEREXAMPLE";
          steps.push(
            `Isolated irrational root of ${pFormat(iv.poly, variable)} = 0 in (${displayRational(iv.lo)}, ${displayRational(iv.hi)}) via exact Sturm bisection.`,
            `Original claim evaluates to ${trace.predicate_value}; proposed answer evaluates to ${trace.candidate_value}.`,
          );
          return makeResult({
            status: "DISPROVED",
            reason_code: reason,
            predicate: predText,
            candidate: candText,
            variable,
            witness: trace.assignment,
            candidate_source: opts.candidate_source,
            assumptions,
            domain_constraints: domainConstraints,
            evidence_steps: steps,
            evaluation: trace,
            not_established: "An exact decimal expansion of the irrational root was not computed; the counterexample is proved via an exact isolating interval.",
          });
        }
      }
    }

    // 2. Build one exact rational sample point inside every open interval
    const samples: Array<{ label: string; point: Rational }> = [];
    if (roots.length === 0) {
      samples.push({ label: "(-∞, +∞)", point: ZERO });
    } else {
      samples.push({ label: `(-∞, ${displayRational(roots[0].lo)})`, point: rSub(roots[0].lo, ONE) });
      for (let i = 0; i < roots.length - 1; i++) {
        const leftEnd = roots[i].exact ?? roots[i].hi;
        const rightStart = roots[i + 1].exact ?? roots[i + 1].lo;
        const mid = rDiv(rAdd(leftEnd, rightStart), q(2n));
        samples.push({ label: `(${displayRational(leftEnd)}, ${displayRational(rightStart)})`, point: mid });
      }
      const lastEnd = roots[roots.length - 1].exact ?? roots[roots.length - 1].hi;
      samples.push({ label: `(${displayRational(lastEnd)}, +∞)`, point: rAdd(lastEnd, ONE) });
    }

    for (const s of samples) {
      const env = { [variable]: s.point };
      const a = evalFormula(f, env);
      const b = evalFormula(g, env);
      if ((a === true) !== (b === true)) {
        const trace = buildEvaluationTrace(f, g, predText, candText, variable, s.point, denomExprs);
        const reason = trace.failure_kind === "domain_violation" ? "DOMAIN_VIOLATION" : "EXACT_COUNTEREXAMPLE";
        steps.push(
          `Tested interval ${s.label} using exact rational sample ${variable} = ${displayRational(s.point)}:`,
          `Original claim (${predText}): ${trace.predicate_value}${trace.predicate_note ? ` (${trace.predicate_note})` : trace.predicate_lhs != null ? ` (LHS = ${trace.predicate_lhs}, RHS = ${trace.predicate_rhs})` : ""}.`,
          `Proposed answer (${candText}): ${trace.candidate_value}${trace.candidate_note ? ` (${trace.candidate_note})` : trace.candidate_lhs != null ? ` (LHS = ${trace.candidate_lhs}, RHS = ${trace.candidate_rhs})` : ""}.`,
        );
        return makeResult({
          status: "DISPROVED",
          reason_code: reason,
          predicate: predText,
          candidate: candText,
          variable,
          witness: { [variable]: displayRational(s.point) },
          candidate_source: opts.candidate_source,
          assumptions,
          domain_constraints: domainConstraints,
          evidence_steps: steps,
          evaluation: trace,
          not_established: "A complete repaired solution set was not proved by this counterexample alone.",
        });
      }
    }

    // All critical points AND all open intervals agree!
    const rootSummary = pointCount === 0
      ? "no real critical roots"
      : `${pointCount} distinct real critical point(s): ${roots.map((r) => (r.exact !== null ? displayRational(r.exact) : `root in (${displayRational(r.lo)}, ${displayRational(r.hi)})`)).join(", ")}`;
    steps.push(`Partitioned ℝ into ${intervalCount} open interval(s) and ${pointCount} critical point(s) via exact square-free GCD and Sturm isolation (${rootSummary}).`);
    steps.push(`Verified that the original claim and proposed answer agree on every point and every open interval.`);
    if (fDenoms.length > 0) {
      steps.push(`Denominator-zero points were evaluated as undefined and excluded from the solution set.`);
    }
    return makeResult({
      status: "PROVED_SCOPED",
      reason_code: "REAL_SOLUTION_SETS_EQUIVALENT",
      predicate: predText,
      candidate: candText,
      variable,
      candidate_source: opts.candidate_source,
      assumptions,
      domain_constraints: domainConstraints,
      evidence_steps: steps,
      not_established: "Complex (non-real) solutions, symbolic parameters, and expressions outside the stated real domain were not checked.",
    });
  } catch (err) {
    // Fall back safely to exact rational sample search for counterexamples only (never prove from samples!)
    const samples: Rational[] = [0n, 1n, -1n, 2n, -2n, 3n, -3n, 4n, -4n, 5n, -5n, 10n, -10n].map((n) => q(n));
    for (const x of samples) {
      const a = evalFormula(f, { [variable]: x });
      const b = evalFormula(g, { [variable]: x });
      if ((a === true) !== (b === true)) {
        const trace = buildEvaluationTrace(f, g, predText, candText, variable, x, denomExprs);
        return makeResult({
          status: "DISPROVED",
          reason_code: trace.failure_kind === "domain_violation" ? "DOMAIN_VIOLATION" : "EXACT_COUNTEREXAMPLE",
          predicate: predText,
          candidate: candText,
          variable,
          witness: { [variable]: displayRational(x) },
          candidate_source: opts.candidate_source,
          assumptions,
          domain_constraints: domainConstraints,
          evidence_steps: [
            `Exact symbolic decomposition hit limit (${err instanceof Error ? err.message : "SOLVER_LIMIT"}), so the checker ran exact sample testing.`,
            `Found counterexample at ${variable} = ${displayRational(x)}: original is ${trace.predicate_value}, proposed is ${trace.candidate_value}.`,
          ],
          evaluation: trace,
          not_established: "A complete repaired solution set was not proved by this counterexample alone.",
        });
      }
    }
    const errCode = err instanceof Error && ["POLYNOMIAL_LIMIT", "SOLVER_LIMIT"].includes(err.message)
      ? err.message
      : "OUTSIDE_SUPPORTED_PROOF_FRAGMENT";
    return makeResult({
      status: "UNKNOWN",
      reason_code: errCode,
      predicate: predText,
      candidate: candText,
      variable,
      candidate_source: opts.candidate_source,
      assumptions,
      domain_constraints: domainConstraints,
      evidence_steps: [
        `Exact symbolic proof did not complete (reason: ${errCode}).`,
        `Tested ${samples.length} exact rational sample points with no counterexample found — absence of a sample counterexample is NOT a proof.`,
      ],
      not_established: "Neither equivalence nor falsehood was established.",
    });
  }
}

// Generate an exact candidate answer for single-variable polynomial/rational equations or inequalities.
// The returned candidate is ALWAYS passed independently to verifyClaim(...) — never trusted on its own!
export function generateLocalCandidate(
  predicateRaw: string,
  variable: string,
): { candidate: string; steps: string[] } | null {
  let f: Formula;
  try {
    f = parseFormula(normalizeMath(predicateRaw).replace(/[?.;]+$/g, "").trim());
  } catch {
    return null;
  }
  if (formulaHasZeroExponentOnVar(f)) return null;
  if (f.kind !== "cmp") return null;

  const denoms: Poly[] = [];
  let diff: RatFunc;
  try {
    const l = exprToRatFunc(f.left, variable, denoms);
    const r = exprToRatFunc(f.right, variable, denoms);
    diff = {
      num: pSub(pMul(l.num, r.den), pMul(r.num, l.den)),
      den: pMul(l.den, r.den),
    };
  } catch {
    return null;
  }

  const allDenoms = [...denoms, ...(degPoly(diff.den) > 0 ? [pPrimitive(diff.den)] : [])];
  const steps: string[] = [];

  try {
    if (f.op === "=") {
      if (isZeroPoly(diff.num)) {
        // Identity on the defined domain
        const poleRoots = isolateAllRoots(allDenoms);
        if (poleRoots.length === 0) return { candidate: "TRUE", steps: ["Numerator is identically 0 with no denominator exclusions."] };
        if (poleRoots.some((iv) => iv.exact === null)) return null;
        const cand = poleRoots.map((iv) => `${variable} != ${displayRational(iv.exact!)}`).join(" AND ");
        return { candidate: cand, steps: [`Numerator is identically 0; excluded denominator poles: ${cand}.`] };
      }
      const sqNum = pSqf(diff.num);
      const sqDen = allDenoms.length ? pSqf(allDenoms.reduce((a, b) => pMul(a, b), [ONE])) : [ONE];
      const common = pGcd(sqNum, sqDen);
      const eff = pPrimitive(pDivMod(sqNum, common).q);
      if (degPoly(eff) <= 0) {
        steps.push(`After excluding denominator zeros, no real root remains.`);
        return { candidate: "FALSE", steps };
      }
      const totalRoots = sturmCountAll(eff);
      if (totalRoots === 0) {
        steps.push(`Exact Sturm count shows ${pFormat(eff, variable)} = 0 has 0 real roots.`);
        return { candidate: "FALSE", steps };
      }
      const roots = isolatePolyRoots(eff);
      if (roots.some((iv) => iv.exact === null)) {
        // Irrational roots cannot be represented exactly in the rational candidate grammar
        return null;
      }
      roots.sort((a, b) => rCmp(a.exact!, b.exact!));
      const cand = roots.map((iv) => `${variable} = ${displayRational(iv.exact!)}`).join(" OR ");
      steps.push(`Generated candidate root(s) from exact square-free factor ${pFormat(eff, variable)} = 0: ${cand}.`);
      return { candidate: cand, steps };
    }

    // Inequalities & != : partition ℝ using exact rational roots only
    const roots = isolateAllRoots([diff.num, ...allDenoms]);
    if (roots.some((iv) => iv.exact === null)) return null;
    roots.sort((a, b) => rCmp(a.exact!, b.exact!));

    const pts = roots.map((iv) => iv.exact!);
    const okPoint = (x: Rational) => evalFormula(f, { [variable]: x }) === true;

    const pieces: string[] = [];
    if (pts.length === 0) {
      return { candidate: okPoint(ZERO) ? "TRUE" : "FALSE", steps: ["Constant sign across all of ℝ."] };
    }

    // Left unbounded interval (-∞, pts[0])
    if (okPoint(rSub(pts[0], ONE))) {
      pieces.push(okPoint(pts[0]) ? `${variable} <= ${displayRational(pts[0])}` : `${variable} < ${displayRational(pts[0])}`);
    } else if (okPoint(pts[0])) {
      pieces.push(`${variable} = ${displayRational(pts[0])}`);
    }

    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i];
      const b = pts[i + 1];
      const mid = rDiv(rAdd(a, b), q(2n));
      const leftIn = okPoint(a);
      const rightIn = okPoint(b);
      if (okPoint(mid)) {
        // Merge with previous piece if it ended cleanly at `a`
        const lOp = leftIn ? ">=" : ">";
        const rOp = rightIn ? "<=" : "<";
        pieces.push(`(${variable} ${lOp} ${displayRational(a)} AND ${variable} ${rOp} ${displayRational(b)})`);
      } else if (rightIn && i < pts.length - 2) {
        pieces.push(`${variable} = ${displayRational(b)}`);
      } else if (rightIn && i === pts.length - 2 && !okPoint(rAdd(b, ONE))) {
        pieces.push(`${variable} = ${displayRational(b)}`);
      }
    }

    const last = pts[pts.length - 1];
    if (okPoint(rAdd(last, ONE))) {
      pieces.push(okPoint(last) ? `${variable} >= ${displayRational(last)}` : `${variable} > ${displayRational(last)}`);
    } else if (pts.length === 1 && okPoint(last)) {
      // already handled
    }

    if (pieces.length === 0) return { candidate: "FALSE", steps: ["No real interval or critical point satisfies the condition."] };
    const cand = pieces.join(" OR ");
    return { candidate: cand, steps: [`Generated candidate region from ${pts.length} exact critical point(s): ${cand}.`] };
  } catch {
    return null;
  }
}

const REAL_DOMAIN_SUFFIX_RE = /\s+(?:over|in)\s+(?:the\s+)?reals?(?:\s+numbers?)?$/i;
export const PROPOSED_ANSWER_SPLIT_RE =
  /(?:\s+|[,;]\s*)(?:with\s+(?:the\s+)?(?:proposed\s+)?answer(?:\s*:|\b)|(?:my|the)\s+answer\s+is(?:\s*:|\b)|answer\s+is(?:\s*:|\b)|(?:proposed|my)\s+answer\s*:|answer\s*:|solution\s*:)\s*/i;

export function hasProposedAnswerInPrompt(prompt: string): boolean {
  return PROPOSED_ANSWER_SPLIT_RE.test(normalizeMath(prompt));
}

// Detect whether a prompt expresses a mathematical claim/equation to solve or verify
// even when no proposed answer is attached yet.
export function detectMathIntent(prompt: string, proposed?: string): MathIntent | null {
  const norm = normalizeMath(prompt);
  // Skip obvious prose questions that happen to mention = inside prose? Extract carefully.
  let s = norm
    .replace(/^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?(?:help\s+me\s+)?(?:verify|check|prove|solve|evaluate|test|find(?:\s+all(?:\s+real)?(?:\s+solutions?\s+(?:of|to|for)|\s+values?\s+of)?)?|is\s+it\s+true\s+that|is|what\s+is)\s+/i, "")
    .replace(/^(?:for\s+[A-Za-z][A-Za-z0-9_]*\s*(?::|\bin\b)\s*)/i, "")
    .replace(/^(?:the\s+(?:equation|inequality|claim|problem)\s*:?\s*)/i, "")
    .replace(/^(?:[A-Za-z][A-Za-z0-9_]*\s+(?:if|when|in|for)\s+)/i, "")
    .replace(/[?.;]+$/g, "")
    .trim();

  // Strip trailing clauses like "over the real numbers" or "for real x"
  s = s.replace(REAL_DOMAIN_SUFFIX_RE, "").trim();

  // If proposed answer was already split off by verifyAsk, avoid matching here twice
  if (!proposed) {
    const split = PROPOSED_ANSWER_SPLIT_RE.exec(s);
    if (split) s = s.slice(0, split.index).trim();
  }

  // Must contain a comparison operator to be an equation/inequality claim
  if (!/(?:!=|<=|>=|=|<|>)/.test(s)) return null;

  try {
    const f = parseFormula(s);
    const syms = collectSymbolsFormula(f);
    const variable = pickVariable(syms);
    const params = Array.from(syms).filter((v) => v !== variable).sort();
    return { predicate: s, variable, parameters: params, parse_ok: true, raw_formula: s };
  } catch {
    // Only return unparseable math intent if user explicitly invoked a math verb or clearly typed an equation
    const looksLikeMath =
      /^(?:solve|verify|check|prove|find)\b/i.test(norm) ||
      /^[A-Za-z0-9_()\s+\-*/^.,]+(?:!=|<=|>=|=|<|>)[A-Za-z0-9_()\s+\-*/^.,]+$/.test(s);
    if (!looksLikeMath) return null;
    return { predicate: s, variable: "x", parameters: [], parse_ok: false, raw_formula: s };
  }
}

// Accept an explicit equation/inequality and proposed answer. Unsupported syntax never proves anything.
export function verifyAsk(prompt: string, proposed?: string): CheckResult | null {
  let s = normalizeMath(prompt).replace(/^(?:please\s+)?(?:verify|check|solve|prove)\s+(?:the\s+(?:equation|inequality)\s+)?/i, "");
  let answer = proposed ? normalizeMath(proposed) : "";
  if (!answer) {
    const split = PROPOSED_ANSWER_SPLIT_RE.exec(s);
    if (!split) return null;
    answer = s.slice(split.index + split[0].length).trim();
    s = s.slice(0, split.index).trim();
  }
  s = s.replace(/[?.;]+$/g, "").trim().replace(REAL_DOMAIN_SUFFIX_RE, "").trim();
  answer = answer.replace(/[?.;]+$/g, "").trim();
  return verifyClaim(s, answer, { candidate_source: "user" });
}
