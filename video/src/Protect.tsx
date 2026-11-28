import React from "react";
import { C, MONO } from "./theme";
import { Chip, Reveal, SceneFade } from "./ui";

const rows = [
  {
    event: "Terminal closed",
    result: "Relaunched in the background",
    note: "same options, same folder",
    color: C.green,
  },
  {
    event: "Wi-Fi drops",
    result: "Frozen, not killed",
    note: "resumes when the network is back",
    color: C.green,
  },
  {
    event: "Crash or error exit",
    result: "Retries until it works",
    note: "5 s → 5 min backoff with jitter",
    color: C.green,
  },
  {
    event: "You press Ctrl-C or stop",
    result: "Stays stopped",
    note: "even after a daemon restart or reboot",
    color: C.cyan,
  },
];

export const Protect: React.FC<{ total: number }> = ({ total }) => (
  <SceneFade total={total}>
    <div style={{ position: "absolute", left: 72, top: 44 }}>
      <Reveal start={0}>
        <div style={{ fontSize: 60, fontWeight: 800 }}>
          What <span style={{ color: C.green }}>protects</span> you
        </div>
      </Reveal>
    </div>
    <div style={{ position: "absolute", left: 72, right: 72, top: 138, display: "grid", gap: 14 }}>
      {rows.map((r, i) => (
        <Reveal key={r.event} start={14 + i * 62}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 22,
              padding: "16px 24px",
              borderRadius: 16,
              background: C.panel,
              border: `1.5px solid ${C.line}`,
            }}
          >
            <div style={{ width: 380 }}>
              <Chip color={C.amber}>{r.event}</Chip>
            </div>
            <span style={{ color: C.muted, fontSize: 34 }}>→</span>
            <div>
              <div style={{ fontSize: 32, fontWeight: 700, color: r.color }}>{r.result}</div>
              <div style={{ fontSize: 22, color: C.muted, fontFamily: MONO }}>{r.note}</div>
            </div>
          </div>
        </Reveal>
      ))}
    </div>
    <Reveal start={278} style={{ position: "absolute", left: 72, right: 72, bottom: 40 }}>
      <div style={{ fontSize: 28, color: C.text, textAlign: "center" }}>
        Lost your environment or credentials? It <b>tells you</b>. It never calls a new chat
        “recovered”.
      </div>
    </Reveal>
  </SceneFade>
);
