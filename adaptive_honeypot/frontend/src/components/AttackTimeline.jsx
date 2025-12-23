import { useEffect, useState } from "react";

export default function AttackTimeline() {
  const [events, setEvents] = useState([]);

  useEffect(() => {
    fetch("/logs")
      .then(res => res.json())
      .then(data => setEvents(data.reverse()));
  }, []);

  return (
    <div className="card">
      <h3>Attack Timeline</h3>

      {events.map((e, i) => (
        <div key={i}
             style={{
               borderLeft: "3px solid #3b82f6",
               paddingLeft: "10px",
               marginBottom: "8px"
             }}>
          <div><b>{e.attack_type}</b></div>
          <div>{e.src_ip}</div>
          <small>{new Date(e.ts * 1000).toLocaleTimeString()}</small>
        </div>
      ))}
    </div>
  );
}
