// Same rule as FLAG_PREFIX_RE in backend/app/schemas/challenge_schema.py.
const FLAG_PREFIX_RE = /^[A-Za-z0-9_-]{1,32}$/;

export function isFlagPrefix(s: string): boolean {
  return FLAG_PREFIX_RE.test(s.trim());
}
