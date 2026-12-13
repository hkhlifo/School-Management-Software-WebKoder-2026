export interface SchoolProfile {
  name: string;
  school_code?: string | null;
  logo_url?: string | null;
  affiliation_board?: string | null;
  affiliation_number?: string | null;
  udise_code?: string | null;
  address_line?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  contact_phone?: string | null;
  school_pan?: string | null;
  section_80c_registration_no?: string | null;
}

export interface PublicSchoolBranding {
  name: string;
  school_code: string;
  slug?: string;
  logo_url?: string | null;
  primary_color_hex?: string | null;
  city?: string | null;
  affiliation_board?: string | null;
  status?: string;
}

export function formatSchoolAddress(profile?: SchoolProfile | null): string {
  if (!profile) return "";
  return [profile.address_line, profile.city, profile.state, profile.pincode]
    .filter(Boolean)
    .join(", ");
}

export function formatAffiliationMeta(profile?: SchoolProfile | null): string {
  if (!profile) return "";
  const parts: string[] = [];
  if (profile.affiliation_board) parts.push(profile.affiliation_board);
  if (profile.affiliation_number) parts.push(`Affiliation No: ${profile.affiliation_number}`);
  if (profile.school_code) parts.push(`School Code: ${profile.school_code}`);
  return parts.join(" • ");
}
