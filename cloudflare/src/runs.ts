import {
  CHECKER,
  detectMathIntent,
  generateLocalCandidate,
  hasProposedAnswerInPrompt,
  verifyAsk,
  verifyClaim,
  type CheckResult,
  type EvaluationTrace,
} from "./verifier.ts";
import { ensureConversationForAsk, loadConversationHistory, saveConversationTurn } from "./conversations.ts";
import {
  modelName,
  projectAlgebraCandidate,
  sendThroughGateway,
  VALID_CLASSIFICATIONS,
  VALID_PRIVACY_MODES,
  type Classification,
  type GatewayPrivacyMeta,
  type LlmEnv,
  type PrivacyMode,
} from "./llm.ts";
import { createB2Store, type B2Env } from "./objects.ts";

type Row = {
  id: string;
  tenant_id: string;
  contract_id: string;
  claim_id: string;
  result_status: CheckResult["status"];
  result_json: string;
  content_hash: string;
  created_at: string;
  updated_at: string;
};

type StoredClaimRow = {
  id: string;
  run_id: string;
  contract_id: string;
  contract_version: number;
  claim_key: string;
  status: CheckResult["status"];
  reason_code: string;
  checker_version: string;
  scope_ref: string;
  predicate: string;
  canonical_repr_json: string;
  is_stale: number;
};

type StoredEvidenceRow = {
  id: string;
  run_id: string;
  claim_id: string;
  evidence_kind: string;
  content_hash: string;
  manifest_signature: string | null;
  is_stale: number;
  payload_json: string;
};

type StoredLineageRow = {
  parent_id: string;
  parent_kind: string;
  child_id: string;
  child_kind: string;
  relation: string;
};

type StoredContractRow = {
  id: string;
  version: number;
  title: string;
  adapter: string;
  classification: string;
  spec_json: string;
  spec_hash: string;
  assumptions_json: string;
  created_by: string;
  created_at: string;
};

type StoredEventRow = {
  sequence_number: number;
  event_type: string;
  safe_event_data: string;
  created_at: string;
};

type StoredPrivacyDecisionRow = {
  id: string;
  run_id: string | null;
  mode: string;
  policy_version: number;
  classification: string;
  provider: string;
  decision: string;
  egress_allowed: number;
  reason_codes_json: string;
  detector_hits_json: string;
  payload_sha256: string | null;
  created_at: string;
};

type StoredAuditRow = {
  id: string;
  actor_id: string;
  action: string;
  resource_id: string;
  created_at: string;
};

const headers = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};
const reply = (data: unknown, status = 200) => Response.json(data, { status, headers });
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const provenance = (
  kind: "local_rules" | "local_verifier" | "llm",
  extra: { llm_used?: boolean; candidate_source?: string } = {},
) => ({
  kind,
  knowledge_base_used: false,
  llm_used: extra.llm_used ?? kind === "llm",
  ...(extra.candidate_source ? { candidate_source: extra.candidate_source } : {}),
});

async function hash(s: string): Promise<string> {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, "0")).join("");
}

function prettyCandidate(candidate: string): string {
  if (candidate === "FALSE") return "no real solution";
  if (candidate === "TRUE") return "all real numbers";
  return candidate;
}

function formatEvaluationLines(ev: EvaluationTrace): string[] {
  const assign = Object.entries(ev.assignment).map(([k, v]) => `${k} ${v.startsWith("in ") ? v : `= ${v}`}`).join(", ");
  const kindLabel =
    ev.failure_kind === "domain_violation"
      ? "domain violation (spurious solution)"
      : ev.failure_kind === "lost_solution"
        ? "missing (lost) solution"
        : ev.failure_kind === "spurious_solution"
          ? "spurious (invalid) solution"
          : "disagreement";

  const origDetail = ev.predicate_note
    ? `${ev.predicate_value} (${ev.predicate_note})`
    : ev.predicate_lhs != null && ev.predicate_rhs != null
      ? `${ev.predicate_value} (LHS = ${ev.predicate_lhs}, RHS = ${ev.predicate_rhs})`
      : ev.predicate_value;

  const propDetail = ev.candidate_note
    ? `${ev.candidate_value} (${ev.candidate_note})`
    : ev.candidate_lhs != null && ev.candidate_rhs != null
      ? `${ev.candidate_value} (LHS = ${ev.candidate_lhs}, RHS = ${ev.candidate_rhs})`
      : ev.candidate_value;

  return [
    `At ${assign} (${kindLabel}):`,
    `Original \`${ev.predicate_expr}\` → ${origDetail}.`,
    `Proposed \`${prettyCandidate(ev.candidate_expr)}\` → ${propDetail}.`,
  ];
}

function buildEvidenceExplanation(r: CheckResult): {
  headline: string;
  summary: string;
  counterexample_text: string | null;
  explanation: {
    original_claim: string;
    proposed_answer: string;
    variable: string | null;
    evidence_steps: string[];
    conclusion: string;
    assumptions: string[];
    not_established: string;
    evaluation: EvaluationTrace | null;
  };
} {
  const sourceDesc =
    r.candidate_source === "local_solver"
      ? " (candidate generated locally, then independently checked)"
      : r.candidate_source === "llm_proposed"
        ? " (candidate proposed by DeepSeek, then independently checked)"
        : "";
  const candDisplay = prettyCandidate(r.candidate);
  const steps = r.evidence_steps ?? [];
  const assumptions = r.assumptions ?? [`Variable ${r.variable} ranges over the real numbers (ℝ).`];
  const notEstablished =
    r.not_established ??
    (r.status === "PROVED_SCOPED"
      ? "Complex solutions, symbolic parameters, and expressions outside the stated real domain were not checked."
      : r.status === "DISPROVED"
        ? "A complete repaired solution set was not proved by this counterexample alone."
        : "Neither equivalence nor falsehood was established.");

  const conclusion =
    r.explanation?.conclusion ??
    (r.status === "PROVED_SCOPED"
      ? `Proved over ℝ (${r.variable} ∈ ℝ): the claim and proposed answer share the same real solution set.`
      : r.status === "DISPROVED"
        ? `Disproved: an exact witness violates equivalence between the claim and proposed answer.`
        : `Inconclusive (UNKNOWN): reason code ${r.reason_code}.`);

  const headline =
    r.status === "PROVED_SCOPED"
      ? "The proposed answer is equivalent"
      : r.status === "DISPROVED"
        ? r.reason_code === "DOMAIN_VIOLATION"
          ? "The proposed answer violates the domain"
          : "The proposed answer has a counterexample"
        : "Verification is inconclusive";

  let counterexample_text: string | null = null;
  if (r.evaluation) {
    counterexample_text = formatEvaluationLines(r.evaluation).join(" ");
  } else if (r.witness) {
    counterexample_text = Object.entries(r.witness)
      .map(([k, v]) => `${k} ${v.startsWith("in ") ? v : `= ${v}`}`)
      .join(", ");
  }

  const evidenceSection = steps.length
    ? steps.join(" ")
    : counterexample_text
      ? counterexample_text
      : `Checker reason code: ${r.reason_code}.`;

  const summary = [
    `**Claim & proposed answer:** Original claim \`${r.predicate}\` with proposed answer \`${candDisplay}\`${sourceDesc}.`,
    `**Evidence:** ${evidenceSection}`,
    `**Conclusion & assumptions:** ${conclusion} Assumptions: ${assumptions.join(" ")}`,
    `**Not established:** ${notEstablished}`,
  ].join("\n\n");

  return {
    headline,
    summary,
    counterexample_text,
    explanation: {
      original_claim: r.predicate,
      proposed_answer: candDisplay,
      variable: r.variable ?? null,
      evidence_steps: steps,
      conclusion,
      assumptions,
      not_established: notEstablished,
      evaluation: r.evaluation ?? null,
    },
  };
}

function summary(row: Row, storedClaims?: StoredClaimRow[]) {
  const result = JSON.parse(row.result_json) as CheckResult;
  const variable = result.variable || "x";
  const claims =
    storedClaims && storedClaims.length > 0
      ? storedClaims.map((c) => ({
          id: c.id,
          claim_key: c.claim_key,
          status: c.status,
          reason_code: c.reason_code,
          is_stale: Boolean(c.is_stale),
          checker_version: c.checker_version || CHECKER,
          scope_ref: c.scope_ref,
          predicate: c.predicate,
        }))
      : [
          {
            id: row.claim_id,
            claim_key: "solution_equivalence",
            status: result.status,
            reason_code: result.reason_code,
            is_stale: false,
            checker_version: result.checker_version || CHECKER,
            scope_ref: `real numbers, single variable ${variable}`,
            predicate: result.predicate,
          },
        ];
  return {
    id: row.id,
    tenant_id: row.tenant_id,
    contract_id: row.contract_id,
    parent_run_id: null,
    state: "COMPLETED",
    result_status: row.result_status,
    local_only: result.candidate_source !== "llm_proposed",
    blocking_reason: null,
    repair_cycles_used: 0,
    max_repair_cycles: 0,
    cancel_requested: false,
    summary: { predicate: result.predicate, candidate: result.candidate },
    created_at: row.created_at,
    updated_at: row.updated_at,
    claims,
  };
}

function askResult(
  row: Row,
  privacy: GatewayPrivacyMeta,
  llmUsedForCandidate = false,
) {
  const r = JSON.parse(row.result_json) as CheckResult;
  const exp = buildEvidenceExplanation(r);
  const candidateSource = r.candidate_source ?? "user";
  return {
    outcome: "verified",
    run_id: row.id,
    contract_id: row.contract_id,
    adapter: "algebra",
    status: r.status,
    verification_status: r.status,
    verified: r.status === "PROVED_SCOPED",
    state: "COMPLETED",
    private_mode: !llmUsedForCandidate,
    predicate: r.predicate,
    candidate: r.candidate,
    variable: r.variable,
    candidate_source: candidateSource,
    provenance: provenance("local_verifier", { llm_used: llmUsedForCandidate, candidate_source: candidateSource }),
    headline: exp.headline,
    summary: exp.summary,
    explanation: exp.explanation,
    counterexample_text: exp.counterexample_text,
    counterexample_assignment: r.witness ?? null,
    assumptions: exp.explanation.assumptions,
    not_established: exp.explanation.not_established,
    evidence: {
      checker_version: r.checker_version || CHECKER,
      content_hash: row.content_hash,
      manifest_signature: null,
      steps: exp.explanation.evidence_steps,
      evaluation: exp.explanation.evaluation,
      not_established: exp.explanation.not_established,
      obligations: [
        {
          obligation: "Solution equivalence",
          status: r.status,
          reason_code: r.reason_code,
          duration_ms: 0,
          witness: r.witness ?? null,
        },
      ],
      lineage: [
        {
          parent_id: row.contract_id,
          parent_kind: "contract",
          child_id: row.claim_id,
          child_kind: "claim",
          relation: "verified_under",
        },
      ],
    },
    privacy,
  };
}

async function persistAndRespond(
  db: D1Database,
  tenant: string,
  user: string,
  result: CheckResult,
  opts: {
    llmUsedForCandidate?: boolean;
    classification?: Classification;
    privacy?: GatewayPrivacyMeta;
    privacyDecisionId?: string | null;
  } = {},
): Promise<Response> {
  const llmUsedForCandidate = opts.llmUsedForCandidate ?? false;
  const classification = opts.classification ?? "unclassified";
  const policy = await db
    .prepare("SELECT MAX(version) AS version FROM privacy_policies WHERE tenant_id=?")
    .bind(tenant)
    .first<{ version: number | null }>();
  const policyVersion = opts.privacy?.policy_version || (policy?.version ?? 1);
  const privacyMeta: GatewayPrivacyMeta =
    opts.privacy ?? {
      mode: "private",
      classification,
      provider: "none",
      decision: "LOCAL_ONLY",
      egress_allowed: false,
      policy_version: policyVersion,
      reason_codes: ["NO_EXTERNAL_EGRESS"],
      detector_hits: [],
      payload_sha256: null,
    };

  const now = new Date().toISOString();
  const id = crypto.randomUUID();
  const contractId = crypto.randomUUID();
  const claimId = crypto.randomUUID();
  const evidenceId = crypto.randomUUID();
  const serialized = JSON.stringify(result);
  const contentHash = await hash(serialized);
  const contractSpec = {
    adapter: "algebra",
    variable: result.variable,
    predicate: result.predicate,
    candidate: result.candidate,
    domain_constraints: result.domain_constraints,
  };
  const contractSpecJson = JSON.stringify(contractSpec);
  const contractSpecHash = await hash(contractSpecJson);
  const assumptionsJson = JSON.stringify(result.assumptions ?? []);
  const canonicalReprJson = JSON.stringify({ predicate: result.predicate, candidate: result.candidate });
  const exp = buildEvidenceExplanation(result);
  const evidencePayloadJson = JSON.stringify({ ...result, explanation: exp.explanation });

  await db.batch([
    db
      .prepare(
        "INSERT INTO contracts(id,tenant_id,version,title,adapter,classification,spec_json,spec_hash,assumptions_json,created_by,created_at) VALUES (?,?,1,?,'algebra',?,?,?,?,?,?)",
      )
      .bind(
        contractId,
        tenant,
        `Verify ${result.predicate}`,
        classification,
        contractSpecJson,
        contractSpecHash,
        assumptionsJson,
        user,
        now,
      ),
    db
      .prepare(
        "INSERT INTO verification_runs(id,tenant_id,contract_id,claim_id,created_by,result_status,result_json,content_hash,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
      )
      .bind(id, tenant, contractId, claimId, user, result.status, serialized, contentHash, now, now),
    db
      .prepare(
        "INSERT INTO claims(id,tenant_id,run_id,contract_id,contract_version,claim_key,status,reason_code,checker_version,scope_ref,predicate,canonical_repr_json,is_stale,created_at) VALUES (?,?,?,?,1,'solution_equivalence',?,?,?,?,?,?,0,?)",
      )
      .bind(
        claimId,
        tenant,
        id,
        contractId,
        result.status,
        result.reason_code,
        result.checker_version || CHECKER,
        `real numbers, single variable ${result.variable || "x"}`,
        result.predicate,
        canonicalReprJson,
        now,
      ),
    db
      .prepare(
        "INSERT INTO evidence_records(id,tenant_id,run_id,claim_id,evidence_kind,content_hash,manifest_signature,is_stale,payload_json,created_at) VALUES (?,?,?,?,'verification_result',?,NULL,0,?,?)",
      )
      .bind(evidenceId, tenant, id, claimId, contentHash, evidencePayloadJson, now),
    db
      .prepare(
        "INSERT INTO lineage_edges(id,tenant_id,parent_id,parent_kind,child_id,child_kind,relation,created_at) VALUES (?, ?, ?, 'contract', ?, 'claim', 'verified_under', ?)",
      )
      .bind(crypto.randomUUID(), tenant, contractId, claimId, now),
    db
      .prepare(
        "INSERT INTO lineage_edges(id,tenant_id,parent_id,parent_kind,child_id,child_kind,relation,created_at) VALUES (?, ?, ?, 'claim', ?, 'evidence', 'supported_by', ?)",
      )
      .bind(crypto.randomUUID(), tenant, claimId, evidenceId, now),
    db
      .prepare(
        "INSERT INTO run_events(run_id,tenant_id,sequence_number,event_type,safe_event_data,created_at) VALUES (?,?,1,'run.submitted',?,?)",
      )
      .bind(id, tenant, JSON.stringify({ state: "QUEUED", adapter: "algebra" }), now),
    db
      .prepare(
        "INSERT INTO run_events(run_id,tenant_id,sequence_number,event_type,safe_event_data,created_at) VALUES (?,?,2,'contract.validated',?,?)",
      )
      .bind(id, tenant, JSON.stringify({ state: "VALIDATING", contract_version: 1, spec_hash: contractSpecHash }), now),
    db
      .prepare(
        "INSERT INTO run_events(run_id,tenant_id,sequence_number,event_type,safe_event_data,created_at) VALUES (?,?,3,'verification.started',?,?)",
      )
      .bind(id, tenant, JSON.stringify({ state: "RUNNING", checker_version: result.checker_version || CHECKER }), now),
    db
      .prepare(
        "INSERT INTO run_events(run_id,tenant_id,sequence_number,event_type,safe_event_data,created_at) VALUES (?,?,4,'verification.completed',?,?)",
      )
      .bind(id, tenant, JSON.stringify({ state: "COMPLETED", status: result.status, reason_code: result.reason_code }), now),
    opts.privacyDecisionId
      ? db
          .prepare("UPDATE privacy_decisions SET run_id=? WHERE id=? AND tenant_id=?")
          .bind(id, opts.privacyDecisionId, tenant)
      : db
          .prepare(
            `INSERT INTO privacy_decisions
             (id,tenant_id,run_id,mode,policy_version,classification,provider,decision,egress_allowed,reason_codes_json,detector_hits_json,payload_sha256,created_at)
             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)`,
          )
          .bind(
            crypto.randomUUID(),
            tenant,
            id,
            privacyMeta.mode,
            privacyMeta.policy_version,
            privacyMeta.classification,
            privacyMeta.provider,
            privacyMeta.decision,
            privacyMeta.egress_allowed ? 1 : 0,
            JSON.stringify(privacyMeta.reason_codes),
            JSON.stringify(privacyMeta.detector_hits),
            privacyMeta.payload_sha256,
            now,
          ),
    db
      .prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id,created_at) VALUES (?,?,?,'verification.completed',?,?)")
      .bind(crypto.randomUUID(), tenant, user, id, now),
  ]);
  return reply(
    askResult(
      {
        id,
        tenant_id: tenant,
        contract_id: contractId,
        claim_id: claimId,
        result_status: result.status,
        result_json: serialized,
        content_hash: contentHash,
        created_at: now,
        updated_at: now,
      },
      privacyMeta,
      llmUsedForCandidate,
    ),
  );
}

function privacyBlockedResponse(msg: string, privacy: GatewayPrivacyMeta): Response {
  return reply({
    outcome: "chat",
    headline: "",
    summary: msg,
    verified: false,
    verification_status: "UNVERIFIED",
    private_mode: true,
    provenance: provenance("local_rules"),
    privacy,
  });
}

function privacyDeniedMessage(privacy: GatewayPrivacyMeta): string {
  switch (privacy.decision) {
    case "PROVIDER_NOT_CONFIGURED":
      return "The LLM is not configured. Ask the administrator to set DEEPSEEK_API_KEY on the Worker.";
    case "CLASSIFICATION_DENIED":
      return `Blocked by privacy policy: classification '${privacy.classification}' is not permitted for external processing. Only explicitly approved classifications can leave Axiara.`;
    case "POLICY_DENIED":
      return "External processing is disabled by workspace policy. An owner can enable it in Shield & privacy.";
    case "SHIELD_DENIED":
      return "Shield blocked this request because it contains flagged content or exceeds limits. Remove the flagged content and try again.";
    case "RATE_LIMITED":
      return "The LLM request limit has been reached. Try again later.";
    case "INVALID_PROJECTION_SCHEMA":
      return "The outbound task projection failed strict schema validation and was not sent.";
    default:
      return "External processing was blocked by Axiara Shield.";
  }
}

function extractProposedCandidateJson(raw: string): string | null {
  const cleaned = raw.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "").trim();
  try {
    const parsed = JSON.parse(cleaned) as Record<string, unknown>;
    if (typeof parsed.candidate === "string" && parsed.candidate.trim() && parsed.candidate.length <= 256) {
      return parsed.candidate.trim();
    }
  } catch {
    return null;
  }
  return null;
}

export async function createAsk(
  db: D1Database,
  tenant: string,
  user: string,
  body: unknown,
  env: LlmEnv = {},
): Promise<Response> {
  if (!body || typeof body !== "object" || Array.isArray(body)) return reply({ reason_code: "INVALID_ASK" }, 422);
  const b = body as Record<string, unknown>;
  if (
    typeof b.prompt !== "string" ||
    !b.prompt.trim() ||
    b.prompt.length > 4000 ||
    (b.proposed_answer != null && (typeof b.proposed_answer !== "string" || b.proposed_answer.length > 1000)) ||
    (b.privacy_mode != null && (typeof b.privacy_mode !== "string" || !VALID_PRIVACY_MODES.has(b.privacy_mode))) ||
    (b.classification != null && (typeof b.classification !== "string" || !VALID_CLASSIFICATIONS.has(b.classification))) ||
    (b.private_mode != null && typeof b.private_mode !== "boolean") ||
    (b.attachment_name != null && (typeof b.attachment_name !== "string" || b.attachment_name.length > 128))
  ) {
    return reply({ reason_code: "INVALID_ASK" }, 422);
  }
  const convRes = await ensureConversationForAsk(db, tenant, user, b.conversation_id, b.prompt);
  if (!convRes.ok) return convRes.response;

  // Fill follow-up history from persisted D1 turns when the caller omits or sends empty history.
  let effectiveBody = b;
  if (
    !convRes.created &&
    convRes.conversationId &&
    (b.history == null || (Array.isArray(b.history) && b.history.length === 0))
  ) {
    const serverHistory = await loadConversationHistory(db, tenant, user, convRes.conversationId, 4);
    if (serverHistory.length > 0) {
      effectiveBody = { ...b, history: serverHistory };
    }
  }

  const response = await executeAskInner(db, tenant, user, effectiveBody, b.prompt, env);
  const payload = (await response.json()) as Record<string, unknown>;
  const attachmentName = typeof b.attachment_name === "string" && b.attachment_name.trim() ? b.attachment_name.trim() : null;
  const saved = await saveConversationTurn(db, {
    tenant,
    user,
    conversationId: convRes.conversationId,
    conversationTitle: convRes.conversationTitle,
    created: convRes.created,
    prompt: b.prompt.trim(),
    attachmentName,
    responseBody: payload,
  });
  return reply({ ...payload, ...saved }, response.status);
}

async function executeAskInner(
  db: D1Database,
  tenant: string,
  user: string,
  b: Record<string, unknown>,
  promptRaw: string,
  env: LlmEnv = {},
): Promise<Response> {

  // Explicit privacy mode resolution — defaults fail-closed to "private" and "unclassified".
  let explicitMode: PrivacyMode | "legacy_opt_in";
  if (typeof b.privacy_mode === "string") {
    explicitMode = b.privacy_mode as PrivacyMode;
  } else if (b.private_mode === true) {
    explicitMode = "private";
  } else if (b.private_mode === false) {
    explicitMode = "legacy_opt_in";
  } else {
    explicitMode = "private";
  }
  const classification: Classification =
    typeof b.classification === "string" ? (b.classification as Classification) : "unclassified";

  const local = { private_mode: true, provenance: provenance("local_rules") };
  if (b.attachment_content) {
    return reply({
      ...local,
      outcome: "needs_clarification",
      headline: "Dataset verification is not available here yet",
      summary: "This Workers deployment currently supports a restricted algebra checker. CSV and SQL verification require the full engine.",
    });
  }

  const promptText = promptRaw.trim();
  const proposedText = typeof b.proposed_answer === "string" && b.proposed_answer.trim() ? b.proposed_answer : undefined;

  // 1. Explicit equation + proposed answer -> deterministic local verifier directly
  const explicitResult = verifyAsk(promptRaw, proposedText);
  if (explicitResult) {
    return persistAndRespond(db, tenant, user, explicitResult, { llmUsedForCandidate: false, classification });
  }

  // 2. If a proposed answer was supplied (in the field or embedded in the prompt) but could
  //    not be verified directly, fail closed instead of substituting a generated candidate.
  const proposedInPrompt = hasProposedAnswerInPrompt(promptRaw);
  const mathIntent = detectMathIntent(promptRaw, proposedText);
  if (proposedText || (proposedInPrompt && mathIntent)) {
    return reply({
      ...local,
      outcome: "needs_clarification",
      verification_status: "UNVERIFIED",
      verified: false,
      badge: "Unverified",
      headline: "Could not verify the proposed answer as written",
      summary:
        "Axiara detected a proposed answer, but could not parse or check it with this Workers verifier. " +
        "No replacement answer was generated or marked verified. Rewrite the claim and proposed answer using supported real-algebra syntax.",
      suggestions: [
        "Check x² = 4 with answer x = 2 OR x = -2",
        "Check (x² - 1)/(x - 1) = 2 with answer x = 1",
        "Check x² = 0 with answer x = 0",
      ],
    });
  }

  // 3. Mathematical verification intent WITHOUT proposed answer (e.g., "Solve x + 1 = 3")
  if (mathIntent) {
    if (mathIntent.parse_ok) {
      // 2a. Parameterized expression -> record honest UNKNOWN instead of sending to unchecked chat
      if (mathIntent.parameters.length > 0) {
        const paramResult = verifyClaim(mathIntent.predicate, "TRUE", { candidate_source: "user" });
        if (paramResult && paramResult.status === "UNKNOWN") {
          const cleanUnknown: CheckResult = {
            ...paramResult,
            candidate: "(none provided)",
            explanation: {
              ...paramResult.explanation,
              proposed_answer: "(none provided)",
            },
          };
          return persistAndRespond(db, tenant, user, cleanUnknown, { llmUsedForCandidate: false, classification });
        }
      }

      // 2b. Try deterministic local candidate generation, then INDEPENDENTLY verify it!
      const localCand = generateLocalCandidate(mathIntent.predicate, mathIntent.variable);
      if (localCand) {
        const checked = verifyClaim(mathIntent.predicate, localCand.candidate, { candidate_source: "local_solver" });
        if (checked) {
          const enriched: CheckResult = {
            ...checked,
            evidence_steps: [...localCand.steps, ...checked.evidence_steps],
            explanation: {
              ...checked.explanation,
              evidence_steps: [...localCand.steps, ...checked.evidence_steps],
            },
          };
          return persistAndRespond(db, tenant, user, enriched, { llmUsedForCandidate: false, classification });
        }
      }

      // 2c. If local candidate wasn't possible, request a structured candidate via the strict typed-projection
      // gateway ONLY when explicitly opted into typed_projection (or legacy private_mode: false), and ALWAYS
      // pass the candidate through the independent verifier!
      if (explicitMode === "auto" || explicitMode === "typed_projection" || explicitMode === "legacy_opt_in") {
        const projection = projectAlgebraCandidate(mathIntent.variable, mathIntent.predicate);
        if (projection) {
          const sysPrompt =
            'Input is a strict JSON object {"task_type":"algebra_candidate","variable":"...","equation":"..."}. ' +
            'Return ONLY valid JSON: {"candidate":"<solution>"}. Use exact rational math syntax with the equation variable, ' +
            'OR/AND if multiple roots/intervals, "no solution" if none over the reals, or "all reals" if every real satisfies it. Do not explain.';
          const gw = await sendThroughGateway({
            env,
            db,
            tenant,
            user,
            mode: "typed_projection",
            classification,
            payload: { kind: "typed_projection", task: projection, systemPrompt: sysPrompt },
          });
          if (gw.ok) {
            const candidate = extractProposedCandidateJson(gw.text);
            if (candidate) {
              const checked = verifyClaim(mathIntent.predicate, candidate, { candidate_source: "llm_proposed" });
              if (checked) {
                return persistAndRespond(db, tenant, user, checked, {
                  llmUsedForCandidate: true,
                  classification,
                  privacy: gw.privacy,
                  privacyDecisionId: gw.decisionId,
                });
              }
            }
            return reply({
              outcome: "chat",
              headline: explicitMode === "auto" ? "" : "Unverified",
              summary:
                `Axiara detected a math question (\`${mathIntent.predicate}\`) and sent a typed projection to DeepSeek, ` +
                `but the candidate could not be parsed or independently checked by this Workers verifier.\n\n` +
                `Supply an explicit proposed answer using supported real-algebra syntax to verify it locally.`,
              model: gw.model,
              verified: false,
              verification_status: "UNVERIFIED",
              ...(explicitMode === "auto" ? {} : { badge: "Unverified" }),
              private_mode: false,
              provenance: provenance("llm", { llm_used: true }),
              privacy: { ...gw.privacy, reason_codes: [...gw.privacy.reason_codes, "CANDIDATE_UNVERIFIABLE"] },
            });
          }
          if (explicitMode === "typed_projection" || explicitMode === "auto") {
            return reply({
              ...local,
              outcome: "needs_clarification",
              verification_status: "UNVERIFIED",
              verified: false,
              ...(explicitMode === "auto" ? {} : { badge: "Unverified" }),
              headline: "Could not request an external math candidate",
              summary: privacyDeniedMessage(gw.privacy),
              privacy: gw.privacy,
              suggestions: [
                `Verify ${mathIntent.predicate} with answer ${mathIntent.variable} = 0`,
                "Check x² = 4 with answer x = 2 OR x = -2",
              ],
            });
          }
        }
      }

      // Local-only / unconfigured / policy denied -> NEVER fake a verified answer
      return reply({
        ...local,
        outcome: "needs_clarification",
        verification_status: "UNVERIFIED",
        verified: false,
        badge: "Unverified",
        headline: "Mathematical claim detected — provide a proposed answer",
        summary:
          `Axiara recognized the expression \`${mathIntent.predicate}\` (variable \`${mathIntent.variable}\`), ` +
          `but could not generate an exact rational candidate automatically in this Workers deployment ` +
          `(for example, irrational roots or unsupported forms). Provide a proposed answer to check it directly.`,
        suggestions: [
          `Verify ${mathIntent.predicate} with answer ${mathIntent.variable} = 0`,
          "Check x² = 4 with answer x = 2 OR x = -2",
          "Check x² = 0 with answer x = 0",
        ],
      });
    }

    // Unparseable math intent (e.g., "Solve sin(x) = 1"): in auto mode, fall through to the Shield-filtered LLM.
    if (explicitMode !== "auto") {
      return reply({
        ...local,
        outcome: "needs_clarification",
        verification_status: "UNVERIFIED",
        verified: false,
        badge: "Unverified",
        headline: "Mathematical expression outside supported syntax",
        summary:
          `Axiara recognized a mathematical request (\`${mathIntent.raw_formula}\`), but this Workers verifier ` +
          `cannot parse or verify it (only rational and polynomial equations/inequalities using +, -, *, /, ^ with integer exponents are supported). ` +
          `No answer was marked verified.`,
        suggestions: [
          "Solve x + 1 = 3",
          "Check y² = 0 with answer y = 0",
          "Check (x² - 1)/(x - 1) = 2 with answer x = 1",
        ],
      });
    }
  }

  // 4. Ordinary non-math requests respect explicit privacy mode
  if (explicitMode === "private") {
    return reply({
      ...local,
      outcome: "chat",
      headline: "",
      verified: false,
      verification_status: "UNVERIFIED",
      summary: "Private verification mode kept this request local. Select Approved math for typed math projections or External chat to send prompts to DeepSeek.",
      privacy: {
        mode: "private",
        classification,
        provider: "none",
        decision: "LOCAL_ONLY",
        egress_allowed: false,
        policy_version: 0,
        reason_codes: ["LOCAL_ONLY_REQUESTED"],
        detector_hits: [],
        payload_sha256: null,
      },
    });
  }

  if (explicitMode === "typed_projection") {
    return reply({
      ...local,
      outcome: "needs_clarification",
      headline: "Typed projection mode requires a supported math task",
      verified: false,
      verification_status: "UNVERIFIED",
      summary:
        "No prompt or conversation history was sent to DeepSeek. Typed projection mode only sends approved structured math tasks; switch to External chat if you want general conversation.",
      privacy: {
        mode: "typed_projection",
        classification,
        provider: "none",
        decision: "MODE_TASK_MISMATCH",
        egress_allowed: false,
        policy_version: 0,
        reason_codes: ["NOT_A_TYPED_PROJECTION_TASK"],
        detector_hits: [],
        payload_sha256: null,
      },
    });
  }

  // 5. Explicit opt-in External chat or automatic conversation mode — ALWAYS filtered through Privacy Shield!
  const isAuto = explicitMode === "auto";
  const gw = await sendThroughGateway({
    env,
    db,
    tenant,
    user,
    mode: isAuto ? "auto" : "external_chat",
    classification,
    redactBeforeSend: isAuto,
    payload: { kind: "external_chat", prompt: promptText, history: b.history },
  });
  if (!gw.ok) {
    if (gw.providerFailed) {
      return reply({
        outcome: "chat",
        headline: "",
        summary: "DeepSeek did not return a valid response. Check the API key, balance and provider status, then try again.",
        verified: false,
        verification_status: "UNVERIFIED",
        private_mode: false,
        provenance: provenance("local_rules"),
        privacy: gw.privacy,
      });
    }
    return privacyBlockedResponse(privacyDeniedMessage(gw.privacy), gw.privacy);
  }
  return reply({
    outcome: "chat",
    headline: "",
    summary: gw.text,
    model: gw.model,
    verified: false,
    verification_status: "UNVERIFIED",
    private_mode: false,
    provenance: provenance("llm", { llm_used: true }),
    privacy: gw.privacy,
  });
}

export async function readRuns(request: Request, db: D1Database, tenant: string): Promise<Response | null> {
  if (request.method !== "GET") return null;
  const url = new URL(request.url);
  const path = url.pathname;
  if (path === "/v1/runs") {
    const rows = await db
      .prepare("SELECT * FROM verification_runs WHERE tenant_id=? ORDER BY created_at DESC LIMIT 100")
      .bind(tenant)
      .all<Row>();
    const claimsByRun = new Map<string, StoredClaimRow[]>();
    if (rows.results.length > 0) {
      const claimRows = await db
        .prepare("SELECT * FROM claims WHERE tenant_id=? ORDER BY created_at ASC")
        .bind(tenant)
        .all<StoredClaimRow>();
      for (const c of claimRows.results) {
        const list = claimsByRun.get(c.run_id) ?? [];
        list.push(c);
        claimsByRun.set(c.run_id, list);
      }
    }
    return reply({ runs: rows.results.map((r) => summary(r, claimsByRun.get(r.id))) });
  }
  const contractMatch = path.match(/^\/v1\/contracts\/([^/]+)$/);
  if (contractMatch) {
    const cid = contractMatch[1];
    if (!uuid.test(cid)) return reply({ reason_code: "NOT_FOUND" }, 404);
    const c = await db
      .prepare("SELECT * FROM contracts WHERE tenant_id=? AND id=?")
      .bind(tenant, cid)
      .first<StoredContractRow>();
    if (!c) return reply({ reason_code: "NOT_FOUND" }, 404);
    return reply({
      id: c.id,
      tenant_id: tenant,
      version: c.version,
      title: c.title,
      adapter: c.adapter,
      classification: c.classification,
      canonical_spec: JSON.parse(c.spec_json),
      spec_hash: c.spec_hash,
      assumptions: JSON.parse(c.assumptions_json),
      created_by: c.created_by,
      created_at: c.created_at,
    });
  }
  const run = path.match(/^\/v1\/runs\/([^/]+)(\/events)?$/);
  const claim = path.match(/^\/v1\/claims\/([^/]+)\/evidence$/);
  if (!run && !claim) return null;
  const id = (run ?? claim)![1];
  if (!uuid.test(id)) return reply({ reason_code: "NOT_FOUND" }, 404);

  if (run?.[2]) {
    const runRow = await db
      .prepare("SELECT id FROM verification_runs WHERE tenant_id=? AND id=?")
      .bind(tenant, id)
      .first<{ id: string }>();
    if (!runRow) return reply({ reason_code: "NOT_FOUND" }, 404);
    let cursor = 0;
    const afterParam = url.searchParams.get("after_seq");
    const lastEventHeader = request.headers.get("Last-Event-ID");
    for (const raw of [afterParam, lastEventHeader]) {
      if (raw == null || !raw.trim()) continue;
      if (!/^\d+$/.test(raw.trim())) {
        return reply({ reason_code: "INVALID_LAST_EVENT_ID" }, 422);
      }
      cursor = Math.max(cursor, Number(raw.trim()));
    }
    const events = await db
      .prepare(
        "SELECT sequence_number,event_type,safe_event_data,created_at FROM run_events WHERE tenant_id=? AND run_id=? AND sequence_number > ? ORDER BY sequence_number ASC LIMIT 500",
      )
      .bind(tenant, id, cursor)
      .all<StoredEventRow>();
    const streamBody =
      events.results.length > 0
        ? events.results
            .map(
              (ev) =>
                `id: ${ev.sequence_number}\nevent: ${ev.event_type}\ndata: ${JSON.stringify({
                  ...JSON.parse(ev.safe_event_data),
                  timestamp: ev.created_at,
                })}\n\n`,
            )
            .join("")
        : ": no-events\n\n";
    return new Response(streamBody, {
      headers: {
        ...headers,
        "Content-Type": "text/event-stream",
        "X-Event-Source": "persisted",
      },
    });
  }

  if (claim) {
    const storedClaim = await db
      .prepare("SELECT * FROM claims WHERE tenant_id=? AND id=?")
      .bind(tenant, id)
      .first<StoredClaimRow>();
    if (storedClaim) {
      const [evRows, edgeRows, contractRow, runRow] = await Promise.all([
        db
          .prepare("SELECT * FROM evidence_records WHERE tenant_id=? AND claim_id=? ORDER BY created_at ASC")
          .bind(tenant, storedClaim.id)
          .all<StoredEvidenceRow>(),
        db
          .prepare(
            "SELECT parent_id,parent_kind,child_id,child_kind,relation FROM lineage_edges WHERE tenant_id=? AND (child_id=? OR parent_id=?) ORDER BY created_at ASC",
          )
          .bind(tenant, storedClaim.id, storedClaim.id)
          .all<StoredLineageRow>(),
        db
          .prepare("SELECT * FROM contracts WHERE tenant_id=? AND id=?")
          .bind(tenant, storedClaim.contract_id)
          .first<StoredContractRow>(),
        db
          .prepare("SELECT * FROM verification_runs WHERE tenant_id=? AND id=?")
          .bind(tenant, storedClaim.run_id)
          .first<Row>(),
      ]);
      const result = runRow ? (JSON.parse(runRow.result_json) as CheckResult) : null;
      const exp = result ? buildEvidenceExplanation(result) : null;
      return reply({
        claim: {
          id: storedClaim.id,
          claim_key: storedClaim.claim_key,
          status: storedClaim.status,
          reason_code: storedClaim.reason_code,
          is_stale: Boolean(storedClaim.is_stale),
          checker_version: storedClaim.checker_version || CHECKER,
          scope_ref: storedClaim.scope_ref,
          predicate: storedClaim.predicate,
          run_id: storedClaim.run_id,
          scope_hash: evRows.results[0]?.content_hash ?? runRow?.content_hash ?? "",
          canonical_repr: JSON.parse(storedClaim.canonical_repr_json),
          contract_version: storedClaim.contract_version,
        },
        contract: contractRow
          ? {
              id: contractRow.id,
              version: contractRow.version,
              title: contractRow.title,
              adapter: contractRow.adapter,
              classification: contractRow.classification,
              spec_hash: contractRow.spec_hash,
              assumptions: JSON.parse(contractRow.assumptions_json),
              created_at: contractRow.created_at,
            }
          : null,
        checks: [
          {
            id: storedClaim.id,
            obligation: "Solution equivalence",
            status: storedClaim.status,
            reason_code: storedClaim.reason_code,
            checker_version: storedClaim.checker_version || CHECKER,
            duration_ms: 0,
            details: {
              ...(result?.witness ? { witness: result.witness } : {}),
              ...(exp?.explanation.evaluation ? { evaluation: exp.explanation.evaluation } : {}),
              evidence_steps: exp?.explanation.evidence_steps ?? [],
              assumptions: exp?.explanation.assumptions ?? [],
              not_established: exp?.explanation.not_established ?? "",
            },
          },
        ],
        evidence: evRows.results.map((ev) => ({
          id: ev.id,
          evidence_kind: ev.evidence_kind,
          content_hash: ev.content_hash,
          manifest_signature: ev.manifest_signature,
          is_stale: Boolean(ev.is_stale),
          payload: JSON.parse(ev.payload_json),
        })),
        lineage_kind: "stored",
        lineage: edgeRows.results,
      });
    }

    // Legacy fallback for pre-migration verification_runs rows without stored contract/claim/edge rows.
    const legacyRow = await db
      .prepare("SELECT * FROM verification_runs WHERE tenant_id=? AND claim_id=?")
      .bind(tenant, id)
      .first<Row>();
    if (!legacyRow) return reply({ reason_code: "NOT_FOUND" }, 404);
    const result = JSON.parse(legacyRow.result_json) as CheckResult;
    const base = summary(legacyRow);
    const exp = buildEvidenceExplanation(result);
    return reply({
      claim: {
        ...base.claims[0],
        run_id: legacyRow.id,
        scope_hash: legacyRow.content_hash,
        canonical_repr: { predicate: result.predicate, candidate: result.candidate },
        contract_version: 1,
      },
      contract: null,
      checks: [
        {
          id: legacyRow.claim_id,
          obligation: "Solution equivalence",
          status: result.status,
          reason_code: result.reason_code,
          checker_version: result.checker_version || CHECKER,
          duration_ms: 0,
          details: {
            ...(result.witness ? { witness: result.witness } : {}),
            ...(exp.explanation.evaluation ? { evaluation: exp.explanation.evaluation } : {}),
            evidence_steps: exp.explanation.evidence_steps,
            assumptions: exp.explanation.assumptions,
            not_established: exp.explanation.not_established,
          },
        },
      ],
      evidence: [
        {
          id: legacyRow.content_hash,
          evidence_kind: "verification_result",
          content_hash: legacyRow.content_hash,
          manifest_signature: null,
          is_stale: false,
          payload: { ...result, explanation: exp.explanation },
        },
      ],
      lineage_kind: "run_reference",
      lineage: [
        {
          parent_id: legacyRow.contract_id,
          parent_kind: "contract",
          child_id: legacyRow.claim_id,
          child_kind: "claim",
          relation: "referenced_by",
        },
      ],
    });
  }

  const row = await db
    .prepare("SELECT * FROM verification_runs WHERE tenant_id=? AND id=?")
    .bind(tenant, id)
    .first<Row>();
  if (!row) return reply({ reason_code: "NOT_FOUND" }, 404);
  const storedClaims = await db
    .prepare("SELECT * FROM claims WHERE tenant_id=? AND run_id=? ORDER BY created_at ASC")
    .bind(tenant, row.id)
    .all<StoredClaimRow>();
  return reply(summary(row, storedClaims.results));
}

export async function readPrivacyAndAudit(
  request: Request,
  db: D1Database,
  tenant: string,
  role: string,
): Promise<Response | null> {
  if (request.method !== "GET") return null;
  const path = new URL(request.url).pathname;
  if (path === "/v1/privacy/decisions") {
    if (!["owner", "admin", "reviewer", "analyst"].includes(role)) {
      return reply({ reason_code: "ACCESS_DENIED" }, 403);
    }
    const rows = await db
      .prepare(
        "SELECT id,run_id,mode,policy_version,classification,provider,decision,egress_allowed,reason_codes_json,detector_hits_json,payload_sha256,created_at FROM privacy_decisions WHERE tenant_id=? ORDER BY created_at DESC LIMIT 100",
      )
      .bind(tenant)
      .all<StoredPrivacyDecisionRow>();
    return reply({
      decisions: rows.results.map((r) => ({
        id: r.id,
        run_id: r.run_id,
        mode: r.mode,
        policy_version: r.policy_version,
        classification: r.classification,
        provider: r.provider,
        decision: r.decision,
        egress_allowed: Boolean(r.egress_allowed),
        reason_codes: JSON.parse(r.reason_codes_json),
        detector_hits: JSON.parse(r.detector_hits_json),
        payload_sha256: r.payload_sha256,
        created_at: r.created_at,
      })),
    });
  }
  if (path === "/v1/audit-events") {
    if (!["owner", "admin", "reviewer"].includes(role)) {
      return reply({ reason_code: "ACCESS_DENIED" }, 403);
    }
    const rows = await db
      .prepare("SELECT id,actor_id,action,resource_id,created_at FROM audit_events WHERE tenant_id=? ORDER BY created_at DESC LIMIT 200")
      .bind(tenant)
      .all<StoredAuditRow>();
    return reply({
      events: rows.results.map((e) => ({
        id: e.id,
        actor_id: e.actor_id,
        action: e.action,
        resource_type: e.action.split(".")[0] || "resource",
        resource_id: e.resource_id,
        policy_version: "",
        correlation_id: null,
        safe_metadata: {},
        created_at: e.created_at,
      })),
    });
  }
  return null;
}

// Exports are explicitly unsigned; content hashes are not signatures.
export async function exportRun(
  db: D1Database,
  tenant: string,
  user: string,
  runId: string,
  format: unknown,
  env: B2Env = {},
): Promise<Response> {
  if (!uuid.test(runId) || !["json", "markdown", "csv"].includes(String(format))) {
    return reply({ reason_code: "INVALID_EXPORT" }, 422);
  }
  const row = await db
    .prepare("SELECT * FROM verification_runs WHERE tenant_id=? AND id=?")
    .bind(tenant, runId)
    .first<Row>();
  if (!row) return reply({ reason_code: "NOT_FOUND" }, 404);
  const result = JSON.parse(row.result_json) as CheckResult;
  const exp = buildEvidenceExplanation(result);
  const fmt = String(format);
  const content =
    fmt === "json"
      ? JSON.stringify({ run: summary(row), result, explanation: exp.explanation, content_hash: row.content_hash, signature: null }, null, 2)
      : fmt === "markdown"
        ? [
            `# Axiara verification`,
            ``,
            `**Status:** ${result.status} (${result.reason_code})`,
            ``,
            `## 1. Original claim and proposed answer`,
            `- Original claim: \`${result.predicate}\``,
            `- Proposed answer: \`${prettyCandidate(result.candidate)}\``,
            ``,
            `## 2. Evidence`,
            ...(exp.explanation.evidence_steps.length
              ? exp.explanation.evidence_steps.map((s) => `- ${s}`)
              : [`- No step trace recorded.`]),
            ...(exp.counterexample_text ? [``, `**Witness evaluation:** ${exp.counterexample_text}`] : []),
            ``,
            `## 3. Conclusion and assumptions`,
            exp.explanation.conclusion,
            ``,
            ...exp.explanation.assumptions.map((a) => `- ${a}`),
            ``,
            `## 4. Not established`,
            exp.explanation.not_established,
            ``,
            `Checker: ${result.checker_version || CHECKER}`,
            `Evidence SHA-256: ${row.content_hash}`,
            ``,
            `Unsigned export.`,
            ``,
          ].join("\n")
        : [
            "status,predicate,candidate,reason_code",
            [result.status, result.predicate, result.candidate, result.reason_code]
              .map((v) => `"${(/^[\s]*[=+@-]/.test(v) ? "'" + v : v).replace(/"/g, '""')}"`)
              .join(","),
          ].join("\n");
  const id = crypto.randomUUID();
  const sha = await hash(content);
  const useB2 = env.B2_ENABLED === "true";
  if (useB2) {
    try {
      const storedHash = await createB2Store(env).putArtifact(tenant, new TextEncoder().encode(content));
      if (storedHash !== sha) throw new Error("HASH_MISMATCH");
    } catch {
      return reply({ reason_code: "B2_WRITE_FAILED" }, 502);
    }
  }
  const manifestHash = await hash(JSON.stringify({ run_id: runId, format: fmt, sha256: sha, evidence_hash: row.content_hash }));
  await db.batch([
    db
      .prepare("INSERT INTO verification_exports(id,tenant_id,run_id,format,content,sha256,storage_backend) VALUES (?,?,?,?,?,?,?)")
      .bind(id, tenant, runId, fmt, useB2 ? "" : content, sha, useB2 ? "b2" : "d1"),
    db
      .prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id) VALUES (?,?,?,'verification.exported',?)")
      .bind(crypto.randomUUID(), tenant, user, runId),
  ]);
  return reply({
    artifact_id: id,
    format: fmt,
    sha256: sha,
    manifest_hash: manifestHash,
    manifest_signature: "",
    download_url: `/v1/exports/${id}/download`,
    expires_at: null,
  });
}

export async function downloadExport(db: D1Database, tenant: string, id: string, env: B2Env = {}): Promise<Response> {
  if (!uuid.test(id)) return reply({ reason_code: "NOT_FOUND" }, 404);
  const row = await db
    .prepare("SELECT format,content,sha256,storage_backend FROM verification_exports WHERE tenant_id=? AND id=?")
    .bind(tenant, id)
    .first<{ format: string; content: string; sha256: string; storage_backend: string }>();
  if (!row) return reply({ reason_code: "NOT_FOUND" }, 404);
  const type = row.format === "json" ? "application/json" : row.format === "csv" ? "text/csv" : "text/markdown";
  let content: string | Uint8Array<ArrayBuffer> = row.content;
  if (row.storage_backend === "b2") {
    try {
      const bytes = await createB2Store(env).getArtifact(tenant, row.sha256);
      if (!bytes) return reply({ reason_code: "ARTIFACT_NOT_FOUND" }, 404);
      content = bytes;
    } catch {
      return reply({ reason_code: "B2_READ_FAILED" }, 502);
    }
  }
  return new Response(content, { headers: { ...headers, "Content-Type": type, "Content-Disposition": "attachment" } });
}
