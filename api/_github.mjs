// Shared by the endpoints that read from GitHub. Vercel doesn't serve files
// whose names start with an underscore, so this isn't an endpoint itself.

export const REPO = 'https://api.github.com/repos/amoore108/emotion-to-scss-migration';

async function once(url, accept) {
  const response = await fetch(url, {
    headers: {
      accept,
      authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
      'user-agent': 'emotion-to-scss-migration',
    },
    signal: AbortSignal.timeout(4000),
  });
  if (!response.ok) {
    const error = new Error(`GitHub answered ${url} with ${response.status} ${await response.text()}`);
    // A 401 or 403 is the token, which trying again won't fix. A 429 or 5xx may pass.
    error.retry = response.status === 429 || response.status >= 500;
    throw error;
  }
  return response.text();
}

// Asks GitHub with the project's token, so visitors don't use up GitHub's
// limit for requests without one. Tries once more after a timeout, a network
// failure, a 429 or a 5xx.
export async function askGitHub(url, accept = 'application/vnd.github+json') {
  try {
    return await once(url, accept);
  } catch (error) {
    // Timeouts and network failures throw without `retry`, and are worth one more try.
    if (error.retry === false) throw error;
    console.warn(`Trying GitHub again: ${error.message}`);
    return once(url, accept);
  }
}

// Vercel's cache holds the answer, so visitors share one request to GitHub.
// The browser keeps it for a minute. While Vercel fetches a new answer in the
// background, it serves the old one rather than making the visitor wait.
export const cached = (seconds) => ({
  'cache-control': 'public, max-age=60',
  'vercel-cdn-cache-control': `max-age=${seconds}, stale-while-revalidate=600`,
});

// For when GitHub fails and there's nothing to fall back on. A short cache
// stops every visitor going to GitHub while it is failing.
export const failed = () => Response.json({error: 'GitHub did not answer'}, {
  status: 502,
  headers: {'cache-control': 'no-store', 'vercel-cdn-cache-control': 'max-age=30'},
});
