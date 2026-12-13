from typing import Any

from app.ws.protocol import AttackMsg, CallMsg, ClientMsg, FoldMsg, RaiseMsg


def choose(view: dict[str, Any]) -> ClientMsg:
    """A bot that only reads its own view, like a real client would."""
    allowed = view["allowed"]
    if "attack" in allowed:
        card = max(view["hand"], key=lambda c: max(c["traits"].values()))
        trait = max(card["traits"], key=card["traits"].get)
        return AttackMsg(
            type="attack", card_id=card["id"], trait=trait, bet=view["bet_range"][0]
        )
    if "raise" in allowed and view["round"] % 3 == 0:
        return RaiseMsg(type="raise")
    if view["round"] % 5 == 0:
        return FoldMsg(type="fold")
    return CallMsg(type="call")
