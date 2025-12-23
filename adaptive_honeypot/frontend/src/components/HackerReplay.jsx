import { useState } from "react";

export default function HackerReplay() {
  const [ip, setIp] = useState("");
  const [steps, setSteps] = useState([]);

  const replay = async () => {
    const res = await fetch(`/logs`);
    const data = await res.json();
    setSteps(data.filter(e => e.src_ip === ip));
  };

  return (
    <div className="card">
      <h3>Hacker Journey Replay</h3>

      <input
        placeholder="Attacker IP"
        value={ip}
        onChange={e => setIp(e.target.value)}
      />

      <button onClick={replay}>Replay</button>

      <pre style={{ marginTop: 10 }}>
        {steps.map((s, i) => (
          <div key={i}>
            [{s.attack_type}] → {s.payload}
          </div>
        ))}
      </pre>
    </div>
  );
}
