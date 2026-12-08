export type ConsensusTarget = { provider: string; model: string };

export function consensusTargetKey(target: ConsensusTarget): string {
  return target.provider + "::" + target.model;
}

export function resolveConsensusPair(
  options: readonly ConsensusTarget[], firstKey: string, secondKey: string,
): { first: ConsensusTarget; second: ConsensusTarget } | null {
  if (firstKey === secondKey) return null;
  const first = options.find((option) => consensusTargetKey(option) === firstKey);
  const second = options.find((option) => consensusTargetKey(option) === secondKey);
  return first && second ? {
    first: {provider: first.provider, model: first.model},
    second: {provider: second.provider, model: second.model},
  } : null;
}
