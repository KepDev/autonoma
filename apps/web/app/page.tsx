"use client";

import { useEffect, useRef, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const WS = API.replace(/^http/, "ws");

type Run = { id: string; prompt: string; status: string; verdict?: string | null };
type Ev = { event?: string; status?: string; action?: string; verdict?: string };

export default function Home() {
  const [token, setToken] = useState<string>("");
  const [email, setEmail] = useState("me@example.com");
  const [password, setPassword] = useState("password");
  const [prompt, setPrompt] = useState("Va sur https://example.com et vérifie que le titre contient 'Example Domain'");
  const [runs, setRuns] = useState<Run[]>([]);
  const [live, setLive] = useState<Ev[]>([]);
  const ws = useRef<WebSocket | null>(null);

  const auth = async (path: "login" | "register") => {
    const r = await fetch(`${API}/auth/${path}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (r.ok) setToken((await r.json()).access_token);
  };

  const load = async () => {
    if (!token) return;
    const r = await fetch(`${API}/runs`, { headers: { Authorization: `Bearer ${token}` } });
    if (r.ok) setRuns(await r.json());
  };
  useEffect(() => { load(); const t = setInterval(load, 3000); return () => clearInterval(t); }, [token]);

  const create = async () => {
    const r = await fetch(`${API}/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ prompt }),
    });
    if (!r.ok) return;
    const run = await r.json();
    setLive([]);
    ws.current?.close();
    const sock = new WebSocket(`${WS}/ws/runs/${run.id}?token=${token}`);
    sock.onmessage = (m) => setLive((prev) => [...prev, JSON.parse(m.data)]);
    ws.current = sock;
    load();
  };

  if (!token) {
    return (
      <main style={{ maxWidth: 380, margin: "80px auto", padding: 16 }}>
        <h1>Autonoma</h1>
        <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="email"
          style={{ width: "100%", padding: 10, margin: "6px 0", background: "#141419", color: "#eee", border: "1px solid #333", borderRadius: 8 }} />
        <input value={password} type="password" onChange={(e) => setPassword(e.target.value)} placeholder="mot de passe"
          style={{ width: "100%", padding: 10, margin: "6px 0", background: "#141419", color: "#eee", border: "1px solid #333", borderRadius: 8 }} />
        <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
          <button onClick={() => auth("login")} style={{ flex: 1, padding: 10, borderRadius: 8, border: 0, background: "#6d5efc", color: "#fff" }}>Se connecter</button>
          <button onClick={() => auth("register")} style={{ flex: 1, padding: 10, borderRadius: 8, border: "1px solid #444", background: "transparent", color: "#eee" }}>Créer un compte</button>
        </div>
      </main>
    );
  }

  return (
    <main style={{ maxWidth: 820, margin: "40px auto", padding: 16 }}>
      <h1>Autonoma — AI QA Engineer</h1>
      <div style={{ display: "flex", gap: 8, margin: "16px 0" }}>
        <input value={prompt} onChange={(e) => setPrompt(e.target.value)}
          style={{ flex: 1, padding: 10, borderRadius: 8, border: "1px solid #333", background: "#141419", color: "#eee" }} />
        <button onClick={create} style={{ padding: "10px 16px", borderRadius: 8, border: 0, background: "#6d5efc", color: "#fff" }}>Lancer</button>
      </div>

      {live.length > 0 && (
        <div style={{ padding: 12, marginBottom: 16, borderRadius: 8, background: "#10101a", border: "1px solid #262640" }}>
          <div style={{ fontSize: 12, opacity: 0.6, marginBottom: 6 }}>Live</div>
          {live.map((e, i) => (
            <div key={i} style={{ fontSize: 13, padding: "2px 0" }}>
              {e.event === "verdict" ? `✅ verdict: ${e.verdict}` : e.action ? `▸ ${e.action} (${e.status})` : `● ${e.status}${e.verdict ? " — " + e.verdict : ""}`}
            </div>
          ))}
        </div>
      )}

      <ul style={{ listStyle: "none", padding: 0 }}>
        {runs.map((r) => (
          <li key={r.id} style={{ padding: 12, marginBottom: 8, borderRadius: 8, background: "#141419", border: "1px solid #222" }}>
            <div style={{ fontSize: 13, opacity: 0.6 }}>{r.status}</div>
            <div>{r.prompt}</div>
            {r.verdict && <div style={{ marginTop: 6, fontSize: 13, color: "#9ad" }}>→ {r.verdict}</div>}
          </li>
        ))}
      </ul>
    </main>
  );
}
