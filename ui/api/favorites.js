export function uploadBatch(sent) {
  return fetch("/api/member/favorites", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(sent),
    signal: AbortSignal.timeout(15000),
  });
}
