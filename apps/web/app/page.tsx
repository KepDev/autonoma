"use client";

import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type Run = { id: string; prompt: string; status: string; verdict?: string | null };

export default function Home() {
  const [prompt, setPrompt] = useState("Va sur example.com et vérifie que le titre contient 'Example'");
  const [runs, setRuns] = useState<Run[]>([]);

  const load = async () => {
    const r = await fetch(`${API}/runs`);
    setRuns(await r.json());
  };
  useEffect(() => { load(); const t = setInterval(load, 3000); return () => clearInterval(t); }, []);

  const create = async () => {
    await fetch(`${API}/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt }),
    });
    load();
  };

  return (
    <main style={{ maxWidth: 760, margin: "40px auto", padding: 16 }}>
      <h1>Autonoma — AI QA Engineer</h1>
      <p style={{ opacity: 0.7 }}>Donne une instruction en langage naturel. L'agent planifie, agit, vérifie.</p>
      <div style={{ display: "flex", gap: 8, margin: "16px 0" }}>
        <input value={prompt} onChange={(e) => setPrompt(e.target.value)}
          style={{ flex: 1, padding: 10, borderRadius: 8, border: "1px solid #333", background: "#141419", color: "inherit" }} />
        <button onClick={create} style={{ padding: "10px 16px", borderRadius: 8, border: 0, background: "#6d5efc", color: "#fff", cursor: "pointer" }}>
          Lancer
        </button>
      </div>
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
