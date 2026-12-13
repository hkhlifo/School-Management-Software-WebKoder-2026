import { redirect } from "next/navigation";

export default function LegacySuperAdminLogin() {
  const erpUrl = (process.env.NEXT_PUBLIC_ERP_URL || "http://localhost:3000").replace(/\/+$/, "");
  redirect(`${erpUrl}/super-admin/login`);
}

