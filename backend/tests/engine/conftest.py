from collections.abc import Sequence

from app.engine.types import Card

TRAITS = ("a", "b", "c")


def make_cards(n: int, traits: Sequence[str] = TRAITS) -> list[Card]:
    """n cards with ids c00..c{n-1} and distinct, predictable trait values."""
    return [
        Card(
            id=f"c{i:02d}",
            name=f"Card {i}",
            traits={t: (i * 7 + j * 13) % 101 for j, t in enumerate(traits)},
        )
        for i in range(n)
    ]
