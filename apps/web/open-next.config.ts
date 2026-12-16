import { defineCloudflareConfig } from "@opennextjs/cloudflare";

// No incremental cache binding: every page here is rendered per request (signed-in app), so there is
// nothing worth caching in R2 yet. Add r2IncrementalCache if static/ISR pages appear.
export default defineCloudflareConfig({});
