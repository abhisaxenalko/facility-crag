from dataclasses import dataclass

from facility_api.auth.principal import Principal
from facility_api.schemas import Tenant


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Everything a handler needs to act for a caller. `tenant.id` is the ONLY tenant key
    used for data access. It comes from the validated token, never from the request body."""

    principal: Principal
    tenant: Tenant
    correlation_id: str
