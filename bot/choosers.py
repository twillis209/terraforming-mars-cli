"""Questions the resolver asks, and the choosers that answer them."""
import random
from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass
class Question:
    kind: str                 # prompt type, e.g. "or", "card", "initialCards:corporation"
    title: str
    labels: list[str]         # human-readable choices; answers are indices into this
    min: int
    max: int
    tier: Literal["strong", "cheap"]
    context: str = ""         # extra text for the model (game summary, retry notes)
    detail: list[str] | None = None  # per-label extra text (card rules), same length


@dataclass
class Decision:
    indices: list[int]
    reason: str = ""
    model: str = "code"
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cost: float = 0.0


class Chooser(Protocol):
    def choose(self, q: Question) -> Decision: ...


class ChooserError(Exception):
    """Refusal, unusable output, API failure, or retries exhausted."""


class Infeasible(ChooserError):
    """The chosen branch can't be carried out (nothing affordable, too few choices)."""


class FirstChooser:
    """Deterministic: the first q.min choices (so [0] for a single choice)."""

    def choose(self, q: Question) -> Decision:
        return Decision(list(range(min(q.min, len(q.labels)))), model="first")


@dataclass
class RandomChooser:
    """A random legal selection; a free baseline opponent and coverage tool."""
    seed: int | None = None
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self):
        self._rng = random.Random(self.seed)

    def choose(self, q: Question) -> Decision:
        hi = min(q.max, len(q.labels))
        count = self._rng.randint(min(q.min, hi), hi)
        return Decision(sorted(self._rng.sample(range(len(q.labels)), count)),
                        model="random")
