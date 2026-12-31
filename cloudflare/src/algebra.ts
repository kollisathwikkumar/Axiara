// Restricted algebra grammar and exact rational witness evaluation.
// No JavaScript eval, floating-point proof, or unbounded expression expansion.
export type Expr =
  | { kind: "num"; value: string }
  | { kind: "var"; name: string }
  | { kind: "unary"; op: "+" | "-"; value: Expr }
  | { kind: "binary"; op: "+" | "-" | "*" | "/" | "^"; left: Expr; right: Expr };
export type Formula =
  | { kind: "bool"; value: boolean }
  | { kind: "cmp"; op: "=" | "!=" | "<" | "<=" | ">" | ">="; left: Expr; right: Expr }
  | { kind: "not"; value: Formula }
  | { kind: "logic"; op: "AND" | "OR"; left: Formula; right: Formula };

const forbidden = new Set(["eval","exec","import","open","lambda","globals","locals","getattr","setattr",
  "delattr","builtins","os","sys","subprocess","class","def"]);
const cmpOps = new Set(["=", "!=", "<", "<=", ">", ">="]);
const keywords = new Set(["AND", "OR", "NOT", "TRUE", "FALSE"]);

function fail(): never { throw new Error("ALGEBRA_INVALID_SYNTAX"); }

function tokens(text: string): string[] {
  if (!text.trim() || text.length > 512) return fail();
  const re = /\s+|(?:\d+\.\d+|\d+)(?:[eE][+-]?\d+)?|[A-Za-z_][A-Za-z0-9_]*|==|!=|<=|>=|&&|\|\||\*\*|[+\-*/^()=<>!]/gy;
  const out: string[] = [];
  let pos = 0;
  while (pos < text.length) {
    re.lastIndex = pos;
    const m = re.exec(text);
    if (!m) return fail();
    pos = re.lastIndex;
    let t = m[0];
    if (/^\s/.test(t)) continue;
    if (/^[A-Za-z_]/.test(t)) {
      if (t.startsWith("_") || t.includes("__") || t.length > 16 || forbidden.has(t.toLowerCase())) return fail();
      if (keywords.has(t.toUpperCase())) t = t.toUpperCase();
    }
    const map: Record<string, string> = { "==": "=", "&&": "AND", "||": "OR", "**": "^", "!": "NOT" };
    out.push(map[t] ?? t);
    if (out.length > 256) return fail();
  }
  return out;
}

class Parser {
  private pos = 0;
  private readonly ts: string[];
  private readonly allowed?: Set<string>;
  constructor(ts: string[], allowed?: Set<string>) { this.ts = ts; this.allowed = allowed; }
  private peek(): string | undefined { return this.ts[this.pos]; }
  private take(): string { const t = this.peek(); if (t === undefined) return fail(); this.pos++; return t; }
  private accept(t: string): boolean { if (this.peek() !== t) return false; this.pos++; return true; }
  private depth(d: number): void { if (d > 32) fail(); }
  end(): void { if (this.peek() !== undefined) fail(); }
  formula(d = 0): Formula {
    this.depth(d);
    let left = this.and(d + 1);
    while (this.accept("OR")) left = { kind: "logic", op: "OR", left, right: this.and(d + 1) };
    return left;
  }
  private and(d: number): Formula {
    let left = this.not(d + 1);
    while (this.accept("AND")) left = { kind: "logic", op: "AND", left, right: this.not(d + 1) };
    return left;
  }
  private not(d: number): Formula {
    this.depth(d);
    if (this.accept("NOT")) return { kind: "not", value: this.not(d + 1) };
    if (this.accept("TRUE")) return { kind: "bool", value: true };
    if (this.accept("FALSE")) return { kind: "bool", value: false };
    if (this.peek() === "(") {
      const saved = this.pos;
      try {
        this.take();
        const inner = this.formula(d + 1);
        if (this.accept(")") && (this.peek() === undefined || ["AND", "OR", ")"].includes(this.peek()!))) return inner;
      } catch { /* retry as an arithmetic parenthesis */ }
      this.pos = saved;
    }
    const left = this.expr(d + 1);
    const op = this.take();
    if (!cmpOps.has(op)) return fail();
    return { kind: "cmp", op: op as Extract<Formula, { kind: "cmp" }>["op"], left, right: this.expr(d + 1) };
  }
  expr(d = 0): Expr {
    this.depth(d);
    let left = this.term(d + 1);
    while (this.peek() === "+" || this.peek() === "-") {
      const op = this.take() as "+" | "-";
      left = { kind: "binary", op, left, right: this.term(d + 1) };
    }
    return left;
  }
  private term(d: number): Expr {
    let left = this.unary(d + 1);
    while (this.peek() === "*" || this.peek() === "/") {
      const op = this.take() as "*" | "/";
      left = { kind: "binary", op, left, right: this.unary(d + 1) };
    }
    return left;
  }
  private unary(d: number): Expr {
    this.depth(d);
    if (this.peek() === "+" || this.peek() === "-") {
      return { kind: "unary", op: this.take() as "+" | "-", value: this.unary(d + 1) };
    }
    const left = this.primary(d + 1);
    if (!this.accept("^")) return left;
    const exponent = this.unary(d + 1);
    let n: number;
    if (exponent.kind === "num") { const v = rational(exponent.value); if (v.d !== 1n) return fail(); n = Number(v.n); }
    else if (exponent.kind === "unary" && exponent.value.kind === "num") {
      const v = rational(exponent.value.value); if (v.d !== 1n) return fail();
      n = Number(v.n) * (exponent.op === "-" ? -1 : 1);
    } else return fail();
    if (!Number.isInteger(n) || Math.abs(n) > 12) return fail();
    return { kind: "binary", op: "^", left, right: { kind: "num", value: String(n) } };
  }
  private primary(d: number): Expr {
    this.depth(d);
    const t = this.take();
    if (t === "(") {
      const inner = this.expr(d + 1);
      if (!this.accept(")")) return fail();
      return inner;
    }
    if (/^\d/.test(t)) { rational(t); return { kind: "num", value: t }; }
    if (!/^[A-Za-z][A-Za-z0-9_]*$/.test(t) || keywords.has(t) || this.peek() === "(" || (this.allowed && !this.allowed.has(t))) return fail();
    return { kind: "var", name: t };
  }
}

function degree(e: Expr): number {
  if (e.kind === "num") return 0;
  if (e.kind === "var") return 1;
  if (e.kind === "unary") return degree(e.value);
  const l = degree(e.left), r = degree(e.right);
  if (e.op === "+" || e.op === "-") return Math.max(l, r);
  if (e.op === "^" && e.right.kind === "num") return l * Math.max(1, Math.abs(Number(e.right.value)));
  return l + r;
}
function checkFormula(f: Formula): void {
  if (f.kind === "cmp" && Math.max(degree(f.left), degree(f.right)) > 24) fail();
  if (f.kind === "not") checkFormula(f.value);
  if (f.kind === "logic") { checkFormula(f.left); checkFormula(f.right); }
}
export function parseFormula(text: string, allowed?: Set<string>): Formula {
  const p = new Parser(tokens(text), allowed); const f = p.formula(); p.end(); checkFormula(f); return f;
}
export function parseExpr(text: string, allowed?: Set<string>): Expr {
  const p = new Parser(tokens(text), allowed); const e = p.expr(); p.end(); if (degree(e) > 24) return fail(); return e;
}

export type Rational = { n: bigint; d: bigint };
function gcd(a: bigint, b: bigint): bigint {
  a = a < 0n ? -a : a; b = b < 0n ? -b : b;
  while (b) { const r = a % b; a = b; b = r; } return a;
}
function frac(n: bigint, d = 1n): Rational {
  if (!d) return fail();
  if (n.toString(2).length > 2048 || d.toString(2).length > 2048) return fail();
  const g = gcd(n, d); if (d < 0n) return { n: -n / g, d: -d / g };
  return { n: n / g, d: d / g };
}
export function rational(text: string): Rational {
  const m = /^(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(text);
  if (!m || (m[1] + (m[2] ?? "")).length > 24 || Math.abs(Number(m[3] ?? 0)) > 18) return fail();
  const scale = (m[2]?.length ?? 0) - Number(m[3] ?? 0);
  const n = BigInt(m[1] + (m[2] ?? ""));
  const r = scale >= 0 ? frac(n, 10n ** BigInt(scale)) : frac(n * 10n ** BigInt(-scale));
  if (r.n > 10n ** 18n || r.d > 10n ** 18n) return fail();
  return r;
}
export function evalExpr(e: Expr, env: Record<string, Rational>): Rational | null {
  try {
    if (e.kind === "num") return e.value.startsWith("-") ? frac(-rational(e.value.slice(1)).n, rational(e.value.slice(1)).d) : rational(e.value);
    if (e.kind === "var") return Object.hasOwn(env, e.name) ? env[e.name] : null;
    if (e.kind === "unary") { const a = evalExpr(e.value, env); return a && frac(e.op === "-" ? -a.n : a.n, a.d); }
    const a = evalExpr(e.left, env), b = evalExpr(e.right, env);
    if (!a || !b) return null;
    switch (e.op) {
      case "+": return frac(a.n * b.d + b.n * a.d, a.d * b.d);
      case "-": return frac(a.n * b.d - b.n * a.d, a.d * b.d);
      case "*": return frac(a.n * b.n, a.d * b.d);
      case "/": return b.n ? frac(a.n * b.d, a.d * b.n) : null;
      case "^": {
        if (b.d !== 1n || b.n < -12n || b.n > 12n || (!a.n && b.n <= 0n)) return null;
        const p = b.n < 0n ? -b.n : b.n;
        return b.n < 0n ? frac(a.d ** p, a.n ** p) : frac(a.n ** p, a.d ** p);
      }
    }
  } catch { return null; }
}
export function evalFormula(f: Formula, env: Record<string, Rational>): boolean | null {
  if (f.kind === "bool") return f.value;
  if (f.kind === "not") { const v = evalFormula(f.value, env); return v === null ? null : !v; }
  if (f.kind === "logic") {
    const l = evalFormula(f.left, env), r = evalFormula(f.right, env);
    if (f.op === "AND") return l === false || r === false ? false : l === true && r === true ? true : null;
    return l === true || r === true ? true : l === false && r === false ? false : null;
  }
  const l = evalExpr(f.left, env), r = evalExpr(f.right, env);
  if (!l || !r) return null;
  const diff = l.n * r.d - r.n * l.d;
  switch (f.op) {
    case "=": return diff === 0n; case "!=": return diff !== 0n;
    case "<": return diff < 0n; case "<=": return diff <= 0n;
    case ">": return diff > 0n; case ">=": return diff >= 0n;
  }
}
