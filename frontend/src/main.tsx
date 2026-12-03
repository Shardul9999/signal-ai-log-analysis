import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./style.css";
import "./glass.css";

// The frosted-glass styles in glass.css are scoped under html[data-look].
document.documentElement.dataset.look = "frosted";

// Theme: the user's saved choice, otherwise the operating system's setting.
type Theme = "light" | "dark";
const THEME_KEY = "signal-theme";
const savedTheme = localStorage.getItem(THEME_KEY);
const initialTheme: Theme =
  savedTheme === "light" || savedTheme === "dark"
    ? savedTheme
    : matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
document.documentElement.dataset.theme = initialTheme;
// Feed the pointer position to the hovered tile for its glass sheen.
window.addEventListener(
  "pointermove",
  (event) => {
    const tile = (event.target as Element | null)?.closest?.(".tile");
    if (!(tile instanceof HTMLElement)) return;
    const box = tile.getBoundingClientRect();
    tile.style.setProperty("--mx", `${event.clientX - box.left}px`);
    tile.style.setProperty("--my", `${event.clientY - box.top}px`);
  },
  { passive: true },
);

type Log = {
  id: string;
  timestamp: string;
  service: string;
  severity: string;
  message: string;
  latency_ms: number;
};
type Cluster = {
  id: string;
  service: string;
  count: number;
  example: string;
  first_seen?: string;
  last_seen?: string;
};
type Summary = {
  overview?: string;
  suspected_cause?: string;
  mode?: string;
  confidence?: number;
  next_steps?: string[];
  evidence_ids?: string[];
};
type Incident = {
  id: string;
  service: string;
  kind: string;
  status: string;
  count: number;
  first_seen: string;
  last_seen?: string;
  notification_status: string;
  summary: Summary;
};
type Config = { mode: string; ai_mode: string };
type Tab = "Overview" | "Logs" | "Incidents" | "Clusters";
type IconName =
  | "search"
  | "close"
  | "check"
  | "plus"
  | "logout"
  | "arrow"
  | "pause"
  | "eye"
  | "overview"
  | "logs"
  | "incidents"
  | "clusters"
  | "sun"
  | "moon";

const paths: Record<IconName, React.ReactNode> = {
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="m16 16 5 5" />
    </>
  ),
  close: <path d="m6 6 12 12M6 18 18 6" />,
  check: <path d="m5 12 4 4L19 6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  logout: <path d="M9 4H4v16h5m4-8h8m-4-4 4 4-4 4" />,
  arrow: <path d="M5 12h14m-5-5 5 5-5 5" />,
  pause: <path d="M8 5v14M16 5v14" />,
  eye: (
    <>
      <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  overview: (
    <>
      <rect x="4" y="4" width="7" height="7" rx="1.5" />
      <rect x="13" y="4" width="7" height="7" rx="1.5" />
      <rect x="4" y="13" width="7" height="7" rx="1.5" />
      <rect x="13" y="13" width="7" height="7" rx="1.5" />
    </>
  ),
  logs: <path d="M4 6h16M4 12h16M4 18h10" />,
  incidents: (
    <>
      <path d="M12 4 3 19.5h18Z" />
      <path d="M12 10v4.5m0 2.5v.01" />
    </>
  ),
  clusters: (
    <>
      <path d="m12 4 8 4-8 4-8-4Z" />
      <path d="m4 12 8 4 8-4M4 16l8 4 8-4" />
    </>
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2m0 15v2M4.6 4.6 6 6m12 12 1.4 1.4M2.5 12h2m15 0h2M4.6 19.4 6 18M18 6l1.4-1.4" />
    </>
  ),
  moon: <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />,
};
function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}

function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setSize((s) => (s.width === width && s.height === height ? s : { width, height }));
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, size.width, size.height] as const;
}

const formatNumber = (n: number) => new Intl.NumberFormat().format(n);
const isError = (log: Log) => ["ERROR", "CRITICAL"].includes(log.severity);
const isActive = (i: Incident) => ["open", "acknowledged"].includes(i.status);
const hhmm = (ms: number) =>
  new Date(ms).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
const clock = (value: string) =>
  new Date(value).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
const ago = (value?: string) => {
  if (!value) return "—";
  const s = Math.max(0, (Date.now() - new Date(value).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
};
const readable = (value: string) => value.replaceAll("_", " ");
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const summaryLabel = (mode?: string) =>
  mode === "live"
    ? "AI summary"
    : mode === "offline"
      ? "Offline summary"
      : mode === "fallback"
        ? "Fallback summary"
        : "Summary pending";

/* ---------- Charts ---------- */
const niceCeil = (value: number) => {
  const power = 10 ** Math.floor(Math.log10(Math.max(1, value)));
  return ([1, 2, 4, 6, 8, 10].find((step) => step * power >= value) ?? 10) * power;
};

function ThroughputChart({ logs }: { logs: Log[] }) {
  const [ref, width, height] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const minutes = width && width < 560 ? 30 : 60;
  const series = useMemo(() => {
    const now = Math.floor(Date.now() / 60000) * 60000;
    const start = now - (minutes - 1) * 60000;
    const buckets = Array.from({ length: minutes }, (_, i) => ({
      minute: start + i * 60000,
      total: 0,
      errors: 0,
    }));
    for (const log of logs) {
      const index = Math.floor((new Date(log.timestamp).getTime() - start) / 60000);
      if (index < 0 || index >= minutes) continue;
      buckets[index].total++;
      if (isError(log)) buckets[index].errors++;
    }
    return buckets;
  }, [logs, minutes]);
  const peak = Math.max(0, ...series.map((b) => b.total));
  const top = niceCeil(Math.max(peak, 4));
  const axis = 36,
    // The plot fills whatever height the tile gives it.
    plotH = height ? Math.max(120, Math.floor(height) - 1) : 168,
    plotW = Math.max(0, width - axis),
    pitch = plotW / minutes,
    barW = Math.max(2, pitch * 0.6);
  const y = (v: number) => plotH - (v / top) * plotH;
  const shown = hover === null ? null : series[hover];
  return (
    <div className="chart">
      <div className="chart-readout">
        {shown ? (
          <>
            <strong className="mono">{hhmm(shown.minute)}</strong>
            <span>{formatNumber(shown.total - shown.errors)} successful</span>
            <span className="red">{formatNumber(shown.errors)} errors</span>
          </>
        ) : (
          <>
            <span>
              <i className="key key-ok" />
              Successful
            </span>
            <span>
              <i className="key key-err" />
              Errors
            </span>
            <span className="dim">Peak {formatNumber(peak)}/min</span>
          </>
        )}
      </div>
      <div ref={ref} className="chart-canvas chart-fill" onMouseLeave={() => setHover(null)}>
        {peak === 0 && (
          <div className="chart-empty">No events in the last {minutes} minutes</div>
        )}
        {width > 0 && (
          <svg
            width={width}
            height={plotH + 1}
            role="img"
            aria-label={`Events per minute for the last ${minutes} minutes, peak ${peak}`}
          >
            {[0, 0.5, 1].map((f) => (
              <g key={f}>
                <line
                  className="grid-line"
                  x1={axis}
                  x2={width}
                  y1={Math.round(y(top * f)) + 0.5}
                  y2={Math.round(y(top * f)) + 0.5}
                />
                <text className="axis-text" x={0} y={y(top * f) + (f === 1 ? 10 : f === 0 ? -2 : 4)}>
                  {formatNumber(top * f)}
                </text>
              </g>
            ))}
            {series.map((b, i) => {
              const x = axis + i * pitch + (pitch - barW) / 2;
              const okH = ((b.total - b.errors) / top) * plotH;
              const errH = (b.errors / top) * plotH;
              return (
                <g key={b.minute} onMouseEnter={() => peak > 0 && setHover(i)}>
                  <rect
                    className={hover === i ? "col-hover" : "col-hit"}
                    x={axis + i * pitch}
                    y={0}
                    width={pitch}
                    height={plotH}
                  />
                  {okH > 0 && (
                    <rect className="bar-ok" x={x} y={plotH - okH} width={barW} height={okH} />
                  )}
                  {errH > 0 && (
                    <rect
                      className="bar-err"
                      x={x}
                      y={plotH - okH - errH}
                      width={barW}
                      height={Math.max(errH, 2)}
                    />
                  )}
                </g>
              );
            })}
          </svg>
        )}
      </div>
      <div className="chart-axis mono" style={{ paddingLeft: axis }}>
        <span>{hhmm(series[0].minute)}</span>
        <span>{hhmm(series[Math.floor(minutes / 2)].minute)}</span>
        <span>Now</span>
      </div>
    </div>
  );
}

/* ---------- Incident timeline ---------- */
const INCIDENT_KINDS: Record<string, { label: string; cls: string }> = {
  error_cluster: { label: "New error pattern", cls: "k-new" },
  error_rate: { label: "Error spike", cls: "k-rate" },
  latency: { label: "Latency spike", cls: "k-lat" },
};
const kindOf = (kind: string) =>
  INCIDENT_KINDS[kind] ?? { label: readable(kind), cls: "k-new" };
const TIMELINE_RANGES = {
  "1h": { ms: 3600_000, words: "hour" },
  "6h": { ms: 6 * 3600_000, words: "6 hours" },
  "24h": { ms: 24 * 3600_000, words: "24 hours" },
};
type TimelineRange = keyof typeof TIMELINE_RANGES;
const incidentEnd = (i: Incident) => new Date(i.last_seen || i.first_seen).getTime();
const duration = (ms: number) => {
  const m = Math.round(ms / 60000);
  return m < 1 ? "under 1m" : m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`;
};
const shorten = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, max - 1)}…` : text;

function TimelineLegend({ note }: { note: string }) {
  return (
    <>
      {Object.values(INCIDENT_KINDS).map((k) => (
        <span key={k.cls}>
          <i className={`key ${k.cls}`} />
          {k.label}
        </span>
      ))}
      <span className="dim">{note}</span>
    </>
  );
}

function IncidentTimeline({
  incidents,
  onOpen,
}: {
  incidents: Incident[];
  onOpen: (id: string) => void;
}) {
  const [range, setRange] = useState<TimelineRange>("6h");
  return (
    <Tile
      className="span-4"
      label="Incident timeline"
      right={
        <div className="seg" role="group" aria-label="Time range">
          {(Object.keys(TIMELINE_RANGES) as TimelineRange[]).map((value) => (
            <button
              key={value}
              className={range === value ? "on" : ""}
              aria-pressed={range === value}
              onClick={() => setRange(value)}
            >
              {value}
            </button>
          ))}
        </div>
      }
    >
      <TimelineLanes incidents={incidents} range={range} onOpen={onOpen} />
    </Tile>
  );
}

function TimelineLanes({
  incidents,
  range,
  onOpen,
}: {
  incidents: Incident[];
  range: TimelineRange;
  onOpen: (id: string) => void;
}) {
  const [ref, width] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<string | null>(null);
  const { ms: span, words } = TIMELINE_RANGES[range];
  const now = Date.now();
  const start = now - span;
  const shown = incidents.filter((i) => incidentEnd(i) >= start);
  // One row per service, most recently active first.
  const lanes = [...new Set(
    [...shown].sort((a, b) => incidentEnd(b) - incidentEnd(a)).map((i) => i.service),
  )];
  const maxLanes = 10;
  const visible = lanes.slice(0, maxLanes);
  const labelW = width < 560 ? 104 : 168;
  const rowH = 30;
  const plotW = Math.max(0, width - labelW);
  const x = (t: number) => labelW + ((Math.max(t, start) - start) / span) * plotW;
  const active = shown.find((i) => i.id === hover);
  return (
    <div className="chart">
      <div className="chart-readout">
        {active ? (
          <>
            <strong>{active.service}</strong>
            <span>
              <i className={`key ${kindOf(active.kind).cls}`} />
              {kindOf(active.kind).label}
            </span>
            <span className="mono">
              {hhmm(new Date(active.first_seen).getTime())} · {duration(incidentEnd(active) - new Date(active.first_seen).getTime())}
            </span>
            <span className="dim">{active.status}</span>
          </>
        ) : (
          <TimelineLegend note={`${plural(shown.length, "incident")} in the last ${words}`} />
        )}
      </div>
      <div ref={ref} className="chart-canvas" onMouseLeave={() => setHover(null)}>
        {!shown.length && (
          <div className="chart-empty chart-empty-full">No incidents in the last {words}</div>
        )}
        {width > 0 && shown.length > 0 && (
          <svg
            width={width}
            height={visible.length * rowH}
            role="img"
            aria-label={`${plural(shown.length, "incident")} across ${plural(lanes.length, "service")} in the last ${words}`}
          >
            {[0.25, 0.5, 0.75].map((f) => (
              <line
                key={f}
                className="grid-line"
                x1={Math.round(labelW + f * plotW) + 0.5}
                x2={Math.round(labelW + f * plotW) + 0.5}
                y1={0}
                y2={visible.length * rowH}
              />
            ))}
            {visible.map((name, row) => (
              <g key={name}>
                <line
                  className="lane-line"
                  x1={labelW}
                  x2={width}
                  y1={row * rowH + rowH / 2 + 0.5}
                  y2={row * rowH + rowH / 2 + 0.5}
                />
                <text className="lane-label" x={0} y={row * rowH + rowH / 2 + 4}>
                  {shorten(name, labelW < 150 ? 12 : 21)}
                </text>
                {shown
                  .filter((i) => i.service === name)
                  // Long "new error" bars first, so shorter spikes are drawn on top of them.
                  .sort((a, b) => Number(a.kind !== "error_cluster") - Number(b.kind !== "error_cluster"))
                  .map((i) => {
                    const left = x(new Date(i.first_seen).getTime());
                    const w = Math.max(6, x(incidentEnd(i)) - left);
                    return (
                      <rect
                        key={i.id}
                        className={`lane-bar ${kindOf(i.kind).cls} ${isActive(i) ? "" : "is-closed"} ${hover === i.id ? "is-hover" : ""}`}
                        x={Math.min(left, width - w)}
                        y={row * rowH + 8}
                        width={w}
                        height={rowH - 16}
                        rx={3}
                        tabIndex={0}
                        role="button"
                        aria-label={`${i.service}: ${kindOf(i.kind).label}, ${i.status}`}
                        onMouseEnter={() => setHover(i.id)}
                        onFocus={() => setHover(i.id)}
                        onClick={() => onOpen(i.id)}
                        onKeyDown={(e) => e.key === "Enter" && onOpen(i.id)}
                      />
                    );
                  })}
              </g>
            ))}
          </svg>
        )}
      </div>
      {lanes.length > maxLanes && (
        <p className="lane-more dim">+ {plural(lanes.length - maxLanes, "more service")}</p>
      )}
      <div className="chart-axis mono" style={{ paddingLeft: labelW }}>
        <span>{hhmm(start)}</span>
        <span>{hhmm(start + span / 2)}</span>
        <span>Now</span>
      </div>
    </div>
  );
}

function RateRing({ rate }: { rate: number }) {
  const size = 148,
    stroke = 10,
    r = (size - stroke) / 2,
    circumference = 2 * Math.PI * r;
  return (
    <svg width="100%" height="100%" viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
      <circle className="ring-track" cx={size / 2} cy={size / 2} r={r} strokeWidth={stroke} />
      {rate > 0 && (
        <circle
          className="ring-arc"
          cx={size / 2}
          cy={size / 2}
          r={r}
          strokeWidth={stroke}
          strokeDasharray={`${Math.max(rate * circumference, 4)} ${circumference}`}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      )}
    </svg>
  );
}

function RateBar({ rate }: { rate: number }) {
  return (
    <span className="ratebar" aria-hidden="true">
      <span style={{ width: `${Math.min(100, rate * 100)}%` }} />
    </span>
  );
}

function Tile({
  label,
  right,
  className = "",
  children,
}: {
  label?: React.ReactNode;
  right?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <section className={`tile ${className}`}>
      {(label || right) && (
        <header className="tile-head">
          <span className="label">{label}</span>
          {right}
        </header>
      )}
      {children}
    </section>
  );
}
function Empty({ title, text }: { title: string; text: string }) {
  return (
    <div className="empty">
      <span className="empty-dots" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      <strong>{title}</strong>
      <p>{text}</p>
    </div>
  );
}

const tabs: Tab[] = ["Overview", "Logs", "Incidents", "Clusters"];
const tabIcons: Record<Tab, IconName> = {
  Overview: "overview",
  Logs: "logs",
  Incidents: "incidents",
  Clusters: "clusters",
};

function App() {
  const [key, setKey] = useState(""),
    [input, setInput] = useState(""),
    [connected, setConnected] = useState(false);
  const [logs, setLogs] = useState<Log[]>([]),
    [clusters, setClusters] = useState<Cluster[]>([]),
    [incidents, setIncidents] = useState<Incident[]>([]);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [service, setService] = useState(""),
    [severity, setSeverity] = useState(""),
    [query, setQuery] = useState("");
  const [config, setConfig] = useState<Config | null>(null),
    [tab, setTab] = useState<Tab>("Overview");
  const [authenticating, setAuthenticating] = useState(false),
    [seeding, setSeeding] = useState(false),
    [pending, setPending] = useState("");
  const [incidentFilter, setIncidentFilter] = useState("active");
  const [theme, setTheme] = useState<Theme>(initialTheme);
  function chooseTheme(next: Theme) {
    setTheme(next);
    document.documentElement.dataset.theme = next;
    localStorage.setItem(THEME_KEY, next);
  }
  const [expanded, setExpanded] = useState<string | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const api = useCallback(
    async (path: string, options: RequestInit = {}) => {
      const response = await fetch(path, {
        ...options,
        headers: {
          "Content-Type": "application/json",
          "X-API-Key": key,
          ...options.headers,
        },
      });
      if (!response.ok)
        throw new Error(
          response.status === 401
            ? "Your workspace key was rejected. Please reconnect."
            : `Request failed (${response.status}). Please try again.`,
        );
      return response.json();
    },
    [key],
  );
  const refresh = useCallback(async () => {
    try {
      const [l, c, i, cfg] = await Promise.all([
        api("/api/logs?limit=300"),
        api("/api/clusters"),
        api("/api/incidents"),
        api("/api/config"),
      ]);
      setLogs(l);
      setClusters(c);
      setIncidents(i);
      setConfig(cfg);
      setError("");
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Unable to refresh the workspace.",
      );
    }
  }, [api]);
  useEffect(() => {
    if (!key) return;
    void refresh();
    let stopped = false;
    let retry: ReturnType<typeof setTimeout>;
    let heartbeat: ReturnType<typeof setInterval>;
    function connect() {
      const ws = new WebSocket(
        `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard`,
      );
      socket.current = ws;
      ws.onopen = () => {
        ws.send(JSON.stringify({ api_key: key }));
        setConnected(true);
        heartbeat = setInterval(
          () => ws.readyState === 1 && ws.send("ping"),
          20000,
        );
      };
      ws.onmessage = (event) => {
        const value = JSON.parse(event.data);
        if (value.type === "log")
          setLogs((current) =>
            [
              value.data,
              ...current.filter((log) => log.id !== value.data.id),
            ].slice(0, 300),
          );
        if (value.type === "refresh") void refresh();
      };
      ws.onclose = (event) => {
        setConnected(false);
        clearInterval(heartbeat);
        if (!stopped && event.code !== 1008) retry = setTimeout(connect, 2000);
        if (!stopped && event.code === 1008)
          setError("Authentication rejected. Please reconnect.");
      };
    }
    connect();
    const poll = setInterval(() => void refresh(), 5000);
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearInterval(poll);
      clearInterval(heartbeat);
      socket.current?.close();
    };
  }, [key, refresh]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 6000);
    return () => clearTimeout(timer);
  }, [notice]);

  const services = [...new Set(logs.map((log) => log.service))].sort();
  const filterServices = [
    ...new Set([
      ...services,
      ...clusters.map((cluster) => cluster.service),
      ...incidents.map((incident) => incident.service),
      ...(service ? [service] : []),
    ]),
  ].sort();
  const filtered = logs.filter(
    (log) =>
      (!service || log.service === service) &&
      (!severity || log.severity === severity) &&
      `${log.message} ${log.service} ${log.severity}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const errors = logs.filter(isError);
  const warnings = logs.filter((log) => log.severity === "WARN").length;
  const activeIncidents = incidents.filter(isActive);
  const openIncidents = incidents.filter((i) => i.status === "open");
  useEffect(() => {
    // The ambient light behind the glass turns warm while incidents are open.
    document.documentElement.dataset.health = openIncidents.length ? "alert" : "calm";
  }, [openIncidents.length]);
  const ackCount = activeIncidents.length - openIncidents.length;
  // Status tile list: open before acknowledged, then the noisiest first.
  const worstIncidents = [...activeIncidents]
    .sort((a, b) => Number(b.status === "open") - Number(a.status === "open") || b.count - a.count)
    .slice(0, 4);
  const lastEvent = logs.reduce<string | undefined>(
    (latest, log) => (!latest || log.timestamp > latest ? log.timestamp : latest),
    undefined,
  );
  const patternEvents = clusters.reduce((sum, c) => sum + c.count, 0);
  const errorRate = logs.length ? errors.length / logs.length : 0;
  const serviceData = services
    .map((name) => {
      const total = logs.filter((l) => l.service === name).length;
      const errs = logs.filter((l) => l.service === name && isError(l)).length;
      return { name, total, errors: errs, rate: total ? errs / total : 0 };
    })
    .sort((a, b) => b.rate - a.rate || b.total - a.total);
  const volume = [...serviceData].sort((a, b) => b.total - a.total);
  const incidentCounts: Record<string, number> = {
    active: activeIncidents.length,
    resolved: incidents.filter((i) => i.status === "resolved").length,
    dismissed: incidents.filter((i) => i.status === "dismissed").length,
    all: incidents.length,
  };
  const selectedIncidents = incidents.filter(
    (i) =>
      incidentFilter === "all" ||
      (incidentFilter === "active" ? isActive(i) : i.status === incidentFilter),
  );

  let heroTitle: string, heroText: string;
  if (!logs.length && !incidents.length) {
    heroTitle = "Waiting for events";
    heroText = "Click Sample logs or send events to the ingest API.";
  } else if (openIncidents.length) {
    heroTitle = `${plural(openIncidents.length, "incident")} need${openIncidents.length === 1 ? "s" : ""} attention`;
    const affected = new Set(openIncidents.map((i) => i.service)).size;
    const newest = Math.max(...openIncidents.map(incidentEnd));
    heroText = `${plural(affected, "service")} affected · latest ${ago(new Date(newest).toISOString())}`;
  } else if (ackCount) {
    heroTitle = `${plural(ackCount, "incident")} being handled`;
    heroText = "Acknowledged and waiting to be resolved.";
  } else {
    heroTitle = "All quiet";
    heroText = `No active incidents across ${plural(services.length, "service")}.`;
  }

  async function login(event: React.FormEvent) {
    event.preventDefault();
    setAuthenticating(true);
    setError("");
    try {
      const response = await fetch("/api/config", {
        headers: { "X-API-Key": input },
      });
      if (!response.ok)
        throw new Error(
          response.status === 401
            ? "That key doesn’t match this workspace. Check it and try again."
            : "Unable to reach the workspace. Please try again.",
        );
      setConfig(await response.json());
      setKey(input);
      setInput("");
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Connection failed. Please try again.",
      );
    } finally {
      setAuthenticating(false);
    }
  }
  async function seed() {
    setSeeding(true);
    try {
      const events = Array.from({ length: 100 }, (_, i) => ({
        service: ["payments", "gateway", "orders"][i % 3],
        severity: i % 5 === 0 ? "ERROR" : "INFO",
        message:
          i % 5 === 0
            ? `Database connection timeout request ${i}`
            : "Request completed",
        endpoint: "/api/checkout",
        latency_ms: i % 5 === 0 ? 900 : 30 + i,
        status_code: i % 5 === 0 ? 500 : 200,
      }));
      await api("/logs/ingest", {
        method: "POST",
        body: JSON.stringify({ events }),
      });
      await refresh();
      setNotice("100 sample events sent");
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Could not generate sample logs.",
      );
    } finally {
      setSeeding(false);
    }
  }
  async function change(id: string, status: string) {
    setPending(id);
    try {
      await api(`/api/incidents/${id}?status=${status}`, { method: "PATCH" });
      await refresh();
      setNotice(`Incident ${status}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update incident.");
    } finally {
      setPending("");
    }
  }
  async function mute() {
    setPending("maintenance");
    try {
      await api(`/maintenance/${service}`, {
        method: "POST",
        body: JSON.stringify({ minutes: 30 }),
      });
      setNotice(`Alerts for ${service} paused for 30 minutes`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not pause alerts.");
    } finally {
      setPending("");
    }
  }
  function logout() {
    setKey("");
    setConfig(null);
    setLogs([]);
    setClusters([]);
    setIncidents([]);
    setError("");
    setNotice("");
    setConnected(false);
  }
  function inspectService(name: string) {
    setService(name);
    setSeverity("");
    setQuery("");
    setTab("Logs");
  }
  function openIncident(id: string) {
    setIncidentFilter("all");
    setExpanded(id);
    setTab("Incidents");
  }

  function incidentItem(i: Incident, compact = false) {
    const terminal = !isActive(i);
    const open = !compact && expanded === i.id;
    const s = i.summary || {};
    const evidence = s.evidence_ids?.length ?? 0;
    return (
      <article className={`inc inc-${i.status}`} key={i.id}>
        <div className="inc-row">
          <button
            className="inc-main"
            aria-expanded={compact ? undefined : open}
            onClick={() =>
              compact ? openIncident(i.id) : setExpanded(open ? null : i.id)
            }
          >
            <span className="inc-dot" aria-hidden="true" />
            <span className="inc-body">
              <span className="inc-title">
                {s.overview || `${readable(i.kind)} detected`}
              </span>
              <span className="inc-meta">
                <span>{i.service}</span>
                <span>{plural(i.count, "event")}</span>
                <span>{ago(i.first_seen)}</span>
                <span className="inc-status">{i.status}</span>
              </span>
            </span>
          </button>
          {!compact && !terminal && (
            <div className="inc-actions">
              {i.status !== "acknowledged" && (
                <button
                  className="pill-btn"
                  disabled={pending === i.id}
                  onClick={() => void change(i.id, "acknowledged")}
                >
                  Acknowledge
                </button>
              )}
              <button
                className="pill-btn pill-ink"
                disabled={pending === i.id}
                onClick={() => void change(i.id, "resolved")}
              >
                Resolve
              </button>
              <button
                className="round-btn"
                aria-label={`Dismiss incident for ${i.service}`}
                title="Dismiss"
                disabled={pending === i.id}
                onClick={() => void change(i.id, "dismissed")}
              >
                <Icon name="close" size={14} />
              </button>
            </div>
          )}
        </div>
        {open && (
          <div className="inc-detail">
            <div>
              <span className="label">Suspected cause</span>
              <p>{s.suspected_cause || "Not determined yet."}</p>
            </div>
            <div>
              <span className="label">Next steps</span>
              {s.next_steps?.length ? (
                <ol>
                  {s.next_steps.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
              ) : (
                <p>None suggested.</p>
              )}
            </div>
            <div>
              <span className="label">Details</span>
              <dl className="kv">
                <dt>Summary</dt>
                <dd>
                  {summaryLabel(s.mode)}
                  {typeof s.confidence === "number" &&
                    s.confidence > 0 &&
                    ` · ${Math.round(s.confidence * 100)}%`}
                </dd>
                <dt>Evidence</dt>
                <dd>{plural(evidence, "log event")}</dd>
                <dt>Last seen</dt>
                <dd>{ago(i.last_seen || i.first_seen)}</dd>
                <dt>Alerts</dt>
                <dd>{readable(i.notification_status)}</dd>
              </dl>
            </div>
            <button className="text-link" onClick={() => inspectService(i.service)}>
              View {i.service} logs <Icon name="arrow" size={13} />
            </button>
          </div>
        )}
      </article>
    );
  }

  function logTable(rows: Log[], limit: number) {
    return (
      <>
        {rows.length > 0 && (
          <div className="table-wrap">
            <table className="logs">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Level</th>
                  <th>Service</th>
                  <th>Message</th>
                  <th className="num">Latency</th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, limit).map((log) => (
                  <tr key={log.id} className={isError(log) ? "is-error" : ""}>
                    <td className="mono dim nowrap">{clock(log.timestamp)}</td>
                    <td className="nowrap">
                      <span className={`lvl lvl-${log.severity.toLowerCase()}`}>
                        {log.severity}
                      </span>
                    </td>
                    <td className="nowrap">
                      <button
                        className="svc"
                        onClick={() => inspectService(log.service)}
                        title={`Show ${log.service} logs`}
                      >
                        {log.service}
                      </button>
                    </td>
                    <td className="msg mono" title={log.message}>
                      <span>{log.message}</span>
                    </td>
                    <td
                      className={`num mono nowrap ${log.latency_ms >= 500 ? "slow" : "dim"}`}
                    >
                      {formatNumber(Math.round(log.latency_ms))} ms
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!rows.length && (
          <Empty
            title="No matching events"
            text={
              logs.length
                ? "Try another search or clear the filters."
                : "Click Sample logs or send events to the ingest API."
            }
          />
        )}
      </>
    );
  }

  if (!key)
    return (
      <div className="login">
        <div className="login-inner">
          <div className="wordmark wordmark-xl" aria-label="signal">
            signal<span className="brand-dot" />
          </div>
          <p className="login-tag">Log analysis and anomaly detection</p>
          <form className="login-card" onSubmit={(event) => void login(event)}>
            <label className="label" htmlFor="workspace-key">
              Workspace API key
            </label>
            <input
              id="workspace-key"
              className="field mono"
              type="password"
              required
              minLength={32}
              autoComplete="off"
              autoFocus
              placeholder="paste API_KEY"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              aria-describedby="key-hint"
            />
            {error && (
              <div className="login-error" role="alert">
                <span className="dot dot-red" />
                {error}
              </div>
            )}
            <button className="pill-btn pill-ink pill-lg" disabled={authenticating}>
              {authenticating ? "Connecting…" : "Connect"}
              <Icon name="arrow" size={16} />
            </button>
            <small id="key-hint">
              Find API_KEY in the project’s .env file. It stays in this tab’s
              memory only.
            </small>
          </form>
        </div>
      </div>
    );

  return (
    <div className="app">
      <aside className="side">
        <div className="wordmark" aria-label="signal">
          signal<span className="brand-dot" />
        </div>
        <nav className="side-nav" aria-label="Main navigation">
          {tabs.map((name) => (
            <button
              key={name}
              className={tab === name ? "on" : ""}
              aria-current={tab === name ? "page" : undefined}
              title={name}
              onClick={() => setTab(name)}
            >
              <Icon name={tabIcons[name]} size={18} />
              <span className="side-label">{name}</span>
              {name === "Incidents" && openIncidents.length > 0 && (
                <span className="tab-badge">{openIncidents.length}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="side-foot">
          <div className="side-status">
            <span
              className={`live ${connected ? "" : "off"}`}
              title={connected ? "Live updates connected" : "Live updates offline"}
            >
              <span className="dot" />
              <span className="live-text">{connected ? "Live" : "Offline"}</span>
            </span>
            {config?.mode === "demo" && (
              <span
                className="tag"
                title="In-memory data that resets when the server restarts"
              >
                Demo
              </span>
            )}
          </div>
          <div className="theme-seg" role="group" aria-label="Theme">
            {(["light", "dark"] as Theme[]).map((value) => (
              <button
                key={value}
                className={theme === value ? "on" : ""}
                aria-pressed={theme === value}
                title={value === "light" ? "Light theme" : "Dark theme"}
                onClick={() => chooseTheme(value)}
              >
                <Icon name={value === "light" ? "sun" : "moon"} size={15} />
                <span className="side-label">{value === "light" ? "Light" : "Dark"}</span>
              </button>
            ))}
          </div>
          <button
            className="pill-btn pill-ink side-seed"
            disabled={seeding}
            onClick={() => void seed()}
            title="Send 100 sample events"
          >
            <Icon name="plus" size={15} />
            <span className="side-label">{seeding ? "Sending…" : "Sample logs"}</span>
          </button>
          <button className="side-link" onClick={logout} aria-label="Disconnect" title="Disconnect">
            <Icon name="logout" size={16} />
            <span className="side-label">Disconnect</span>
          </button>
        </div>
      </aside>

      <main className="page">
        {tab === "Overview" && (
          <div className="grid">
            <Tile
              className="span-2 hero feature"
              label={
                <>
                  <span
                    className={`dot ${openIncidents.length ? "dot-red pulse" : "dot-ink"}`}
                  />
                  Status
                </>
              }
            >
              <div className="hero-body">
                <div className="hero-main">
                  <h1 className="hero-title">{heroTitle}</h1>
                  <p className="hero-text">{heroText}</p>
                  <div className="hero-foot">
                    {activeIncidents.length > 0 ? (
                      <button className="pill-btn pill-ink" onClick={() => setTab("Incidents")}>
                        Review incidents <Icon name="arrow" size={15} />
                      </button>
                    ) : (
                      <button className="pill-btn" onClick={() => setTab("Logs")}>
                        Open logs <Icon name="arrow" size={15} />
                      </button>
                    )}
                    <span className="dim">
                      AI {config?.ai_mode === "live" ? "live" : "offline"} ·{" "}
                      {ackCount} acknowledged
                    </span>
                  </div>
                </div>
                {worstIncidents.length > 0 && (
                  <ul className="hero-list" aria-label="Incidents needing attention">
                    {worstIncidents.map((i) => (
                      <li key={i.id}>
                        <button onClick={() => openIncident(i.id)}>
                          <i className={`key ${kindOf(i.kind).cls}`} />
                          <span className="hero-item">
                            <span className="hero-svc">{i.service}</span>
                            <span className="hero-kind">
                              {kindOf(i.kind).label} · {ago(i.first_seen)}
                            </span>
                          </span>
                          <span className="mono hero-count">{formatNumber(i.count)}</span>
                        </button>
                      </li>
                    ))}
                    {activeIncidents.length > worstIncidents.length && (
                      <li className="hero-more">
                        <button onClick={() => setTab("Incidents")}>
                          +{activeIncidents.length - worstIncidents.length} more
                          <Icon name="arrow" size={13} />
                        </button>
                      </li>
                    )}
                  </ul>
                )}
              </div>
            </Tile>

            <Tile label="Error rate" className="ring-tile">
              <div className="rate-ring">
                <RateRing rate={errorRate} />
                <div className="ring-value">
                  <span>
                    <span className="ring-num">{(errorRate * 100).toFixed(1)}</span>
                    <span className="unit">%</span>
                  </span>
                </div>
              </div>
              <ul className="mini-list">
                <li>
                  <span>Errors</span>
                  <span className={errors.length ? "red" : ""}>
                    {formatNumber(errors.length)}
                  </span>
                </li>
                <li>
                  <span>Warnings</span>
                  <span>{formatNumber(warnings)}</span>
                </li>
                <li>
                  <span>Other</span>
                  <span>{formatNumber(logs.length - errors.length - warnings)}</span>
                </li>
              </ul>
            </Tile>

            <Tile label="Events">
              <div className="stat stat-top">
                <span className="big-num">{formatNumber(logs.length)}</span>
                <span className="stat-sub">
                  {plural(services.length, "service")}
                  {lastEvent && ` · last ${ago(lastEvent)}`}
                </span>
              </div>
              {/* Shows as many services as the tile has room for. */}
              <ul className="mini-list fill">
                {volume.slice(0, 12).map((s) => (
                  <li key={s.name}>
                    <span>{s.name}</span>
                    <span>{formatNumber(s.total)}</span>
                  </li>
                ))}
                {!volume.length && (
                  <li className="mini-empty">
                    <span>None yet</span>
                  </li>
                )}
              </ul>
            </Tile>

            <Tile className="span-3 feature" label="Throughput · events per minute">
              {logs.length ? (
                <ThroughputChart logs={logs} />
              ) : (
                <Empty title="No events yet" text="The chart fills as events arrive." />
              )}
            </Tile>

            <Tile
              label="Error patterns"
              right={
                <button className="text-link" onClick={() => setTab("Clusters")}>
                  View <Icon name="arrow" size={13} />
                </button>
              }
            >
              <div className="stat stat-top">
                <span className="big-num">{clusters.length}</span>
                <span className="stat-sub">
                  {formatNumber(patternEvents)} warnings and errors grouped
                </span>
              </div>
              <ul className="mini-list fill">
                {clusters.slice(0, 12).map((c) => (
                  <li key={c.id}>
                    <span className="pattern">
                      <span className="pattern-msg" title={c.example}>
                        {c.example}
                      </span>
                      <span className="pattern-svc">{c.service}</span>
                    </span>
                    <span>{formatNumber(c.count)}</span>
                  </li>
                ))}
                {!clusters.length && (
                  <li className="mini-empty">
                    <span>None yet</span>
                  </li>
                )}
              </ul>
            </Tile>

            <IncidentTimeline incidents={incidents} onOpen={openIncident} />

            <Tile
              className="span-2"
              label="Active incidents"
              right={
                <button className="text-link" onClick={() => setTab("Incidents")}>
                  All <Icon name="arrow" size={13} />
                </button>
              }
            >
              {activeIncidents.length ? (
                <div className="inc-list">
                  {activeIncidents.slice(0, 4).map((i) => incidentItem(i, true))}
                </div>
              ) : (
                <Empty title="All clear" text="No open or acknowledged incidents." />
              )}
            </Tile>

            <Tile className="span-2" label="Services · error rate">
              {serviceData.length ? (
                <ul className="svc-list">
                  {serviceData.slice(0, 6).map((s) => (
                    <li key={s.name}>
                      <button onClick={() => inspectService(s.name)}>
                        <span className="svc-name">{s.name}</span>
                        <RateBar rate={s.rate} />
                        <span className="mono svc-rate">
                          {(s.rate * 100).toFixed(1)}%
                        </span>
                        <span className="mono dim svc-count">
                          {formatNumber(s.total)}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty title="No services yet" text="Services appear as logs arrive." />
              )}
            </Tile>

            <Tile
              className="span-4 flush"
              label="Latest events"
              right={
                <button className="text-link" onClick={() => setTab("Logs")}>
                  All logs <Icon name="arrow" size={13} />
                </button>
              }
            >
              {logTable(logs, 6)}
            </Tile>
          </div>
        )}

        {tab === "Logs" && (
          <Tile
            className="flush"
            label={`${formatNumber(filtered.length)} / ${formatNumber(logs.length)} events`}
            right={
              <span className={`live ${connected ? "" : "off"}`}>
                <span className="dot" />
                {connected ? "Streaming" : "Reconnecting"}
              </span>
            }
          >
            <div className="toolbar">
              <label className="search">
                <Icon name="search" size={15} />
                <input
                  type="search"
                  aria-label="Search recent logs"
                  placeholder="Search message, service or level"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              <select
                className="field select"
                aria-label="Service"
                value={service}
                onChange={(e) => setService(e.target.value)}
              >
                <option value="">All services</option>
                {filterServices.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
              <select
                className="field select"
                aria-label="Severity"
                value={severity}
                onChange={(e) => setSeverity(e.target.value)}
              >
                <option value="">All levels</option>
                {["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
              {(service || severity || query) && (
                <button
                  className="text-link"
                  onClick={() => {
                    setService("");
                    setSeverity("");
                    setQuery("");
                  }}
                >
                  Clear
                </button>
              )}
              {service && (
                <button
                  className="pill-btn toolbar-end"
                  disabled={pending === "maintenance"}
                  onClick={() => void mute()}
                  title={`Suppress alerts for ${service} during a deploy; logs are still collected`}
                >
                  <Icon name="pause" size={14} />
                  Pause {service} alerts · 30m
                </button>
              )}
            </div>
            {logTable(filtered, 300)}
          </Tile>
        )}

        {tab === "Incidents" && (
          <Tile
            label="Incidents"
            right={
              <div className="seg" role="group" aria-label="Filter incidents">
                {["active", "resolved", "dismissed", "all"].map((value) => (
                  <button
                    key={value}
                    className={incidentFilter === value ? "on" : ""}
                    aria-pressed={incidentFilter === value}
                    onClick={() => setIncidentFilter(value)}
                  >
                    {value} {incidentCounts[value]}
                  </button>
                ))}
              </div>
            }
          >
            {selectedIncidents.length ? (
              <div className="inc-list">
                {selectedIncidents.map((i) => incidentItem(i))}
              </div>
            ) : (
              <Empty
                title="Nothing here"
                text="No incidents match this filter. New ones appear automatically."
              />
            )}
          </Tile>
        )}

        {tab === "Clusters" && (
          <Tile label={`Error patterns · ${clusters.length}`}>
            {clusters.length ? (
              <ul className="cluster-list">
                {clusters.map((c) => (
                  <li key={c.id}>
                    <span className="cluster-count">{formatNumber(c.count)}</span>
                    <div className="cluster-body">
                      <span className="label">{c.service}</span>
                      <p className="mono">{c.example}</p>
                    </div>
                    <span className="mono dim cluster-seen">
                      first {ago(c.first_seen)}
                      <br />
                      last {ago(c.last_seen)}
                    </span>
                    <button className="pill-btn" onClick={() => inspectService(c.service)}>
                      Logs <Icon name="arrow" size={14} />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty
                title="No patterns yet"
                text="Warning and error logs are grouped into recurring patterns here."
              />
            )}
          </Tile>
        )}
      </main>

      <div className="toasts" aria-live="polite">
        {error && (
          <div className="toast" role="alert">
            <span className="dot dot-red" />
            <span>{error}</span>
            <button aria-label="Dismiss error" onClick={() => setError("")}>
              <Icon name="close" size={14} />
            </button>
          </div>
        )}
        {notice && (
          <div className="toast" role="status">
            <Icon name="check" size={15} />
            <span>{notice}</span>
            <button aria-label="Dismiss notification" onClick={() => setNotice("")}>
              <Icon name="close" size={14} />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
