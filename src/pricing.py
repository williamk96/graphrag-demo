from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UsageMetrics:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class PriceEstimate:
    model: str
    estimated_cost_usd: float | None
    reason: str | None = None


@dataclass(frozen=True)
class ModelPricing:
    input_per_million: float
    output_per_million: float = 0.0


MODEL_PRICING: dict[str, ModelPricing] = {
    "gpt-4.1": ModelPricing(input_per_million=2.00, output_per_million=8.00),
    "gpt-4-1": ModelPricing(input_per_million=2.00, output_per_million=8.00),
    "gpt-4.1-mini": ModelPricing(input_per_million=0.40, output_per_million=1.60),
    "gpt-4-1-mini": ModelPricing(input_per_million=0.40, output_per_million=1.60),
    "gpt-5": ModelPricing(input_per_million=1.25, output_per_million=10.00),
    "gpt-5-mini": ModelPricing(input_per_million=0.25, output_per_million=2.00),
    "text-embedding-ada-002": ModelPricing(input_per_million=0.10),
    "text-embedding-3-small": ModelPricing(input_per_million=0.02),
    "text-embedding-3-large": ModelPricing(input_per_million=0.13),
}


def estimate_cost(model: str, usage: UsageMetrics) -> PriceEstimate:
    pricing = MODEL_PRICING.get(model)
    if pricing is None:
        return PriceEstimate(
            model=model,
            estimated_cost_usd=None,
            reason="no static OpenAI reference pricing configured for this model",
        )

    estimated_cost = (
        usage.input_tokens / 1_000_000 * pricing.input_per_million
        + usage.output_tokens / 1_000_000 * pricing.output_per_million
    )
    return PriceEstimate(model=model, estimated_cost_usd=estimated_cost)
