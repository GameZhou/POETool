const token = location.hash.slice(1) || history.state?.token;
history.replaceState({ token }, "", location.pathname);
export async function api(path, data) {
  const response = await fetch("/api/" + path, {
    method: data === undefined ? "GET" : "POST",
    headers: { "X-Workshop-Token": token, "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || response.statusText);
  return value;
}
export const query = (path, params) =>
  api(path + "?" + new URLSearchParams(params));
