# 02 · Identity and tenancy

| Status | Capability |
|---|---|
| ✅ | Multi-tenant Entra ID token validation (signature, audience, per-tenant issuer, scope, roles) |
| ✅ | Tenant resolution from the token's `tid`. Tenants that are not onboarded get 403 |
| ✅ | App-role RBAC on the API (`require_roles`) and in the UI (`RequireRole`) |
| ✅ | Tenant-scoped data access everywhere (search filter, Cosmos partition, Blob container) |
| ✅ | Isolation tests: tenant A cannot retrieve tenant B's chunks, use B's sites, or see B's documents |
| 🔜 | Onboarding / admin-consent flow, tenant admin UI, per-user site scoping, siloed-tenant provisioning |

---

## 1. Concepts

| Term | Meaning |
|---|---|
| **Entra tenant** (`tid`) | The customer's Microsoft Entra directory. A customer may have more than one |
| **FacilityAssist tenant** (`Tenant.id`) | Our internal customer record, which maps one or more Entra tenant IDs |
| **Principal** | The caller, built only from a validated token: `oid`, `tid`, `roles` |
| **RequestContext** | `Principal + Tenant + correlationId`, passed to every handler |

```mermaid
erDiagram
    TENANT ||--|{ ENTRA_TENANT : "maps"
    TENANT ||--o{ SITE : "has"
    TENANT ||--o{ USER : "via Entra"
    USER }o--o{ APP_ROLE : "assigned in Entra"
    TENANT {
        string id PK
        string name
        string plan "standard | premium"
        bool externalFallbackEnabled
        string isolation "pooled | siloed"
        string searchIndex "siloed only"
    }
    ENTRA_TENANT {
        string tid PK
    }
    SITE {
        string id
        string name
    }
    APP_ROLE {
        string name "Technician | Supervisor | KnowledgeAdmin | TenantAdmin"
    }
```

## 2. App registrations

```mermaid
flowchart LR
    subgraph Home["FacilityAssist home tenant"]
        spa["SPA registration<br/>signInAudience: AzureADMultipleOrgs<br/>redirect: SPA origin(s)"]
        apireg["API registration<br/>Application ID URI: api://facilityassist<br/>scope: access_as_user<br/>app roles: Technician, Supervisor,<br/>KnowledgeAdmin, TenantAdmin"]
        spa -->|"delegated permission"| apireg
    end
    subgraph Customer["Customer tenant (e.g. Contoso)"]
        sp1["Enterprise app (SPA)"]
        sp2["Enterprise app (API)<br/>users/groups → app roles"]
    end
    spa -.->|"admin consent creates"| sp1
    apireg -.->|"admin consent creates"| sp2
```

Customer IT assigns **app roles to their own users or groups** in their Enterprise Applications blade, so role management stays with the customer's identity team.

## 3. Onboarding a customer (🔜)

```mermaid
sequenceDiagram
    autonumber
    actor A as Customer Global Admin
    participant P as FacilityAssist onboarding page
    participant E as Entra ID
    participant API as API (platform admin)
    participant DB as Cosmos tenants

    A->>P: Start onboarding (contract accepted)
    P->>E: /adminconsent?client_id=SPA&scope=api://facilityassist/.default
    E-->>A: Consent prompt for organisation
    A->>E: Accept
    E-->>P: redirect with tenant=tid, admin_consent=True
    P->>API: POST /platform/tenants (tid, name, plan)
    API->>DB: create Tenant {entraTenantIds: [tid], sites: [], isolation}
    API-->>P: created
    P-->>A: Next, assign app roles to users or groups in Entra
```

## 4. Request authentication pipeline (✅)

Implemented in `apps/api/src/facility_api/security.py` and `auth/entra.py`.

```mermaid
flowchart TD
    req["HTTP request"] --> hdr{"Authorization:<br/>Bearer token?"}
    hdr -->|no| r401a["401 Missing bearer token"]
    hdr -->|yes| dev{"APP_MODE=local and<br/>token == mock-token?"}
    dev -->|yes| devp["Dev principal<br/>(Contoso, all roles)"]
    dev -->|no| jwks["Get signing key from Entra JWKS<br/>(common/discovery/v2.0/keys, cached 1 h)"]
    jwks --> decode["jwt.decode RS256<br/>verify exp, iat, aud ∈ {api://…, clientId}<br/>require tid, oid, iss"]
    decode -->|invalid| r401b["401 Invalid token"]
    decode --> iss{"iss == login.microsoftonline.com/{tid}/v2.0 ?"}
    iss -->|no| r401c["401 Issuer mismatch"]
    iss -->|yes| scp{"scp contains access_as_user?"}
    scp -->|no| r401d["401 Scope missing"]
    scp -->|yes| roles["Keep only known app roles"]
    roles --> principal["Principal(oid, tid, roles)"]
    devp --> principal
    principal --> lookup["TenantRepository.get_by_entra_tenant(tid)"]
    lookup -->|none| r403["403 Organisation not onboarded"]
    lookup -->|found| ctx["RequestContext(principal, tenant, correlationId)"]
    ctx --> rbac{"Route requires roles?"}
    rbac -->|"missing role"| r403b["403 Requires role"]
    rbac -->|ok| handler["Route handler"]
```

**Why validate the issuer per token?** A multi-tenant API accepts tokens from any Entra tenant, so a fixed issuer can't be configured. Checking that `iss` matches the token's own `tid` stops issuer spoofing. Whether that tenant is *allowed* is decided separately by tenant lookup.

## 5. Authorisation matrix

| Capability | Technician | Supervisor | KnowledgeAdmin | TenantAdmin |
|---|:-:|:-:|:-:|:-:|
| `GET /api/me` | ✔ | ✔ | ✔ | ✔ |
| `POST /api/troubleshoot`, `/api/feedback` | ✔ | ✔ | ✔ | ✔ |
| `POST /api/chat/uploads`, `/api/speech/transcribe` | ✔ | ✔ | ✔ | ✔ |
| Own conversations: `GET /api/conversations/{id}`, `/api/speech/synthesize` (owner only) | ✔ | ✔ | ✔ | ✔ |
| History list of own sessions (🔜) | ✔ | ✔ | ✔ | ✔ |
| Team history and analytics (🔜) | | ✔ | | ✔ |
| `/api/knowledge/*` (upload, list) | | | ✔ | ✔ |
| Tenant settings, sites (🔜) | | | | ✔ |

## 6. Where tenant isolation is enforced

Defence in depth: each layer independently refuses cross-tenant access. Conversations and chat photos add a second boundary inside the tenant: **the user**.

```mermaid
flowchart LR
    token["Token tid"] --> ctx["RequestContext.tenant.id"]
    ctx --> f1["AI Search<br/>filter: tenantId eq '…'<br/>(or a per-tenant index if siloed)"]
    ctx --> f2["Cosmos DB<br/>partition key /tenantId<br/>single-partition reads only"]
    ctx --> f3["Blob Storage<br/>container t-{tenantId}<br/>SAS scoped to one blob"]
    ctx --> f4["Upsert guard<br/>chunk.tenant_id must equal target tenant"]
    ctx --> f5["Input checks<br/>siteIds must belong to tenant"]
    ctx --> f6["Conversations<br/>(tenantId, sessionId) read,<br/>then userId must match"]
    ctx --> f7["Chat photos<br/>path must start with<br/>chat/{userId}/{sessionId}/"]
```

| Rule | Where |
|---|---|
| Tenant ID is never read from a request body, query or header | `security.get_context` |
| Search filter built server-side, OData-escaped | `retrieval/azure_search.build_filter` |
| In-memory store partitions by tenant | `retrieval/memory.InMemoryKnowledgeStore` |
| Document lookups are `(tenantId, documentId)`, so other tenants get 404 | `storage/documents.py`, `routers/knowledge.py` |
| Upload sites validated against the tenant's sites | `routers/knowledge.create_upload_batch` |
| A conversation belonging to another user returns 404, like one that doesn't exist | `assistant.owned_conversation`, `routers/chat.py` |
| A photo path outside `chat/{caller}/{session}/` is refused before it is read | `assistant.load_photos` |
| Read aloud only voices stored answers of the caller's own conversation | `routers/speech.synthesize` |
| Tests | `tests/test_crag.py::test_tenant_isolation_in_retrieval`, `tests/test_knowledge.py::test_rejects_unsupported_type_and_unknown_site`, `tests/test_multimodal.py::test_other_users_conversation_is_not_found`, `::test_cannot_reference_another_users_photo`, `::test_synthesize_only_speaks_stored_answers` |

## 7. Front-end sign-in (MSAL)

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant M as MSAL (PublicClientApplication)
    participant E as Entra ID (organizations)

    B->>M: initialize(), restore active account
    alt no account
        M->>E: loginRedirect(scopes = [api scope]) with PKCE
        E-->>B: redirect back with auth code
        M->>E: exchange code for tokens
        M->>M: LOGIN_SUCCESS → setActiveAccount
    end
    B->>M: getAccessToken() → acquireTokenSilent
    alt InteractionRequired (expired session, MFA, consent)
        M->>E: acquireTokenRedirect
    end
    M-->>B: access token for API calls
```

Tokens are cached in `sessionStorage` (cleared when the tab closes) and MSAL PII logging is disabled.

## 8. Threats and mitigations

| Threat | Mitigation |
|---|---|
| Token from a non-customer tenant | Tenant lookup returns none, so 403 |
| Forged tenant ID in the request | Never read. The tenant comes only from the validated `tid` |
| Role escalation by editing the UI | Every role is re-checked server-side |
| Leaking another tenant's documents through search | Server-side filter, partitioned stores, isolation tests in CI |
| Mock auth reaching production | SPA throws in production builds. The API accepts `mock-token` only when `APP_MODE=local` |
| Long-lived upload links | SAS is single-blob, create/write only, 30 min, signed with a user-delegation key (no account key) |
| Guessing another user's session ID | IDs are restricted to `[A-Za-z0-9-]{8,64}`, generated as UUIDs, and ownership is checked on every read, so a guessed ID returns 404 |
| Reading another user's photo by its blob path | Path-prefix check on the caller's user ID and session; display links are read-only, single-blob, 10 minutes |
| Using the speech endpoint to voice arbitrary text | Synthesis takes `{sessionId, turnIndex}`, not text |
