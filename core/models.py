"""The Item record that moves through the pipeline."""
import uuid
from dataclasses import asdict, dataclass, field

UNCATEGORIZED = "UNCATEGORIZED"


@dataclass
class Item:
    source_url: str
    headline: str = ""
    short_url: str = ""
    section: str = UNCATEGORIZED
    tier: str = "other"
    confidence: float = 0.0
    fno_symbol: str = ""
    include: bool = True
    position: int = 0
    origin: str = "pasted"          # pasted | candidate
    flags: list[str] = field(default_factory=list)
    # What the system proposed, kept for the review log.
    suggested_section: str = ""
    suggested_tier: str = ""
    suggested_position: int = 0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def add_flag(self, flag: str) -> None:
        if flag not in self.flags:
            self.flags.append(flag)

    def drop_flag(self, flag: str) -> None:
        if flag in self.flags:
            self.flags.remove(flag)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Item":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)
