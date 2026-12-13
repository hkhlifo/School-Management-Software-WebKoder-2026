import { triggerTenantSuspendedLock } from "@/components/TenantSuspensionGate";

export async function parseApiResponse(res: Response): Promise<any> {
  if (res.status === 402) {
    try {
      const cloned = res.clone();
      const body = await cloned.json().catch(() => null);
      triggerTenantSuspendedLock(
        typeof body?.detail === "string"
          ? body.detail
          : "Institutional Access Paused — Please Contact Administration / WebKoder Billing."
      );
    } catch {
      triggerTenantSuspendedLock();
    }
  }
  try {
    const text = await res.text();
    try {
      return JSON.parse(text);
    } catch {
      return {
        success: false,
        detail: text || `Server error (${res.status}): ${res.statusText || "Internal Server Error"}`,
      };
    }
  } catch {
    return {
      success: false,
      detail: `Server error (${res.status}): ${res.statusText || "Internal Server Error"}`,
    };
  }
}
