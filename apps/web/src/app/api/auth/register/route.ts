import { issueTokens } from "@/lib/auth-route";

export async function POST(request: Request) {
  const body = await request.json().catch(() => ({}));
  return issueTokens(
    "/v1/auth/register",
    { email: body.email, password: body.password, display_name: body.display_name || null },
    request,
  );
}
