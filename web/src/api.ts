import type { Plan, Plugin, Snapshot } from "./types";

async function json<T>(r: Response): Promise<T> {
  if (!r.ok) throw new Error(`${r.status}: ${await r.text()}`);
  return r.json() as Promise<T>;
}

function post<T>(url: string, body?: unknown): Promise<T> {
  return fetch(url, {
    method: "POST",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  }).then((r) => json<T>(r));
}

export const api = {
  create: (novel_text: string, mode: string) =>
    post<Snapshot>("/api/projects", { novel_text, mode }),
  get: (pid: string) => fetch(`/api/projects/${pid}`).then((r) => json<Snapshot>(r)),
  run: (pid: string) => post<Snapshot>(`/api/projects/${pid}/run`),
  feedback: (pid: string, text: string) =>
    post<Plan>(`/api/projects/${pid}/feedback`, { text }),
  confirm: (pid: string) => post<Snapshot>(`/api/projects/${pid}/confirm`),
  lock: (pid: string) => post<Snapshot>(`/api/projects/${pid}/lock`),
  rollback: (pid: string, step_id: string, version: number) =>
    post<Snapshot>(`/api/projects/${pid}/rollback`, { step_id, version }),
  plugins: () => fetch("/api/plugins").then((r) => json<Plugin[]>(r)),
};

export function connectWS(pid: string, onMessage: (s: Snapshot) => void): WebSocket {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/projects/${pid}`);
  ws.onmessage = (e) => onMessage(JSON.parse(e.data) as Snapshot);
  return ws;
}
