import { describe, expect, it } from 'vitest';
import { rolesFromAccessToken } from './tokenRoles';

function token(payload: object): string {
  const b64url = (s: string) => btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  return `${b64url('{"alg":"RS256"}')}.${b64url(JSON.stringify(payload))}.sig`;
}

describe('rolesFromAccessToken', () => {
  it('reads known app roles and drops unknown ones', () => {
    const t = token({ roles: ['KnowledgeAdmin', 'TenantAdmin', 'Something.Else'] });
    expect(rolesFromAccessToken(t)).toEqual(['KnowledgeAdmin', 'TenantAdmin']);
  });

  it('returns no roles when the claim is missing', () => {
    expect(rolesFromAccessToken(token({ name: 'Tech1' }))).toEqual([]);
  });

  it('returns no roles for a malformed token', () => {
    expect(rolesFromAccessToken('not-a-jwt')).toEqual([]);
    expect(rolesFromAccessToken('a.%%%.c')).toEqual([]);
  });
});
