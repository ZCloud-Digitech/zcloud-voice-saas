/** Model/provider administration lives in /hq-admin; regular clients are sent to the overview. */
export const CLIENT_REDIRECTS = [
  { source: "/model-configurations", destination: "/overview", permanent: false },
  { source: "/model-configurations/:path*", destination: "/overview", permanent: false },
] as const;
