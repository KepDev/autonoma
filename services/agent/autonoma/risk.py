"""Risk policy: flag steps that must not run without human approval.

Safe-by-default: a risky step is blocked unless the run was explicitly approved.
Keyword-based for the MVP; a learned/allowlisted policy comes later.
"""
_RISKY = (
    "pay", "payment", "paiement", "checkout", "purchase", "buy", "acheter",
    "order", "commander", "transfer", "virement", "delete", "supprimer",
    "remove account", "confirm order", "submit payment", "send money",
)


def is_risky(action: str, detail: str) -> bool:
    text = f"{action} {detail}".lower()
    return any(kw in text for kw in _RISKY)
