import { NextResponse, type NextRequest } from "next/server";

const PUBLIC = ["/login", "/register"];

/** Send signed-out browsers to /login and signed-in ones away from it. Real auth is enforced by core. */
export function proxy(request: NextRequest) {
  const signedIn = request.cookies.has("kr_session");
  const isPublic = PUBLIC.includes(request.nextUrl.pathname);
  if (!signedIn && !isPublic) return NextResponse.redirect(new URL("/login", request.url));
  if (signedIn && isPublic) return NextResponse.redirect(new URL("/", request.url));
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|ico)$).*)"],
};
