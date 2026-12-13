import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

function base64UrlToUint8Array(base64Url: string): Uint8Array<ArrayBuffer> {
  const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
  const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), "=");
  const binary = atob(padded);
  const bytes = new Uint8Array(new ArrayBuffer(binary.length));
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

async function verifyHs256Signature(token: string, secret: string): Promise<boolean> {
  try {
    const parts = token.split(".");
    if (parts.length !== 3) return false;
    const key = await crypto.subtle.importKey(
      "raw",
      new TextEncoder().encode(secret),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["verify"]
    );
    const data = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
    const sig = base64UrlToUint8Array(parts[2]);
    return await crypto.subtle.verify("HMAC", key, sig, data);
  } catch {
    return false;
  }
}

async function parseAndVerifyJwtPayload(token: string, isSuperAdminRoute: boolean): Promise<any> {
  try {
    const parts = token.split(".");
    if (parts.length !== 3) return null;
    const headerJson = JSON.parse(new TextDecoder().decode(base64UrlToUint8Array(parts[0])));
    if (!headerJson || headerJson.alg !== "HS256") return null;

    const secret = isSuperAdminRoute
      ? process.env.SUPER_ADMIN_JWT_SECRET ||
        (process.env.JWT_SECRET_KEY ? `${process.env.JWT_SECRET_KEY}_super_admin_isolated_key` : "")
      : process.env.JWT_SECRET_KEY || "";

    if (secret) {
      const ok = await verifyHs256Signature(token, secret);
      if (!ok) return null;
    } else if (process.env.NODE_ENV === "production") {
      return null;
    }

    const base64Url = parts[1];
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split("")
        .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
        .join("")
    );
    const parsed = JSON.parse(jsonPayload);
    if (!parsed || typeof parsed !== "object") return null;

    // Reject tokens missing principal identifier
    if (!parsed.sub && !parsed.user_id) return null;

    // Validate expiration
    if (typeof parsed.exp === "number") {
      const nowSeconds = Math.floor(Date.now() / 1000);
      if (parsed.exp <= nowSeconds) {
        return null; // Expired
      }
    }

    return parsed;
  } catch {
    return null;
  }
}

const ROLE_DEFAULT_PATHS: Record<string, string> = {
  admin: "/",
  super_admin: "/super-admin",
  principal: "/principal",
  teacher: "/teacher",
  student: "/student",
  parent: "/parent",
};

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // Allow login pages, public API calls, Next.js internal routes and static assets
  if (
    pathname === "/login" ||
    pathname.startsWith("/login/") ||
    pathname === "/super-admin/login" ||
    pathname === "/verify-email" ||
    pathname.startsWith("/api") ||
    pathname.startsWith("/_next") ||
    pathname.includes(".")
  ) {
    return NextResponse.next();
  }

  // Check auth session cookies strictly scoped by plane (never mix Panel A/Panel B/tenant cookies)
  const isSuperAdminRoute = pathname.startsWith("/super-admin");
  const token = isSuperAdminRoute
    ? request.cookies.get("super_admin_token")?.value
    : request.cookies.get("access_token")?.value ||
      request.cookies.get("auth_token")?.value ||
      request.cookies.get("educore_session")?.value;

  if (!token) {
    const targetLogin = isSuperAdminRoute ? "/super-admin/login" : "/login";
    return NextResponse.redirect(new URL(targetLogin, request.url));
  }

  const payload = await parseAndVerifyJwtPayload(token, isSuperAdminRoute);
  if (!payload) {
    const targetLogin = isSuperAdminRoute ? "/super-admin/login" : "/login";
    const response = NextResponse.redirect(new URL(targetLogin, request.url));
    if (isSuperAdminRoute) {
      response.cookies.delete("super_admin_token");
    } else {
      response.cookies.delete("access_token");
      response.cookies.delete("auth_token");
      response.cookies.delete("educore_session");
    }
    return response;
  }

  const role = (payload.role || payload.user_type || "").toLowerCase();

  // Super-Admin control plane guard
  if (pathname.startsWith("/super-admin")) {
    if (role !== "super_admin") {
      return NextResponse.redirect(new URL(ROLE_DEFAULT_PATHS[role] || "/super-admin/login", request.url));
    }
    return NextResponse.next();
  }

  // Route containment guards
  if (pathname.startsWith("/student") && role !== "student" && role !== "admin" && role !== "super_admin") {
    return NextResponse.redirect(new URL(ROLE_DEFAULT_PATHS[role] || "/login", request.url));
  }

  if (pathname.startsWith("/parent") && role !== "parent" && role !== "admin" && role !== "super_admin") {
    return NextResponse.redirect(new URL(ROLE_DEFAULT_PATHS[role] || "/login", request.url));
  }

  if (pathname.startsWith("/teacher") && !["teacher", "principal", "admin", "super_admin"].includes(role)) {
    return NextResponse.redirect(new URL(ROLE_DEFAULT_PATHS[role] || "/login", request.url));
  }

  if (pathname.startsWith("/principal") && !["principal", "admin", "super_admin"].includes(role)) {
    return NextResponse.redirect(new URL(ROLE_DEFAULT_PATHS[role] || "/login", request.url));
  }

  // Admin routes: /, /teachers, /students, /academics, /fees
  const isAdminPath =
    pathname === "/" ||
    pathname === "/email-verification" ||
    pathname.startsWith("/teachers") ||
    pathname.startsWith("/students") ||
    pathname.startsWith("/academics") ||
    pathname.startsWith("/fees") ||
    pathname.startsWith("/users");

  if (isAdminPath && role !== "admin" && role !== "super_admin") {
    return NextResponse.redirect(new URL(ROLE_DEFAULT_PATHS[role] || "/login", request.url));
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    /*
     * Match all request paths except:
     * - api (API routes)
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     */
    "/((?!api|_next/static|_next/image|favicon.ico).*)",
  ],
};
