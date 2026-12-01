from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class EnvironmentVariable:
    id: int | None = None
    environment_id: int | None = None
    key: str = ""
    initial_value: str = ""
    current_value: str = ""
    description: str = ""
    enabled: bool = True
    sort_order: int = 0

    @classmethod
    def from_row(cls, row) -> "EnvironmentVariable":
        return cls(
            id=row["id"],
            environment_id=row["environment_id"],
            key=row["key"],
            initial_value=row["initial_value"],
            current_value=row["current_value"],
            description=row["description"],
            enabled=bool(row["enabled"]),
            sort_order=row["sort_order"],
        )

    @property
    def effective_value(self) -> str:
        """Current value wins; falls back to the initial value when empty."""
        return self.current_value if self.current_value != "" else self.initial_value


@dataclass
class Environment:
    id: int | None = None
    name: str = "New Environment"
    description: str = ""
    created_at: str = ""
    updated_at: str = ""
    variables: list[EnvironmentVariable] = field(default_factory=list)

    @classmethod
    def from_row(cls, row) -> "Environment":
        return cls(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def as_mapping(self) -> dict[str, str]:
        return {v.key: v.effective_value for v in self.variables if v.enabled and v.key}
