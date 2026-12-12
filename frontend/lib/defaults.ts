// Same rules as backend/app/services/defaults_service.py.
const MAX_CATEGORY = 80;

// Digits only, so "1.5" and "1e2" fail; the number must also survive Number() unrounded.
export function isChallengeValue(text: string): boolean {
  const trimmed = text.trim();
  if (!/^[0-9]+$/.test(trimmed)) {
    return false;
  }
  const value = Number(trimmed);
  return Number.isSafeInteger(value) && value >= 1;
}

// Counted in code points like Python's len(), so an emoji is one character, not two.
export function isCategory(text: string): boolean {
  const length = [...text.trim()].length;
  return length >= 1 && length <= MAX_CATEGORY;
}
