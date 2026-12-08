export const MAX_WAIT_SECONDS = 120;

// Same range as the backend's instance-start setting; digits only, so "1.5" and "1e2" fail.
export function isWaitSeconds(text: string): boolean {
  const trimmed = text.trim();
  if (!/^[0-9]+$/.test(trimmed)) {
    return false;
  }
  return Number(trimmed) <= MAX_WAIT_SECONDS;
}
