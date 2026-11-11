import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useToast } from "../components/overlay";
import { Badge, StudentLink } from "../components/ui";
import { api, post } from "../lib/api";
import { cls, num, pct } from "../lib/format";

type Msg = { me?: boolean; text: string; thinking?: boolean; cards?: any[]; engine?: string; note?: string };

// the conversation survives moving to another page and back (until sign-out or reload)
let chatLog: Msg[] = [];
let speakOn = true;
try {
  speakOn = localStorage.getItem("sk_speak") !== "0";
} catch {
  /* storage blocked */
}

function speak(text: string) {
  if (!speakOn || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const v = speechSynthesis.getVoices();
  u.voice = v.find((x) => x.lang === "en-IN") || v.find((x) => x.lang.startsWith("en")) || null;
  u.rate = 1.02;
  speechSynthesis.speak(u);
}

// example questions use this person's own batches, departments, staff and best student
function useExamples() {
  const { meta, institute } = useSession();
  const best = useQuery({ queryKey: ["best"], queryFn: () => api("/api/best") }).data as any;
  const star = best?.skillage?.name || best?.online?.name || best?.offline?.name;
  const batch = meta.batches[0];
  const [d1, d2] = meta.departments;
  const faculty = meta.staff.find((x) => x.role === "faculty");
  const mentor = meta.staff.find((x) => x.role === "mentor");
  const modes = new Set(meta.batches.map((b) => b.mode));
  const list = [
    `Who is the best student in ${institute}?`,
    modes.has("offline") ? "Best offline student" : modes.has("online") ? "Best online student" : "",
    batch ? `Top students in ${batch.name}` : "",
    d1 ? `Students at risk in ${d1.name}` : "Students at risk",
    star ? `Tell me about ${star}` : "",
    "Pending evaluations",
    faculty ? `How is ${faculty.name} doing?` : "",
    mentor ? `Tell me about mentor ${mentor.name}` : "",
    "What is the schedule today?",
    d2 || d1 ? `How is the ${(d2 || d1).name} department?` : "",
  ];
  return { examples: list.filter(Boolean), star };
}

function Card({ c, ask }: { c: any; ask: (q: string) => void }) {
  if (c.type === "student") {
    const p = c.data;
    return (
      <div className="mini">
        <div className="row">
          <b>
            <StudentLink id={p.id}>{p.name}</StudentLink>
          </b>
          <span className="muted">
            {p.roll_no} · {p.batch_name}
          </span>
          <Badge s={p.band} />
        </div>
        <div className="stats">
          <div>
            <b>{num(p.composite)}</b>score
          </div>
          <div>
            <b>{p.batch_rank ?? "–"}</b>batch rank
          </div>
          <div>
            <b>{pct(p.assignment_pct)}</b>assign.
          </div>
          <div>
            <b>{pct(p.class_activity_pct)}</b>class act.
          </div>
        </div>
      </div>
    );
  }
  if (c.type === "leaderboard") {
    return (
      <div className="mini">
        <b>
          {c.data.scope}
          {c.data.mode ? " · " + c.data.mode : ""}
        </b>
        {c.data.students.map((s: any) => (
          <div className="row" style={{ marginTop: 4 }} key={s.id}>
            <span className={`pos p${s.position}`}>{s.position}</span>
            <StudentLink id={s.id}>{s.name}</StudentLink>
            <span className="muted small">{s.batch_name}</span>
            <span className="spacer" />
            <b>{num(s.score)}</b>
          </div>
        ))}
      </div>
    );
  }
  if (c.type === "choices") {
    return (
      <div className="chips" style={{ marginTop: 8 }}>
        {c.data.map((m: any, i: number) => (
          <button key={i} className="chip" onClick={() => ask(`Tell me about ${m.name} ${m.roll_no}`)}>
            {m.name} · {m.batch}
          </button>
        ))}
      </div>
    );
  }
  return null;
}

export function Assistant() {
  const { meta } = useSession();
  const { examples, star } = useExamples();
  const toast = useToast();
  const [log, setLog] = useState<Msg[]>(chatLog);
  const [speakState, setSpeak] = useState(speakOn);
  const [live, setLive] = useState(false);
  const [q, setQ] = useState("");
  const chat = useRef<HTMLDivElement>(null);
  const rec = useRef<any>(null);
  const qRef = useRef("");
  const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

  const update = (next: Msg[]) => {
    chatLog = next;
    setLog(next);
  };
  useEffect(() => {
    if (chat.current) chat.current.scrollTop = chat.current.scrollHeight;
  }, [log]);
  useEffect(() => () => rec.current?.stop(), []);

  const ask = async (text: string) => {
    text = (text || "").trim();
    if (!text) return;
    const base = [...chatLog, { me: true, text }];
    update([...base, { text: "Thinking…", thinking: true }]);
    try {
      const r = await post("/api/assistant/ask", { question: text });
      update([...base, { text: r.answer, cards: r.cards, engine: r.engine, note: r.note }]);
      speak(r.answer);
    } catch (e: any) {
      update([...base, { text: "Sorry: " + e.message }]);
    }
  };

  const setInput = (v: string) => {
    qRef.current = v;
    setQ(v);
  };

  const micClick = () => {
    if (rec.current) {
      rec.current.stop();
      return;
    }
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    const r = new SR();
    r.lang = "en-IN";
    r.interimResults = true;
    r.maxAlternatives = 1;
    let finalText = "";
    r.onresult = (ev: any) => {
      let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) finalText += ev.results[i][0].transcript;
        else interim += ev.results[i][0].transcript;
      }
      setInput(finalText + interim);
    };
    r.onerror = (ev: any) => toast("Microphone: " + ev.error, "error");
    r.onend = () => {
      setLive(false);
      rec.current = null;
      const v = qRef.current.trim();
      if (v) {
        setInput("");
        ask(v);
      }
    };
    rec.current = r;
    setLive(true);
    r.start();
  };

  return (
    <>
      <div className="head">
        <div>
          <h1>Ask about any student</h1>
          <div className="muted">
            Speak or type. Answers come from live data and are read aloud.{" "}
            {meta.ai_enabled ? "Engine: Claude AI." : "Engine: built-in (add an Anthropic API key for free-form questions)."}
          </div>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={speakState}
            onChange={(e) => {
              speakOn = e.target.checked;
              setSpeak(speakOn);
              try {
                localStorage.setItem("sk_speak", speakOn ? "1" : "0");
              } catch {
                /* storage blocked */
              }
              if (!speakOn && "speechSynthesis" in window) speechSynthesis.cancel();
            }}
          />{" "}
          Read answers aloud
        </label>
      </div>
      <div className="card mb">
        <div className="chat" id="chat" ref={chat}>
          {log.length ? (
            log.map((m, i) =>
              m.me ? (
                <div key={i} className="msg me">
                  {m.text}
                </div>
              ) : (
                <div key={i} className={cls("msg bot", m.thinking && "thinking")}>
                  {m.text}
                  {(m.cards || []).map((c, j) => (
                    <Card key={j} c={c} ask={ask} />
                  ))}
                  <div className="meta">
                    {m.engine === "claude" ? "Claude AI" : m.engine === "built-in" ? "Built-in engine" : ""}
                    {m.note ? " · " + m.note : ""}
                  </div>
                </div>
              ),
            )
          ) : (
            <div className="empty">
              <Icon n="mic" />
              Tap the microphone and ask, for example:
              <br />
              {star && (
                <>
                  <i>“Tell me about {star}”</i> ·{" "}
                </>
              )}
              <i>“Who is the best student?”</i>
            </div>
          )}
        </div>
      </div>
      <div className="card">
        <div className="row" style={{ gap: 16 }}>
          <button
            className={cls("mic", live && "live")}
            title={SR ? "Tap to speak" : "Voice input needs Chrome or Edge on localhost/https"}
            aria-label="Tap to speak"
            disabled={!SR}
            onClick={micClick}
          >
            <Icon n="mic" />
          </button>
          <form
            style={{ flex: 1, display: "flex", gap: 8, minWidth: 240 }}
            onSubmit={(e) => {
              e.preventDefault();
              const v = q;
              setInput("");
              ask(v);
            }}
          >
            <input
              value={q}
              onChange={(e) => setInput(e.target.value)}
              placeholder={SR ? "Listening fills this in… or type here" : "Voice needs Chrome or Edge - type your question"}
              autoComplete="off"
            />
            <button className="primary">Ask</button>
          </form>
        </div>
        <div className="chips" style={{ marginTop: 14 }}>
          {examples.map((x) => (
            <button key={x} className="chip" onClick={() => ask(x)}>
              {x}
            </button>
          ))}
        </div>
      </div>
    </>
  );
}
