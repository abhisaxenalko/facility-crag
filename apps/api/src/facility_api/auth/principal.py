from dataclasses import dataclass, field

from facility_api.schemas import AppRole


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated caller, built only from a validated token."""

    user_id: str  # Entra `oid`
    entra_tenant_id: str  # Entra `tid`
    name: str = ""
    roles: frozenset[AppRole] = field(default_factory=frozenset)

    def has_any(self, *roles: AppRole) -> bool:
        return any(r in self.roles for r in roles)
