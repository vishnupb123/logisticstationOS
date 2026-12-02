// One line per intervention of a recommendation: its action class chip, the
// lever, the target and — for floor kinds — the physical steps a person does.
import { usePolicyMap } from "../api/v23";
import { ActionClassChip } from "./WhoDoesWhat";

type Iv = { kind: string; target?: string | null; amount?: number };

export function InterventionClasses({ ivs, showSteps = false }: { ivs: Iv[]; showSteps?: boolean }) {
  const policy = usePolicyMap();
  return (
    <div data-testid="rec-interventions">
      {ivs.map((iv, i) => {
        const p = policy.get(iv.kind);
        return (
          <div key={`${iv.kind}-${i}`}>
            <div className="rec-iv">
              <ActionClassChip cls={p?.class} compact />
              <span>{p?.label ?? iv.kind.replace(/_/g, " ")}</span>
              {iv.target && <span className="muted">— {iv.target}</span>}
              {p && <span className="muted">· {p.system}</span>}
            </div>
            {showSteps && p?.class === "floor" && p.steps && (
              <p className="rec-iv__steps">
                <span aria-hidden>⚑ </span>On the floor: {p.steps}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
