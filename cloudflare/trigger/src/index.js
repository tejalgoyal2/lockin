// Starts lockin's scan workflow (workflow_dispatch with scheduled=true) on the Worker's cron. The workflow's gate turns
// the trigger into "wait for the slot, then scan" or "slot already done", so an extra or a repeated trigger is harmless.
// No secret is ever logged: GH_TOKEN goes only into the Authorization header.

async function dispatch(env) {
  const url = `https://api.github.com/repos/${env.REPO}/actions/workflows/${env.WORKFLOW}/dispatches`;
  const body = JSON.stringify({ ref: env.BRANCH, inputs: { scheduled: "true", dry_run: "false" } });
  for (let attempt = 1; attempt <= 3; attempt++) {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "lockin-trigger",
        "Content-Type": "application/json",
      },
      body,
    });
    if (res.status === 204) {
      console.log(`dispatched ${env.WORKFLOW} on ${env.BRANCH} (attempt ${attempt})`);
      return;
    }
    const detail = (await res.text()).slice(0, 300);
    console.log(`dispatch failed: HTTP ${res.status} ${detail} (attempt ${attempt})`);
    if (res.status === 401 || res.status === 403 || res.status === 404 || res.status === 422) break;  // retrying won't help
    await new Promise((r) => setTimeout(r, attempt * 5000));
  }
  throw new Error("could not start the scan workflow");
}

export default {
  async scheduled(controller, env, ctx) {
    if (!env.GH_TOKEN) throw new Error("GH_TOKEN is not set: npx wrangler secret put GH_TOKEN");
    ctx.waitUntil(dispatch(env));
  },
  async fetch() {
    return new Response("lockin-trigger runs on a cron only\n", { status: 404 });
  },
};
