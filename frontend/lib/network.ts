// Mirrors the backend and scenario rules for the host shown in CTFd.
export const UNKNOWN_HOST = "<VM IP>";

const IPV4 = /^(0|[1-9]\d{0,2})\.(0|[1-9]\d{0,2})\.(0|[1-9]\d{0,2})\.(0|[1-9]\d{0,2})$/;

export function isIPv4(s: string): boolean {
  const match = IPV4.exec(s);
  if (!match) return false;
  return match.slice(1).every((part) => Number(part) <= 255);
}

function isLoopback(ip: string): boolean {
  return ip.startsWith("127.");
}

function usableHostIp(hostIp: string | null): string {
  if (hostIp === null || !isIPv4(hostIp)) return UNKNOWN_HOST;
  if (isLoopback(hostIp) || hostIp === "0.0.0.0") return UNKNOWN_HOST;
  return hostIp;
}

export function previewHost(listen: string, hostIp: string | null): string | null {
  const address = listen.trim() === "" ? "0.0.0.0" : listen.trim();
  if (!isIPv4(address)) return null;
  if (isLoopback(address)) return "localhost";
  if (address === "0.0.0.0") return usableHostIp(hostIp);
  return address;
}
