import { parseApiResponse } from "./api";

export interface SuperAdminUser {
  id: string;
  email: string;
  name: string;
  role: string;
  tenant_id: string | null;
}

export interface SuperAdminLoginResponse {
  access_token: string;
  token_type: string;
  user: SuperAdminUser;
}

export interface ExpiringTenantItem {
  id: string;
  school_code: string;
  name: string;
  status: string;
  subscription_expires_at: string | null;
}

export interface TelemetryResponse {
  active_schools: number;
  grace_period_schools: number;
  suspended_schools: number;
  total_schools: number;
  total_students: number;
  total_faculty: number;
  total_revenue_inr: string | number;
  expiring_soon_count: number;
  expiring_soon: ExpiringTenantItem[];
}

export interface SubscriptionPlan {
  id: string;
  code: string;
  name: string;
  max_students: number;
  max_staff: number;
  annual_price_inr: string | number;
  features_json: Record<string, unknown>;
  is_active: boolean;
  created_at: string;
}

export interface SubscriptionPlanCreate {
  code: string;
  name: string;
  max_students: number;
  max_staff: number;
  annual_price_inr: number;
  features_json?: Record<string, unknown>;
  is_active?: boolean;
}

export interface TenantSummary {
  purge_available_at?: string | null;
  id: string;
  school_id: string | null;
  school_code: string;
  slug: string;
  name: string;
  status: string;
  affiliation_board: string | null;
  plan_id: string | null;
  plan_code: string | null;
  plan_name: string | null;
  max_students: number | null;
  max_staff: number | null;
  current_student_count: number;
  current_staff_count: number;
  subscription_starts_at: string | null;
  subscription_expires_at: string | null;
  suspension_reason: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  city: string | null;
  state: string | null;
  created_at: string;
}

export interface ProvisionedAdminCredentials {
  school_code: string;
  admin_user_id: string;
  admin_email: string;
  temporary_password: string;
  must_change_password: boolean;
}

export interface TenantOnboardRequest {
  name: string;
  school_code: string;
  slug?: string;
  plan_id?: string;
  plan_code?: string;
  admin_name?: string;
  admin_email: string;
  admin_phone?: string;
  affiliation_board?: string;
  affiliation_number?: string;
  udise_code?: string;
  logo_url?: string;
  primary_color_hex?: string;
  address_line?: string;
  city?: string;
  state?: string;
  pincode?: string;
  contact_email?: string;
  contact_phone?: string;
  school_pan?: string;
  school_gstin?: string;
  section_80c_registration_no?: string;
  admission_seq_prefix?: string;
  receipt_seq_prefix?: string;
  subscription_days?: number;
  grace_period_days?: number;
}

export interface TenantOnboardResponse {
  tenant: TenantSummary;
  credentials: ProvisionedAdminCredentials;
  seeded_subjects_count: number;
}

export interface TenantStatusUpdateRequest {
  status: "ACTIVE" | "GRACE_PERIOD" | "SUSPENDED" | "ARCHIVED";
  suspension_reason?: string;
  grace_period_days?: number;
}

export interface TenantInvoiceCreateRequest {
  payment_mode: "UPI" | "NEFT" | "CHEQUE" | "RAZORPAY";
  base_amount_inr?: number;
  gst_rate_pct?: number;
  extend_days?: number;
  transaction_reference?: string;
  notes?: string;
  invoice_number?: string;
  reactivate?: boolean;
}

export interface TenantInvoiceResponse {
  id: string;
  tenant_id: string;
  invoice_number: string;
  plan_id: string | null;
  billing_period_start: string;
  billing_period_end: string;
  base_amount_inr: string | number;
  gst_amount_inr: string | number;
  total_amount_inr: string | number;
  payment_status: string;
  payment_mode: string | null;
  transaction_reference: string | null;
  paid_at: string | null;
  subscription_expires_at: string | null;
  tenant_status: string;
}

export interface AuditLogItem {
  id: string;
  school_id: string | null;
  actor_user_id: string | null;
  actor_role?: string | null;
  actor_email?: string | null;
  action: string;
  target_type: string;
  target_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export class SuperAdminApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function superAdminFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body && typeof init.body === "string") {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`/api/v1/super-admin${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  const payload = await parseApiResponse(res);
  if (!res.ok) {
    const detail =
      typeof payload?.detail === "string"
        ? payload.detail
        : Array.isArray(payload?.detail)
          ? payload.detail.map((item: { msg?: string }) => item?.msg || JSON.stringify(item)).join("; ")
          : payload?.message || (typeof payload?.error === "string" && payload.error) || `Request failed (${res.status})`;
    throw new SuperAdminApiError(detail, res.status);
  }

  return payload as T;
}

export function formatInr(value: string | number | null | undefined): string {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return "₹0";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(num);
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
