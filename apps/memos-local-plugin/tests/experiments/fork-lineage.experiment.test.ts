/**
 * Characterization of fork / edited-query resend.
 *
 * Production retrieval, backprop, and L3 merge stay unchanged. The
 * reference functions at the bottom are the proposed canonical-chain
 * rules, scored on the same fixture so the two outcomes can be compared.
 *
 * Measured numbers from the last vitest run are in the block at the end
 * of this file.
 */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { mergeForUpdate } from "../../core/memory/l3/merge.js";
import type { L3AbstractionDraft, PolicyCluster } from "../../core/memory/l3/types.js";
import { runTier2 } from "../../core/retrieval/tier2-trace.js";
import type { RetrievalConfig } from "../../core/retrieval/types.js";
import { backprop } from "../../core/reward/backprop.js";
import type {
  EmbeddingVector,
  EpisodeId,
  EpochMs,
  SessionId,
  TraceId,
  TraceRow,
  WorldModelId,
  WorldModelRow,
} from "../../core/types.js";
import { makeTmpDb, type TmpDbHandle } from "../helpers/tmp-db.js";

const NOW = 1_700_000_000_000;
const STEP_MS = 60_000;
const GAMMA = 0.9;
const R_HUMAN = -0.8;
const CORRECT_ALPHA = 0.8;
const ORPHAN_ALPHA = 0.6;
const NEGATIVE_ALPHA = 0.9;
const CORRECT_LOCAL_VALUE = 0.85;

const SESSION_ID = "fork-session" as SessionId;
const EPISODE_ID = "fork-episode" as EpisodeId;
const CORRECT_ID = "correct-step";
const ORPHAN_ID = "orphan-answer";
const WINDOW_COUNT = 8;
const NARROW_WINDOW_COUNT = 3;

function vec(arr: number[]): EmbeddingVector {
  return Float32Array.from(arr) as unknown as EmbeddingVector;
}

const retrievalConfig: RetrievalConfig = {
  tier1TopK: 3,
  tier2TopK: 3,
  tier3TopK: 2,
  candidatePoolFactor: 4,
  weightCosine: 0.5,
  weightPriority: 0.5,
  mmrLambda: 0.7,
  includeLowValue: false,
  rrfConstant: 60,
  minSkillEta: 0.5,
  minTraceSim: 0.3,
  tagFilter: "auto",
  decayHalfLifeDays: 30,
  llmFilterEnabled: false,
  llmFilterMaxKeep: 4,
  llmFilterMinCandidates: 1,
};

interface SeededTurn {
  id: string;
  ts: number;
  alpha: number;
  parentId: string | null;
  supersedesId: string | null;
  localValue: number;
}

function windowId(index: number): string {
  return `window-${index}`;
}

function buildTurns(): SeededTurn[] {
  const correctTs = NOW - (WINDOW_COUNT + 2) * STEP_MS;
  const orphanTs = NOW - (WINDOW_COUNT + 1) * STEP_MS;
  const turns: SeededTurn[] = [
    {
      id: CORRECT_ID,
      ts: correctTs,
      alpha: CORRECT_ALPHA,
      parentId: null,
      supersedesId: null,
      localValue: CORRECT_LOCAL_VALUE,
    },
    {
      id: ORPHAN_ID,
      ts: orphanTs,
      alpha: ORPHAN_ALPHA,
      parentId: CORRECT_ID,
      supersedesId: null,
      localValue: 0.4,
    },
  ];
  for (let index = 0; index < WINDOW_COUNT; index += 1) {
    turns.push({
      id: windowId(index),
      ts: NOW - (WINDOW_COUNT - 1 - index) * STEP_MS,
      alpha: index === WINDOW_COUNT - 1 ? NEGATIVE_ALPHA : 0.2,
      parentId: index === 0 ? CORRECT_ID : windowId(index - 1),
      supersedesId: index === 0 ? ORPHAN_ID : null,
      localValue: index === WINDOW_COUNT - 1 ? 0.1 : 0.5,
    });
  }
  return turns;
}

function visibleStartTs(turns: readonly SeededTurn[], windowSize: number): number {
  const window = turns.filter((turn) => turn.id.startsWith("window-"));
  return window[window.length - windowSize]!.ts;
}

function traceRow(turn: SeededTurn): TraceRow {
  return {
    id: turn.id as TraceId,
    episodeId: EPISODE_ID,
    sessionId: SESSION_ID,
    ts: turn.ts as EpochMs,
    userText: `${turn.id} alpine install query`,
    agentText: `${turn.id} alpine install reply`,
    toolCalls: [],
    reflection: `${turn.id} reflection`,
    value: turn.localValue,
    alpha: turn.alpha,
    rHuman: null,
    priority: 0.9,
    tags: ["docker"],
    vecSummary: vec([1, 0, 0]),
    vecAction: null,
    turnId: turn.ts as EpochMs,
    schemaVersion: 1,
  };
}

function creditChain(turns: readonly SeededTurn[]): TraceRow[] {
  const byId = new Map(turns.map((turn) => [turn.id, turn]));
  return [CORRECT_ID, ORPHAN_ID, windowId(WINDOW_COUNT - 1)].map((id) =>
    traceRow(byId.get(id)!),
  );
}

describe("fork lineage experiment", () => {
  let handle: TmpDbHandle;
  const turns = buildTurns();

  beforeEach(() => {
    handle = makeTmpDb({ agent: "openclaw" });
    handle.repos.sessions.upsert({
      id: SESSION_ID,
      agent: "openclaw",
      startedAt: NOW,
      lastSeenAt: NOW,
      meta: {},
    });
    handle.repos.episodes.upsert({
      id: EPISODE_ID,
      sessionId: SESSION_ID,
      startedAt: turns[0]!.ts as never,
      endedAt: null,
      traceIds: [],
      rTask: null,
      status: "open",
    });
    for (const turn of turns) {
      handle.repos.traces.insert(traceRow(turn));
    }
  });

  afterEach(() => handle.cleanup());

  it("recalls the orphan answer once it falls outside the visible window", async () => {
    const startTs = visibleStartTs(turns, WINDOW_COUNT);
    const ids = await recallIds(handle, startTs);

    expect(startTs).toBe(turns.find((turn) => turn.id === windowId(0))!.ts);
    expect(ids).toContain(ORPHAN_ID);
    expect(ids).toContain(CORRECT_ID);
    for (let index = 0; index < WINDOW_COUNT; index += 1) {
      expect(ids).not.toContain(windowId(index));
    }
  });

  it("uses the visible timestamp, not a fixed count of 8 turns", async () => {
    const wideIds = await recallIds(handle, visibleStartTs(turns, WINDOW_COUNT));
    const narrowIds = await recallIds(handle, visibleStartTs(turns, NARROW_WINDOW_COUNT));

    expect(wideIds).not.toContain(windowId(0));
    expect(narrowIds).toContain(windowId(0));
    expect(narrowIds).toContain(ORPHAN_ID);
    for (let index = WINDOW_COUNT - NARROW_WINDOW_COUNT; index < WINDOW_COUNT; index += 1) {
      expect(narrowIds).not.toContain(windowId(index));
    }
  });

  it("shares one negative rTask with every alpha above zero, including the correct step", () => {
    const chain = creditChain(turns);
    const result = backprop({
      traces: chain,
      rHuman: R_HUMAN,
      gamma: GAMMA,
      decayHalfLifeDays: 30,
      now: NOW,
    });
    const valueOf = (id: string) =>
      result.updates.find((update) => update.traceId === id)!.value;

    const negative = valueOf(windowId(WINDOW_COUNT - 1));
    const orphan = valueOf(ORPHAN_ID);
    const correct = valueOf(CORRECT_ID);

    expect(negative).toBeCloseTo(-0.8, 10);
    expect(orphan).toBeCloseTo(-0.768, 10);
    expect(correct).toBeCloseTo(-0.77824, 10);
    expect(correct).toBeLessThan(0);

    const withZeroOrphanAlpha = backprop({
      traces: chain.map((row) =>
        row.id === ORPHAN_ID ? { ...row, alpha: 0 } : row,
      ),
      rHuman: R_HUMAN,
      gamma: GAMMA,
      decayHalfLifeDays: 30,
      now: NOW,
    });
    const correctWhenOrphanAlphaIsZero = withZeroOrphanAlpha.updates.find(
      (update) => update.traceId === CORRECT_ID,
    )!.value;
    expect(correctWhenOrphanAlphaIsZero).toBeCloseTo(-0.7696, 10);
    expect(correctWhenOrphanAlphaIsZero).toBeLessThan(0);
  });

  it("keeps an orphan trace id on an L3 entry that the next merge does not rewrite", () => {
    const existing = worldModel([ORPHAN_ID, CORRECT_ID]);
    const patch = mergeForUpdate({
      existing,
      draft: nextDraft(),
      cluster: emptyCluster(),
      episodeIds: [EPISODE_ID],
    });
    const evidence = patch.structure.environment.flatMap(
      (entry) => entry.evidenceIds ?? [],
    );

    expect(evidence).toContain(ORPHAN_ID);
    expect(evidence).toContain(CORRECT_ID);
    expect(patch.structure.environment).toHaveLength(2);
  });

  it("keeps the correct step positive when credit follows the canonical chain", async () => {
    const headId = windowId(WINDOW_COUNT - 1);
    const startTs = visibleStartTs(turns, WINDOW_COUNT);
    const currentIds = await recallIds(handle, startTs);
    const proposedIds = canonicalRecallIds(turns, headId, startTs);
    const proposedValues = scopedCredit(turns, headId, headId, R_HUMAN, GAMMA);
    const edges = revokeOrphanEvidence(
      [
        { traceId: ORPHAN_ID, status: "active" as const },
        { traceId: CORRECT_ID, status: "active" as const },
      ],
      orphanIds(turns, headId),
    );

    expect(currentIds).toContain(ORPHAN_ID);
    expect(proposedIds).not.toContain(ORPHAN_ID);
    expect(proposedIds).toContain(CORRECT_ID);
    expect(proposedValues.get(CORRECT_ID)).toBe(CORRECT_LOCAL_VALUE);
    expect(proposedValues.get(CORRECT_ID)).toBeGreaterThan(0);
    expect(proposedValues.get(headId)).toBeCloseTo(R_HUMAN, 10);
    expect(edges).toContainEqual({ traceId: ORPHAN_ID, status: "revoked" });
    expect(edges).toContainEqual({ traceId: CORRECT_ID, status: "active" });

    const negativeAlphaValues = unclampedBackprop(
      [CORRECT_ALPHA, -1, NEGATIVE_ALPHA],
      R_HUMAN,
      GAMMA,
    );
    expect(negativeAlphaValues[0]).toBeCloseTo(-0.7552, 10);
    expect(negativeAlphaValues[0]).toBeLessThan(0);
    expect(negativeAlphaValues[1]).toBeCloseTo(-0.64, 10);
  });
});

async function recallIds(handle: TmpDbHandle, startTs: number): Promise<string[]> {
  const out = await runTier2(
    {
      repos: { traces: handle.repos.traces },
      config: retrievalConfig,
      now: () => NOW,
    },
    {
      queryVec: vec([1, 0, 0]),
      tags: ["docker"],
      visibleContext: {
        sessionId: SESSION_ID,
        startTs,
        userTexts: [],
      },
    },
  );
  return out.traces.map((candidate) => String(candidate.refId));
}

function worldModel(evidenceIds: string[]): WorldModelRow {
  return {
    id: "wm-alpine" as WorldModelId,
    title: "alpine install",
    body: "recorded install facts",
    structure: {
      environment: [
        {
          label: "alpine musl",
          description: "the abandoned install path was stored as a fact",
          evidenceIds,
        },
      ],
      inference: [],
      constraints: [],
    },
    domainTags: ["alpine"],
    confidence: 0.7,
    policyIds: [],
    sourceEpisodeIds: [EPISODE_ID],
    inducedBy: "l3.abstraction.v1",
    vec: vec([1, 0, 0]),
    createdAt: NOW as EpochMs,
    updatedAt: NOW as EpochMs,
    version: 1,
    status: "active",
  };
}

function nextDraft(): L3AbstractionDraft {
  return {
    title: "alpine install",
    domainTags: ["alpine"],
    environment: [
      {
        label: "apk package index",
        description: "the current branch installed with apk",
        evidenceIds: [windowId(0)],
      },
    ],
    inference: [],
    constraints: [],
    body: "current branch",
    confidence: 0.6,
  };
}

function emptyCluster(): PolicyCluster {
  return {
    key: "alpine",
    policies: [],
    domainTags: ["alpine"],
    centroidVec: null,
    avgGain: 0,
    cohesion: 1,
    admission: "strict",
  };
}

interface LineageTurn {
  id: string;
  parentId: string | null;
  alpha: number;
  localValue: number;
  ts: number;
}

function canonicalPath(turns: readonly LineageTurn[], headId: string): LineageTurn[] {
  const byId = new Map(turns.map((turn) => [turn.id, turn]));
  const path: LineageTurn[] = [];
  let cursor = byId.get(headId);
  while (cursor) {
    path.push(cursor);
    cursor = cursor.parentId ? byId.get(cursor.parentId) : undefined;
  }
  return path.reverse();
}

function orphanIds(turns: readonly LineageTurn[], headId: string): Set<string> {
  const canonical = new Set(canonicalPath(turns, headId).map((turn) => turn.id));
  return new Set(turns.filter((turn) => !canonical.has(turn.id)).map((turn) => turn.id));
}

function canonicalRecallIds(
  turns: readonly LineageTurn[],
  headId: string,
  visibleStartTs: number,
): string[] {
  const dropped = orphanIds(turns, headId);
  return turns
    .filter((turn) => !dropped.has(turn.id) && turn.ts < visibleStartTs)
    .map((turn) => turn.id);
}

function scopedCredit(
  turns: readonly LineageTurn[],
  headId: string,
  feedbackId: string,
  rHuman: number,
  gamma: number,
): Map<string, number> {
  const path = canonicalPath(turns, headId);
  const values = new Map<string, number>();
  for (const turn of path) values.set(turn.id, turn.localValue);

  const feedbackIndex = path.findIndex((turn) => turn.id === feedbackId);
  if (feedbackIndex < 0) return values;

  const suffix = path.slice(feedbackIndex);
  let nextV = rHuman;
  for (let index = suffix.length - 1; index >= 0; index -= 1) {
    const turn = suffix[index]!;
    const alpha = clamp01(turn.alpha);
    const value = index === suffix.length - 1
      ? rHuman
      : alpha * rHuman + (1 - alpha) * gamma * nextV;
    values.set(turn.id, value);
    nextV = value;
  }
  return values;
}

function revokeOrphanEvidence(
  edges: readonly { traceId: string; status: "active" | "revoked" }[],
  dropped: ReadonlySet<string>,
): Array<{ traceId: string; status: "active" | "revoked" }> {
  return edges.map((edge) =>
    dropped.has(edge.traceId) ? { ...edge, status: "revoked" } : edge,
  );
}

function unclampedBackprop(alphas: readonly number[], rHuman: number, gamma: number): number[] {
  const values = new Array<number>(alphas.length);
  let nextV = rHuman;
  for (let index = alphas.length - 1; index >= 0; index -= 1) {
    const alpha = alphas[index]!;
    const value = index === alphas.length - 1
      ? rHuman
      : alpha * rHuman + (1 - alpha) * gamma * nextV;
    values[index] = value;
    nextV = value;
  }
  return values;
}

function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(1, value));
}

/*
Measured by `./node_modules/.bin/vitest run tests/experiments/fork-lineage.experiment.test.ts`
on vitest 2.1.9. 5 tests passed. Tier-2 logs: window of 8 returned traceCount=2;
window of 3 returned traceCount=7.

Current retrieval, visible window = 8 completed turns (startTs = window-0):
  recalled: correct-step, orphan-answer
  excluded: window-0, window-1, window-2, window-3, window-4, window-5, window-6, window-7

Current retrieval, visible window = 3 completed turns (startTs = window-5):
  additionally recalled: window-0, window-1, window-2, window-3, window-4
  still recalled: correct-step, orphan-answer
  still excluded: window-5, window-6, window-7

Current backprop, R=-0.8, gamma=0.9, chain = correct-step, orphan-answer, window-7:
  V_negative (window-7) = -0.8
  V_orphan (alpha=0.6) = -0.768
  V_correct (alpha=0.8) = -0.77824
  V_correct when orphan alpha=0 = -0.7696

Current L3 mergeForUpdate:
  environment entries = 2
  evidence ids still include orphan-answer and correct-step

Canonical-chain reference, head = window-7:
  recall ids: correct-step
  V_correct = 0.85
  V_negative_feedback (window-7) = -0.8
  orphan evidence status = revoked
  correct evidence status = active

Unclamped alpha=-1 on the orphan step, same R and gamma:
  V_orphan = -0.64
  V_correct = -0.7552
*/
