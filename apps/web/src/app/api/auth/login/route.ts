import { issueTokens } from "@/lib/auth-route";

export async function POST(request: Request) {
  const body = await request.json().catch(() => ({}));
  return issueTokens("/v1/auth/login", { email: body.email, password: body.password }, request);
}
