"""Models the platform can use, with list prices (USD per 1M tokens) for cost estimates.

Mock models run fully offline. They are deterministic rule-based evaluators used for tests,
for the seeder and for demos without an API key. Their prices mirror the real models they
stand in for, so cost comparisons in an offline demo still show the right shape.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelInfo:
    id: str
    provider: str
    label: str
    input_per_m: float
    output_per_m: float
    simulated: bool = False


MODELS: dict[str, ModelInfo] = {m.id: m for m in [
    ModelInfo("claude-opus-5-5", "anthropic", "Claude Opus 5.5", 4.00, 20.00),
    ModelInfo("claude-sonnet-5-5", "anthropic", "Claude Sonnet 5.5", 2.00, 10.00),
    ModelInfo("claude-haiku-5-5", "anthropic", "Claude Haiku 5.5", 0.10, 0.50),
    ModelInfo("mock-strict", "mock", "Mock Strict (offline, careful)", 4.00, 20.00, simulated=True),
    ModelInfo("mock-lite", "mock", "Mock Lite (offline, cheap, lenient)", 0.10, 0.50, simulated=True),
    ModelInfo("mock-broken", "mock", "Mock Broken (offline, malformed output)", 0.10, 0.50, simulated=True),
]}


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    info = MODELS.get(model)
    if not info:
        return 0.0
    return round(input_tokens / 1e6 * info.input_per_m + output_tokens / 1e6 * info.output_per_m, 6)
